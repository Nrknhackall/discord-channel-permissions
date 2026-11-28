"""Explain selected Discord text-channel permissions from offline JSON input."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Sequence


PERMISSIONS = {
    "ADMINISTRATOR": 1 << 3,
    "VIEW_CHANNEL": 1 << 10,
    "SEND_MESSAGES": 1 << 11,
    "MANAGE_MESSAGES": 1 << 13,
    "EMBED_LINKS": 1 << 14,
    "ATTACH_FILES": 1 << 15,
    "READ_MESSAGE_HISTORY": 1 << 16,
    "MENTION_EVERYONE": 1 << 17,
}
DEPENDENT_ON_VIEW = {
    "SEND_MESSAGES", "MANAGE_MESSAGES", "EMBED_LINKS", "ATTACH_FILES",
    "READ_MESSAGE_HISTORY", "MENTION_EVERYONE",
}
DEPENDENT_ON_SEND = {"EMBED_LINKS", "ATTACH_FILES", "MENTION_EVERYONE"}


class InputError(ValueError):
    """Raised when a scenario does not have the required structure."""


def _object(value: Any, location: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise InputError(f"{location} must be an object")
    return value


def _identifier(value: Any, location: str) -> str:
    if not isinstance(value, str) or not value:
        raise InputError(f"{location} must be a non-empty string")
    return value


def _bitfield(value: Any, location: str) -> int:
    if isinstance(value, bool) or not isinstance(value, (str, int)):
        raise InputError(f"{location} must be a non-negative integer or decimal string")
    try:
        number = int(value, 10) if isinstance(value, str) else value
    except ValueError as error:
        raise InputError(f"{location} must be a non-negative integer or decimal string") from error
    if number < 0:
        raise InputError(f"{location} cannot be negative")
    return number


def _apply(permissions: int, allow: int, deny: int) -> int:
    return (permissions & ~deny) | allow


def evaluate_scenario(scenario: dict[str, Any]) -> dict[str, Any]:
    """Apply guild base permissions and Discord channel overwrite precedence.

    Input keys mirror the relevant Discord API fields: roles.permissions,
    member_role_ids, and permission_overwrites with id/type/allow/deny.
    """
    scenario = _object(scenario, "scenario")
    guild_id = _identifier(scenario.get("guild_id"), "guild_id")
    member_id = _identifier(scenario.get("member_id"), "member_id")
    member_role_ids = scenario.get("member_role_ids")
    roles_value = scenario.get("roles")
    overwrites_value = scenario.get("permission_overwrites", [])
    if not isinstance(member_role_ids, list) or not all(isinstance(item, str) and item for item in member_role_ids):
        raise InputError("member_role_ids must be an array of non-empty strings")
    if len(set(member_role_ids)) != len(member_role_ids):
        raise InputError("member_role_ids contains a duplicate role ID")
    if not isinstance(roles_value, list):
        raise InputError("roles must be an array")
    if not isinstance(overwrites_value, list):
        raise InputError("permission_overwrites must be an array")
    if "is_guild_owner" in scenario and not isinstance(scenario["is_guild_owner"], bool):
        raise InputError("is_guild_owner must be a boolean")

    roles: dict[str, tuple[str, int]] = {}
    for index, raw_role in enumerate(roles_value, start=1):
        role = _object(raw_role, f"roles[{index}]")
        role_id = _identifier(role.get("id"), f"roles[{index}].id")
        name = role.get("name", role_id)
        if not isinstance(name, str):
            raise InputError(f"roles[{index}].name must be a string")
        bits = _bitfield(role.get("permissions"), f"roles[{index}].permissions")
        if role_id in roles:
            raise InputError(f"roles contains duplicate ID {role_id!r}")
        roles[role_id] = (name, bits)
    if guild_id not in roles:
        raise InputError("roles must include the @everyone role whose ID equals guild_id")
    missing_roles = sorted(set(member_role_ids) - roles.keys())
    if missing_roles:
        raise InputError(f"member_role_ids contains unknown role ID(s): {', '.join(missing_roles)}")
    if guild_id in member_role_ids:
        raise InputError("member_role_ids must not repeat the @everyone role")

    overwrites: dict[tuple[int, str], tuple[int, int]] = {}
    for index, raw_overwrite in enumerate(overwrites_value, start=1):
        overwrite = _object(raw_overwrite, f"permission_overwrites[{index}]")
        target_id = _identifier(overwrite.get("id"), f"permission_overwrites[{index}].id")
        kind = overwrite.get("type")
        if isinstance(kind, bool) or not isinstance(kind, int) or kind not in (0, 1):
            raise InputError(f"permission_overwrites[{index}].type must be 0 (role) or 1 (member)")
        if kind == 0 and target_id not in roles:
            raise InputError(f"permission_overwrites[{index}] refers to an unknown role ID {target_id!r}")
        allow = _bitfield(overwrite.get("allow", "0"), f"permission_overwrites[{index}].allow")
        deny = _bitfield(overwrite.get("deny", "0"), f"permission_overwrites[{index}].deny")
        key = (kind, target_id)
        if key in overwrites:
            raise InputError(f"permission_overwrites contains duplicate target {target_id!r}")
        overwrites[key] = (allow, deny)

    everyone_permissions = roles[guild_id][1]
    role_permissions = 0
    for role_id in member_role_ids:
        role_permissions |= roles[role_id][1]
    base = everyone_permissions | role_permissions
    trace: list[dict[str, str]] = [
        {"stage": "everyone_role", "permissions": str(everyone_permissions)},
        {"stage": "combined_member_roles", "permissions": str(role_permissions)},
        {"stage": "guild_base", "permissions": str(base)},
    ]
    is_owner = scenario.get("is_guild_owner", False)
    is_admin = bool(base & PERMISSIONS["ADMINISTRATOR"])

    if is_owner or is_admin:
        reason = "guild_owner" if is_owner else "administrator"
        effective = {name: True for name in PERMISSIONS if name != "ADMINISTRATOR"}
        effective["ADMINISTRATOR"] = is_admin
        return {
            "guild_base_permissions": str(base),
            "administrator_or_owner_bypass": reason,
            "trace": trace,
            "permissions": effective,
        }

    current = base
    everyone = overwrites.get((0, guild_id))
    if everyone:
        current = _apply(current, everyone[0], everyone[1])
        trace.append({
            "stage": "everyone_overwrite", "allow": str(everyone[0]),
            "deny": str(everyone[1]), "permissions": str(current),
        })

    role_allow = 0
    role_deny = 0
    for role_id in member_role_ids:
        overwrite = overwrites.get((0, role_id))
        if overwrite:
            role_allow |= overwrite[0]
            role_deny |= overwrite[1]
    if role_allow or role_deny:
        current = _apply(current, role_allow, role_deny)
        trace.append({
            "stage": "combined_role_overwrites", "allow": str(role_allow),
            "deny": str(role_deny), "permissions": str(current),
        })

    member = overwrites.get((1, member_id))
    if member:
        current = _apply(current, member[0], member[1])
        trace.append({
            "stage": "member_overwrite", "allow": str(member[0]),
            "deny": str(member[1]), "permissions": str(current),
        })

    effective = {
        name: bool(current & bit)
        for name, bit in PERMISSIONS.items()
        if name != "ADMINISTRATOR"
    }
    effective["ADMINISTRATOR"] = False
    if not effective["VIEW_CHANNEL"]:
        for name in DEPENDENT_ON_VIEW:
            effective[name] = False
    elif not effective["SEND_MESSAGES"]:
        for name in DEPENDENT_ON_SEND:
            effective[name] = False

    return {
        "guild_base_permissions": str(base),
        "permissions_after_overwrites": str(current),
        "administrator_or_owner_bypass": None,
        "trace": trace,
        "permissions": effective,
    }


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="discord-channel-permissions",
        description="Calculate selected Discord text-channel permissions from offline JSON.",
    )
    parser.add_argument("scenario", type=Path, help="JSON file with roles, member roles, and channel overwrites")
    parser.add_argument("--format", choices=("text", "json"), default="text", help="output format")
    args = parser.parse_args(argv)
    try:
        scenario = json.loads(args.scenario.read_text(encoding="utf-8-sig"))
        result = evaluate_scenario(scenario)
    except OSError as error:
        print(f"discord-channel-permissions: cannot read {args.scenario}: {error}", file=sys.stderr)
        return 2
    except UnicodeError as error:
        print(f"discord-channel-permissions: cannot decode {args.scenario}: {error}", file=sys.stderr)
        return 2
    except json.JSONDecodeError as error:
        print(f"discord-channel-permissions: invalid JSON in {args.scenario}: {error}", file=sys.stderr)
        return 2
    except InputError as error:
        print(f"discord-channel-permissions: invalid scenario: {error}", file=sys.stderr)
        return 2

    if args.format == "json":
        print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    else:
        bypass = result["administrator_or_owner_bypass"]
        if bypass:
            print(f"All permissions granted by {bypass} bypass.")
        for name, allowed in result["permissions"].items():
            print(f"{'ALLOW' if allowed else 'DENY '} {name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
