## 2026-12-07 — Fix member badge selector dashboard build

### Fixed
- Replace a stale multi-badge state setter with the current single-badge setter when refreshing available badge definitions.
- Preserve the selected badge only when it still exists in the refreshed badge list; otherwise clear the selection.
- Resolve the Next.js TypeScript error: `Cannot find name 'setSelectedBadgeTypes'`.

### Notes
- Railway's production build log showed that compilation succeeded but type checking failed in `web/src/app/page.tsx`.
- A fresh Railway deployment build is still required to verify the fix.

---

## 2026-12-07 — Simplify individual member badge assignment

### Changed
- Reworked Manage Member Badges into a Discord User ID field followed by a single badge dropdown and a Set button.
- Show the badge dropdown after a valid numeric Discord User ID has been entered.
- Restrict individual member assignments to one selected badge at a time.
- Setting a new individual badge replaces the member's previous individual badge assignment, while role-based badge assignments remain unchanged.
- Record the replaced and newly assigned badge types in the admin audit log.

### Notes
- Existing badge artwork, role badge assignments, member visibility preferences, and revoke controls are unchanged.
- Full tests and deployment verification are still required.

---

## 2026-12-07 — Prevent dashboard crash when bank status is missing

### Fixed
- Make the bank summary API type tolerate a missing or null administrative status during staggered frontend/backend deployments.
- Default missing bank status to `unverified` when rendering bank dropdown options and selected-bank details, preventing an undefined `.replace()` runtime crash.
- Preserve the existing Verify, Verify+, and Suspend controls.

### Notes
- Browser console identified the crash in the bank list render path.
- The reported 404 and 503 API responses are separate backend/deployment issues and are not fixed by this frontend guard.
- A fresh Next.js production build and live API verification are still required.

---

# Fihcoin Economic Bot — Update Log

## 2026-12-07 — Add individual bank administration

### Added
- Replace the global bank settings panel with per-bank administration: select a bank and mark it Verified, Verified+, or Suspended.
- Persist each bank's administrative status in PostgreSQL and add a safe schema migration for existing deployments.
- Audit each per-bank status change with the administrator, bank, previous status, and new status.
- Block suspended banks from profile edits, invitations, joining, ownership transfers, disbanding, deposits, withdrawals, approvals, and upgrades while preserving balances and history.
- Simplify Manage Member Badges to a Discord User ID text box with badge checkboxes; the assignment form no longer asks for a user/role target type.
- Show the bank owner, member count, and current status beside the bank selector.

---

## 2026-12-07 — Fix dashboard production build

### Fixed
- Wrap the Bank controls form and Bank verification panel in a React fragment so the conditional renders valid sibling JSX elements.
- Resolve the Next.js production build syntax error reported at the Bank verification panel in `web/src/app/page.tsx`.

---

## 2026-12-07 — Configure badge emojis and polish balance layout

### Changed
- Use the supplied Discord server emoji IDs for Administrator, Moderator, Tester, Verified, and Verified Plus badges.
- Reuse the supplied Verified and Verified Plus emojis for Bank Verified and Bank Verified+.
- Prefer these configured server emoji IDs over generated artwork emojis when displaying badges.
- Move the wallet amount into the same Components V2 section as the balance title and member avatar, keeping the balance content grouped together and reducing the empty space beside the thumbnail.
- Add tests confirming all seven badge types use the requested emoji markup and configured emojis take precedence.

---


## 2026-12-07 — Fix Discord dashboard loading and badge display

### Fixed
- Cache read-only Discord guild, channel, role, and member lookups briefly to prevent duplicate dashboard requests from repeatedly hitting the Discord API.
- Serialize matching cache misses so the Logging destination and Challenges panels can reuse one channel-list request.
- Reuse the last successful channel list during a temporary Discord API failure; only channel metadata can use stale data, never role or member authorization data.
- Replace the misleading generic membership error with Discord-status-specific guidance for invalid tokens, missing access or permissions, missing resources, and rate limits.
- Normalize an optional `Bot ` prefix from the API service's Discord token before sending the authorization header.
- Make badge rendering tolerate a member object without a cached roles list, so individual-user badges can still be resolved.
- Show each visible badge's label beside its custom emoji or Unicode fallback, so badges remain identifiable when the bot cannot register custom server emojis.
- Refresh the custom badge emoji cache at most once every five minutes per guild, allowing newly uploaded artwork to be registered without retrying on every command.

