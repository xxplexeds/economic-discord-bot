# Access Control, Dashboard, and Operations Specification

This document records agreed behavior. It is a specification, not a claim that features are already live.

## Management authorization

A member may access management commands and website management APIs if any of these conditions pass:
- They have the Discord guild-level Administrator permission. In discord.py, check member.guild_permissions.administrator; do not check a role's display name.
- Their Discord User ID has an active explicit management grant.
- They have a Discord Role ID with an active explicit management grant.

User and role grants are scoped to the configured Release 1 guild. The same policy protects Discord management commands and website APIs. The backend must verify the user's identity, current guild membership, and current roles; hiding UI controls is not authorization.

Balance adjustment commands `/add` and `/subtract` use a separate, stricter
allowlist: Discord user `777341204047331348` is always allowed, and only that
user can assign or revoke per-guild Discord roles through the dashboard. Regular
Discord Administrator permission and general dashboard-management grants do not
grant access to these two commands. Each adjustment is recorded in economy
history and the admin audit log.

## Economy command beta access

The Access Control panel can optionally restrict `/balance`, `/daily`, `/give`,
`/shop`, and `/inventory` to beta testers. Beta access is enabled by default so
the commands are not public before release. When enabled, only user
`777341204047331348` and members with an assigned tester role can use them;
Discord Administrator permission alone does not grant tester access. Turning
beta access off makes the commands public. Tester-role assignments are separate
from the roles authorized for `/add` and `/subtract`, and remain configured
while beta access is disabled.

The shop management panel uses that same manager-and-assigned-role allowlist.
Authorized members can create, edit, activate, and deactivate shop listings;
each listing has an emoji, description, wallet price, finite or unlimited stock,
an optional image, and an optional Discord role reward.

Access control also lets the designated manager choose an optional economy
logging channel and whether messages are sent by the bot or a webhook. Webhook
mode creates or reuses a Fihcoin webhook in that channel and requires the bot's
Manage Webhooks permission. Logs include admin audit actions, wallet
transactions, and shared-bank activity.

The Engagement section configures a challenge channel and provides a dashboard
form for challenge announcements. The designated manager can also use
`/challenge`; both paths publish the same Components V2 card with a required
title and in-game location, optional description, and optional PNG/JPEG/GIF/
WebP banner center-cropped to 21:9.
The manager can use `/edit-challenge` to select an active challenge, set a
per-winner and/or per-participant reward, then choose recipients in private
multi-select controls (up to 25 per selection; repeat selections for more).
For example, set `winner-price` and/or `participants-price` in the command,
select the corresponding recipients, then submit.
Submitting awards credits wallets, records transactions and an audit entry
atomically. A challenge closes after a successful award and cannot be paid
twice.

Server administrators can inspect a member's shop receipts in Member lookup.
They can remove a purchased item with or without refunding its original price
to the member's wallet. Removal restores finite stock and attempts to revoke
the item's Discord role. Each removal requires a reason and is recorded in the
audit log; purchase receipts remain visible in `/inventory` and Member lookup.

## Economy-level blocked users

Blocking is separate from Discord moderation. It does not kick, ban, timeout, or remove roles from a Discord member.

A blocked user cannot earn or receive currency, send payments or transfers, deposit or withdraw, purchase from the shop, or participate in bank economy actions. Every restriction must be enforced in shared backend business logic so it applies equally to Discord and website actions.

Existing balances and transaction history are preserved. Unblocking restores eligibility without resetting account data. Each block/unblock action records the actor, target, reason, and timestamp. Management authorization is independent from economy blocked status; blocking an administrator does not silently revoke their dashboard access.

## Audit logs

Record balance adjustments, block/unblock, user/role grant/revoke, tax and economy setting changes, maintenance changes, log-channel changes, backup creation/failure/verification/restore, and session revocation where available.

Each entry includes guild, actor, action, target, timestamp, and structured details. Never store bot tokens, OAuth secrets, database URLs, or session tokens in audit details. Treat audit rows as append-only.

## Economy analytics

Derive wallet totals, bank totals, total circulation, transaction volume/count by time range and type, daily activity, and rankings from authoritative account and transaction data. Do not maintain manually editable aggregate totals. Define gross transaction volume separately from net currency creation/destruction.

## Maintenance mode

Authorized administrators can enable/disable maintenance mode and edit its message. While enabled, member-facing economy operations are rejected in the shared service layer. Health checks and authorized management access remain available.

## Logging configuration

Configure Discord channels by event category, such as economy, access/security, system/maintenance, and admin notifications. Validate that each channel belongs to the configured guild and that the bot can view and send messages there. Database audit records remain authoritative if Discord log delivery fails.

## Database backups

Store backups separately from the live PostgreSQL database. Store metadata in PostgreSQL, not backup credentials. Include encryption, retention, integrity checks/checksums, failure alerts, and periodic restore drills. A backup is successful only after completion and verification.

## Website authentication

Use Discord OAuth2. Validate OAuth state, use secure HTTP-only session cookies, protect against CSRF, and verify current guild membership and roles server-side. Never expose the bot token or OAuth client secret to the browser.

## Last-admin protection

Before revoking a User ID or Role ID grant, check whether at least one viable management access path remains. Prevent accidental lockout and require clear confirmation for changes that could remove the final configured grant.
