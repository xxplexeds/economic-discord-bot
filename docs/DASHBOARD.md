# Fihcoin Dashboard

The Next.js dashboard includes a member profile, wallet and personal-bank
balances, transaction history, bank profile creation and management, and an
administrator console with server overview, member lookup, audited exact-balance
setting, bank membership reassignment, and balance-command role access control.
The dashboard uses the same PostgreSQL tables as the Discord bot.

## Local development

1. Configure the API variables in `.env`, including `DATABASE_URL`,
   `DISCORD_TOKEN`, `RELEASE_GUILD_ID`, `DISCORD_CLIENT_ID`,
   `DISCORD_CLIENT_SECRET`, `DASHBOARD_SESSION_SECRET`,
   `DASHBOARD_API_URL=http://localhost:8000`, and
   `DASHBOARD_FRONTEND_URL=http://localhost:3000`.
2. Add `http://localhost:8000/auth/callback` as a redirect URI in the Discord
   Developer Portal OAuth2 settings.
3. Start the API with `uvicorn api:app --host 0.0.0.0 --port 8000`.
4. In `web/`, set `NEXT_PUBLIC_API_URL=http://localhost:8000`, install packages
   with `npm install`, and start the site with `npm run dev`.

The session secret must contain at least 32 characters. Keep OAuth credentials,
the Discord bot token, and the session secret in server-side environment
variables only. Never expose them through a `NEXT_PUBLIC_` variable.

## Authorization and data safety

- OAuth uses Discord identity, signed time-limited state, and PKCE.
- The API stores only a hash of the opaque, HTTP-only session cookie and expires
  sessions after seven days.
- Current guild membership is rechecked through the bot API. Admin requests
  also re-check Discord Administrator permission and active user/role grants.
- Mutating requests require a CSRF header. CORS allows only the configured
  frontend origin.
- Exact balance changes require a reason and create both an economy-history
  record and an admin audit record in the same database transaction.
- Bank images are validated PNG, JPEG, GIF, or WebP uploads (8 MB maximum) and
  stored in PostgreSQL. Banners are center-cropped to a 21:9 aspect ratio;
  profile images display as square thumbnails. Dashboard profile updates do not
  depend on Discord message attachments or ephemeral container storage.
- Only bank owners can create, edit, or disband their own bank from the
  dashboard. Disbanding requires an empty shared vault and exact-name
  confirmation.
- Administrator bank reassignment is guild-scoped, blocks bank owners, records
  an audit event, cancels pending invitations, and attempts to DM the member.
  It does not change wallet balances or bank vault balances.
- Only Discord user `777341204047331348` can assign or revoke roles authorized
  for `/add` and `/subtract`. These balance commands are restricted to that user
  and active assigned roles; Discord Administrator permission alone does not
  grant command access. Each adjustment requires a reason and atomically updates
  the account, economy history, and admin audit log.
- Role grants are scoped to the dashboard's configured guild. The API validates
  roles against Discord and records grant/revoke actions in the audit log.
- Member-facing profile and history endpoints only return the signed-in
  member's own data. The admin lookup searches current guild members.

## API routes

| Route | Access |
| --- | --- |
| `GET /auth/login` and `GET /auth/callback` | Discord OAuth2 |
| `GET /auth/me` | Signed-in guild member |
| `POST /auth/logout` | Signed-in member, CSRF protected |
| `GET /api/me` | Own profile and balances |
| `GET /api/me/transactions` | Own paginated history |
| `GET /api/me/bank` | Own bank membership and profile |
| `POST`, `PUT`, `DELETE /api/me/bank` | Own bank management, CSRF protected |
| `GET /api/banks/{bank_id}/images/{slot}` | Public bank profile image |
| `GET /api/shop/items/{item_id}/image` | Public shop item image |
| `GET /api/admin/overview` | Current administrator |
| `GET /api/admin/banks` | Current administrator |
| `GET /api/admin/members?query=...` | Current administrator |
| `POST /api/admin/members/{discord_user_id}/balance` | Current administrator, CSRF protected |
| `POST /api/admin/members/{discord_user_id}/bank` | Current administrator, CSRF protected |
| `GET /api/admin/balance-command-roles` | User `777341204047331348` |
| `POST /api/admin/balance-command-roles` | User `777341204047331348`, CSRF protected |
| `DELETE /api/admin/balance-command-roles/{role_id}` | User `777341204047331348`, CSRF protected |
| `GET`, `PUT /api/admin/economy-test-access` | User `777341204047331348`; updates are CSRF protected |
| `POST /api/admin/economy-test-access/roles` | User `777341204047331348`, CSRF protected |
| `DELETE /api/admin/economy-test-access/roles/{role_id}` | User `777341204047331348`, CSRF protected |
| `GET /api/admin/economy-logging` | User `777341204047331348` |
| `PUT /api/admin/economy-logging` | User `777341204047331348`, CSRF protected |
| `GET /api/admin/challenges/settings` | User `777341204047331348` |
| `PUT /api/admin/challenges/settings` | User `777341204047331348`, CSRF protected |
| `GET`, `POST /api/admin/challenges` | User `777341204047331348`; creation is CSRF protected |
| `GET /api/challenges/{challenge_id}/banner` | Public challenge banner |
| `GET /api/admin/shop` | Balance-command manager or assigned role |
| `POST /api/admin/shop/items` | Balance-command manager or assigned role, CSRF protected |
| `PUT /api/admin/shop/items/{item_id}` | Balance-command manager or assigned role, CSRF protected |
| `PATCH /api/admin/shop/items/{item_id}/status` | Balance-command manager or assigned role, CSRF protected |
| `POST`, `DELETE /api/admin/shop/items/{item_id}/image` | Balance-command manager or assigned role, CSRF protected |
| `GET /api/admin/members/{discord_user_id}/shop-inventory` | Current administrator |
| `POST /api/admin/members/{discord_user_id}/shop-inventory/{inventory_item_id}/remove` | Current administrator, CSRF protected |
| `POST /api/admin/members/{discord_user_id}/shop-inventory/{inventory_item_id}/retry-role-revocation` | Current administrator, CSRF protected |

Set `RELEASE_GUILD_ID` to the one guild served by the release. `DISCORD_GUILD_ID`
is accepted as a development fallback. `DASHBOARD_API_URL` and
`DASHBOARD_FRONTEND_URL` must be the public origins used by the OAuth callback
and browser; configure the callback URL in Discord to match exactly.

This code is not deployed or live until the API, website, OAuth application, and
production environment variables have been configured and verified.