### Notes
- The bot service must be redeployed as well as the API service for the updated `/balance` and `/profile` badge renderer to take effect.
- Channel and role metadata is cached for 60 seconds; member lookups are cached for 15 seconds.
- Discord permissions and deployment environment variables still need to be valid; the dashboard now reports the failing resource and likely correction instead of mislabeling every error as a membership issue.

---


## 2026-12-07 — Add Admin Console bank and badge management

### Added
- Added persistent per-server bank controls for global availability, maintenance mode, bank creation, transfers, and invitations.
- Added an Admin Console Bank panel with an emergency shutdown confirmation and a configurable maintenance message.
- Added admin-only API endpoints for reading and saving bank controls, with CSRF protection and an audit entry for every settings update.
- Enforced shutdown, maintenance, and feature switches in the Discord bank command group, banking service operations, and admin membership reassignment endpoint.
- Kept invitation review and declines available when new invitations are disabled.
- Preserved bank balances, memberships, and transaction history when banking is disabled or placed into maintenance.
- Added seven badge types: Administrator, Moderator, Tester, Verified, Verified Plus, Bank Verified, and Bank Verified+.
- Added manually managed individual-user and Discord-role badge assignments, with admin audit records for assignment and revocation.
- Added self-service badge visibility preferences that allow members to hide assigned badges without granting or removing them.
- Added badge ZIP import with PNG validation and PostgreSQL storage for the supplied artwork.
- Added Bank Verified and Bank Verified+ controls inside the Bank section; verification is manual and independent of bank membership.
- Added badge rendering beside names in `/balance` and `/profile`, using server emojis when the bot can create them and a Unicode fallback otherwise.

### Notes
- The new settings table is created by the existing PostgreSQL schema initialization.
- Bank controls default to enabled, so existing servers retain their current behavior until an administrator changes a setting.
- Members need only dashboard access to change their own badge visibility; only configured Admin Console users can assign and revoke badges.
- The supplied ZIP has five image files. Bank Verified reuses the Verified artwork, and Bank Verified+ reuses the Verified Plus artwork.
- Discord custom badge emojis require the bot to have permission to manage expressions; the bot falls back to the built-in badge symbols if it cannot create them.

---


## 2026-11-27 — Add bank creation form

### Added
- Replaced the name-only `/bank create` command with a form for a required name and optional description, banner, and logo.
- Store uploaded image URLs from the bank's creation card and show the banner and logo in `/bank view`.
- Added owner-only `/bank edit` with a confirmation prompt, prefilled name and description, and optional image replacements.
- Add additive PostgreSQL columns for bank descriptions and image URLs.

### Notes
- Banner and logo uploads accept PNG, JPEG, GIF, or WebP up to 8 MB each.
- Keep the bank creation card message because its attachments host the bank profile images.

---

## 2026-11-27 — Add shared bank vaults

### Added
- Added shared bank vault deposits and withdrawals, with immediate owner transactions and private owner DM approval for member requests.
- Added private approval/decision notifications, restored persistent approval buttons for pending requests on startup, and cancel requests when the owner cannot receive DMs.
- Added capacity upgrades starting at 100,000 Fihcoins, with 1.5x capacity and cost progression up to level 10.
- Added owner wallet-funded upgrades, ownership transfer, and the empty-vault rule for disbanding.
- Persisted vault balances, upgrade levels, requests, and bank transaction records; personal bank accounts remain separate.

### Notes
- Bank deposits and withdrawals are logged atomically with wallet changes and the shared vault balance.
- `/bank shop`, `/bank upgrade`, `/bank deposit`, `/bank withdraw`, and `/bank transfer-owner` are available alongside membership commands.

---

