import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from discord_channel_permissions import InputError, evaluate_scenario


VIEW = 1 << 10
SEND = 1 << 11
ATTACH = 1 << 15
ADMIN = 1 << 3


def scenario(*, everyone=0, roles=None, member_roles=None, overwrites=None, owner=False):
    return {
        "guild_id": "guild",
        "member_id": "member",
        "member_role_ids": member_roles or [],
        "is_guild_owner": owner,
        "roles": [{"id": "guild", "name": "@everyone", "permissions": str(everyone)}]
            + (roles or []),
        "permission_overwrites": overwrites or [],
    }


class PermissionResolutionTests(unittest.TestCase):
    def test_base_role_permissions_are_combined(self):
        result = evaluate_scenario(scenario(
            everyone=VIEW,
            roles=[{"id": "helper", "permissions": str(SEND)}],
            member_roles=["helper"],
        ))
        self.assertTrue(result["permissions"]["VIEW_CHANNEL"])
        self.assertTrue(result["permissions"]["SEND_MESSAGES"])

    def test_role_allow_wins_conflicting_role_denies(self):
        result = evaluate_scenario(scenario(
            everyone=VIEW,
            roles=[{"id": "allow", "permissions": "0"}, {"id": "deny", "permissions": "0"}],
            member_roles=["allow", "deny"],
            overwrites=[
                {"id": "allow", "type": 0, "allow": str(SEND), "deny": "0"},
                {"id": "deny", "type": 0, "allow": "0", "deny": str(SEND)},
            ],
        ))
        self.assertTrue(result["permissions"]["SEND_MESSAGES"])
        self.assertEqual(result["trace"][-1]["stage"], "combined_role_overwrites")

    def test_member_deny_overrides_role_allow(self):
        result = evaluate_scenario(scenario(
            everyone=VIEW,
            roles=[{"id": "writer", "permissions": "0"}],
            member_roles=["writer"],
            overwrites=[
                {"id": "writer", "type": 0, "allow": str(SEND | ATTACH), "deny": "0"},
                {"id": "member", "type": 1, "allow": "0", "deny": str(SEND)},
            ],
        ))
        self.assertFalse(result["permissions"]["SEND_MESSAGES"])
        self.assertFalse(result["permissions"]["ATTACH_FILES"])
        self.assertEqual(result["trace"][-1]["stage"], "member_overwrite")

    def test_everyone_deny_then_role_allow_restores_view(self):
        result = evaluate_scenario(scenario(
            everyone=VIEW,
            roles=[{"id": "reader", "permissions": "0"}],
            member_roles=["reader"],
            overwrites=[
                {"id": "guild", "type": 0, "allow": "0", "deny": str(VIEW)},
                {"id": "reader", "type": 0, "allow": str(VIEW | SEND), "deny": "0"},
            ],
        ))
        self.assertTrue(result["permissions"]["VIEW_CHANNEL"])
        self.assertTrue(result["permissions"]["SEND_MESSAGES"])

    def test_administrator_bypasses_channel_overwrites(self):
        result = evaluate_scenario(scenario(
            everyone=ADMIN,
            overwrites=[{"id": "guild", "type": 0, "allow": "0", "deny": str(VIEW | SEND)}],
        ))
        self.assertEqual(result["administrator_or_owner_bypass"], "administrator")
        self.assertTrue(result["permissions"]["VIEW_CHANNEL"])
        self.assertTrue(result["permissions"]["SEND_MESSAGES"])

    def test_guild_owner_bypasses_overwrites(self):
        result = evaluate_scenario(scenario(owner=True))
        self.assertEqual(result["administrator_or_owner_bypass"], "guild_owner")
        self.assertTrue(result["permissions"]["VIEW_CHANNEL"])

    def test_hidden_channel_implicitly_denies_selected_actions(self):
        result = evaluate_scenario(scenario(
            everyone=SEND | ATTACH,
            overwrites=[{"id": "guild", "type": 0, "allow": "0", "deny": str(VIEW)}],
        ))
        self.assertFalse(result["permissions"]["VIEW_CHANNEL"])
        self.assertFalse(result["permissions"]["SEND_MESSAGES"])
        self.assertFalse(result["permissions"]["ATTACH_FILES"])

    def test_invalid_scenario_fields_are_rejected(self):
        with self.assertRaisesRegex(InputError, "@everyone"):
            evaluate_scenario({"guild_id": "g", "member_id": "m", "member_role_ids": [], "roles": []})
        with self.assertRaisesRegex(InputError, "negative"):
            evaluate_scenario(scenario(everyone=-1))
        with self.assertRaisesRegex(InputError, "duplicate target"):
            evaluate_scenario(scenario(overwrites=[
                {"id": "guild", "type": 0}, {"id": "guild", "type": 0}
            ]))
        with self.assertRaisesRegex(InputError, "type must be 0"):
            evaluate_scenario(scenario(overwrites=[{"id": "guild", "type": 0.0}]))
        with self.assertRaisesRegex(InputError, "unknown role ID"):
            evaluate_scenario(scenario(overwrites=[{"id": "missing", "type": 0}]))

    def test_large_discord_bitfield_stays_an_exact_decimal_string(self):
        high_flag = 1 << 52
        result = evaluate_scenario(scenario(everyone=high_flag))
        self.assertEqual(result["guild_base_permissions"], str(high_flag))


class CommandLineTests(unittest.TestCase):
    def test_json_output_from_synthetic_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "scenario.json"
            path.write_text(json.dumps(scenario(everyone=VIEW)), encoding="utf-8")
            script = Path(__file__).parents[1] / "discord_channel_permissions.py"
            run = subprocess.run(
                [sys.executable, str(script), str(path), "--format", "json"],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(run.returncode, 0, run.stderr)
            self.assertTrue(json.loads(run.stdout)["permissions"]["VIEW_CHANNEL"])

    def test_malformed_json_returns_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bad.json"
            path.write_text("{", encoding="utf-8")
            script = Path(__file__).parents[1] / "discord_channel_permissions.py"
            run = subprocess.run([sys.executable, str(script), str(path)], capture_output=True, text=True)
            self.assertEqual(run.returncode, 2)
            self.assertIn("invalid JSON", run.stderr)


if __name__ == "__main__":
    unittest.main()
