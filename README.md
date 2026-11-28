# discord-channel-permissions

Discordのサーバー全体のロール権限とチャンネル上書きから、指定メンバーの主要なテキストチャンネル権限をローカルで計算します。Discordへ接続せず、APIを書き換えません。

## 入力と実行

入力JSONはDiscord APIのRole `permissions`、Guild MemberのロールID、Channelの`permission_overwrites`に対応します。Discordの権限bitfieldに合わせ、数値または10進文字列を受け付けます。

```json
{
  "guild_id": "guild-id",
  "member_id": "member-id",
  "member_role_ids": ["helper-role-id"],
  "roles": [
    {"id": "guild-id", "name": "@everyone", "permissions": "1024"},
    {"id": "helper-role-id", "name": "Helper", "permissions": "2048"}
  ],
  "permission_overwrites": [
    {"id": "guild-id", "type": 0, "allow": "0", "deny": "0"},
    {"id": "member-id", "type": 1, "allow": "0", "deny": "0"}
  ]
}
```

この例を `scenario.json` に保存して実行します。

```powershell
py .\discord_channel_permissions.py .\scenario.json
py .\discord_channel_permissions.py .\scenario.json --format json
```

## 計算範囲

サーバーの`@everyone`とメンバーの各ロールの権限をORで集約し、チャンネル上書きをeveryone、該当ロールのdeny/allow集約、メンバー個別の順で適用します。Administratorとサーバー所有者は上書きを迂回します。テキストチャンネルでVIEW_CHANNELがない場合やSEND_MESSAGESがない場合の主要な暗黙拒否も反映します。

表示対象はVIEW_CHANNEL、SEND_MESSAGES、MANAGE_MESSAGES、EMBED_LINKS、ATTACH_FILES、READ_MESSAGE_HISTORY、MENTION_EVERYONE、およびADMINISTRATORです。カテゴリ同期、スレッド、voice/stage、タイムアウト、ロール管理階層、Discordの実際のサーバー状態は評価しません。検査対象外の条件により実際の操作結果と異なることがあります。

計算順序とbitfieldの扱いは[Discord APIのPermissions資料](https://github.com/discord/discord-api-docs/blob/main/developers/topics/permissions.mdx)に基づきます。

Python 3.10以降、標準ライブラリのみで動きます。テストには合成IDだけを使用します。

## テスト

```powershell
py -m unittest discover -s tests -v
```

MIT License。詳細は [LICENSE](LICENSE) を参照してください。