## 2026-11-27 — Add private transaction history

### Added
- Added the private `/transactions` command with a separate read-only Components V2 message; it does not edit or replace `/balance`.
- Members can view only their own sent and received transaction records.
- Discord Administrators and members with an active configured Administrative Role grant can privately inspect another member's history.
- Added Previous / Next buttons, a page dropdown, 10 records per page, and a 15-minute interactive view.
- Re-check cross-member history permissions when an administrator navigates pages.
- Added transaction-history query and transaction-record helper functions. Balance-changing commands must write the record in the same database transaction as the balance update.

### Notes
- The transaction table already exists. Since balance-changing economy commands are not implemented yet, the history will remain empty until those commands use the transaction-record helper.
- The configured Administrative Role currently uses the existing `AdminRoleGrant` database records; a dashboard control for managing those grants is not part of this change.
- The `/transactions` response is ephemeral. The Discord client displays the "Only you can see this" banner.

---

## 2026-11-27 — Add interactive leaderboard pagination

### Added
- Added Previous and Next buttons to the public Components V2 leaderboard.
- Added a page dropdown for jumping directly between leaderboard pages.
- Display 10 members per page, current page, total pages, and total ranked members.
- Keep ranking numbers continuous across pages and disable mention notifications during page updates.

---


## 2026-11-27 — Add leaderboard section divider

### Changed
- Split the leaderboard title, Top 10 description, and member rankings into separate Components V2 sections with a native Discord Separator between the description and rankings.
- Kept the server icon and silent clickable member mentions.

---


## 2026-11-27 — Add balance section dividers

### Changed
- Rebuilt the `/balance` Components V2 layout with separate Wallet, Bank, and Total text sections divided by native Discord Separator components.
- Kept the member avatar, silent clickable mention, and shared leaderboard profile layout intact.

---


## 2026-11-27 — Disable leaderboard mention notifications

### Fixed
- Kept leaderboard member mentions visible and clickable while disabling all mention notifications in the leaderboard response with `discord.AllowedMentions.none()`.

---


## 2026-11-27 — Balance profile and leaderboard UI refinements

### Changed
- Updated the leaderboard profile thumbnail to use the Discord server icon instead of the bot avatar. If the server has no icon, it falls back to the invoking member's avatar.
- Updated the balance profile heading to use a Discord user mention for the selected member, while disabling mention notifications so it displays as a mention without pinging them.

---

## 2026-11-27 — Balance profiles and leaderboard

### Added
- Updated `/balance` to accept an optional server member, so members can view their own balance or look up another member.
- Rebuilt balance responses with Discord Components V2, including wallet, bank, combined total, Fihcoin emoji, and the target member's avatar.
- Added the public `/leaderboard` command showing the top 10 members by combined wallet and bank balance.
- Added deterministic tie ordering for leaderboard entries.

### Changed
- Balance and leaderboard views are public.
- Corrected the wallet foundation status below: PR #5 has been merged into `main`; deployment still needs to be confirmed.

### Scope
- These commands only read balances and initialize missing zero-balance accounts. They do not add, transfer, deposit, or withdraw currency.

---

# Fihcoin Economic Bot — Update Log

## 2026-11-27 — Wallet and balance foundation (merged)

### Added
- Added shared PostgreSQL-backed balance retrieval that creates a player's wallet and bank accounts on first use.
- Added the `/balance` Discord command showing wallet, bank, and combined totals with two decimal places.
- The initial balance response used a private embed and included the member's Discord avatar.
- Added a scoped async SQLAlchemy session helper for explicit transaction boundaries.

### Safety and integrity
- Player and account creation use PostgreSQL conflict handling so concurrent first-time requests do not create duplicate profiles or accounts.
- This milestone only reads balances and initializes zero-balance accounts; it does not yet add, transfer, deposit, or withdraw currency.

### Status
- PR #5 was merged into `main`. Confirm the Railway bot deployment before treating the command as live.

---

This file records project decisions, implementation changes, and setup milestones. Keep entries newest-first. A planned or specified feature must not be described as live.

## 2026-11-27 — Administration and dashboard foundation

### Confirmed
- Management access supports Discord Administrator permission, explicit Discord User ID grants, and explicit Discord Role ID grants.
- Regular members retain access to regular economy commands; management authorization protects administrative actions.
- Blocking is an economy-level restriction, not a Discord server ban.
- Blocked users cannot earn, receive, transfer, deposit, withdraw, purchase, or use bank economy features.
- Blocked users retain balances and transaction history; unblocking restores eligibility.
- Management access is independent from economy blocked status.
- Confirmed audit logs, economy analytics, maintenance mode, configurable Discord logging channels, and database backups.

### Added
- Added docs/ADMIN_DASHBOARD.md with the agreed access-control, blocklist, audit, analytics, maintenance, logging, backup, OAuth, and last-admin safety requirements.
- Added SQLAlchemy model foundations for explicit administrator User ID grants and Role ID grants.
- Added a blocked-user model with reason and block/unblock actor/timestamps.
- Added an administrative audit-event model.
- Added model foundations for maintenance settings, event log-channel configuration, and backup metadata.
- Expanded the roadmap and project overview to track these requirements.

### Status
- The admin foundation is merged into `main` and deployed with the PostgreSQL foundation. Its models/specifications are present; the user-facing admin features still require implementation.
- OAuth login, authorization enforcement, block/unblock endpoints, audit UI, analytics, maintenance controls, Discord log delivery, and backup jobs still require implementation and testing.
- The deployed backend health check confirms PostgreSQL connectivity. The initial schema is created at service startup.

---

## 2026-11-27 — PostgreSQL foundation

### Added
- Added an async SQLAlchemy database layer using PostgreSQL and asyncpg.
- Added initial players, wallet/bank accounts, and economy transaction tables.
- Added constraints for valid account types, non-negative balances/fees, and positive transaction amounts.
- Added docs/DATABASE.md and python-dotenv.

### Changed
- FastAPI /health checks PostgreSQL and reports database connectivity.
- Bot and API initialize the initial database schema at startup.
- Updated .env.example and README.md with database configuration.

### Infrastructure
- Railway has Discord Bot, FastAPI Backend, and PostgreSQL services.
- Both app services reference the Railway PostgreSQL DATABASE_URL variable.
- The deployed bot responded to /ping.
- The API returned a healthy response before the database-aware health check was merged/deployed.

### Follow-up
- Verified after deployment: `/health` returns `{"status":"healthy","database":"connected"}`.
- Add Alembic migrations before future production schema changes.
- Implement economy commands, atomic balance operations, banks, shop, leaderboards, and website.

---

## 2026-11-27 — Project foundation and Fihcoin identity

### Confirmed
- One Discord server and one currency for Release 1.
- Fihcoins (singular: Fihcoin), meaning Fish Coin.
- Official emoji: <:fihcoin:1575710572907987064>.
- PostgreSQL, Python + discord.py, FastAPI, Next.js, and Railway.
- No gambling mechanics and no bank interest.

### Added
- Initial bot entry point with /ping and application-command synchronization.
- Initial FastAPI app with root and /health endpoints.
- requirements.txt, .env.example, .gitignore, README.md, and initial docs.
- Official Fihcoin identity and emoji in project documentation.

### Not implemented yet
- Economy commands beyond /ping, balance operations, taxes, transaction history, banks, shop, leaderboards, website, and Discord OAuth.

---

## Update entry template

## YYYY-MM-DD — Short update title

### Added
- ...

### Changed
- ...

### Fixed
- ...

### Infrastructure / setup
- ...

### Not implemented / follow-up
- ...


## 2026-12-06 — Fix dashboard TypeScript build after PR #28
- Removed stale `setBankControls` and `setBankControlsError` calls from the sign-out reset path; the current per-bank controls use the `banks` state and no longer define those legacy state setters.
- Kept the per-bank dropdown workflow and member badge User ID form unchanged.
- Railway reported a TypeScript error for the undefined setter; this change addresses that specific build blocker.
- Production build has not yet been run in this environment.
