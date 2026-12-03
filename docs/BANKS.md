# Bank System

Banks are shared vaults scoped to a Discord server. A member can belong to one
bank per server, and bank names are unique within each server. A shared vault is
separate from members' personal bank accounts.

## Dashboard

- Create a bank from the member dashboard with a required name and optional
  description, banner, and logo. The creator becomes the owner.
- Owners can update their bank profile and replace its banner or logo from the
  dashboard. Images accept PNG, JPEG, GIF, or WebP files up to 8 MB each and
  are stored in PostgreSQL, rather than as Discord message attachments. Banners
  are center-cropped to 21:9; logos are shown as square profile images. Set
  `DASHBOARD_API_URL` on the bot service so `/bank view` can display these images.
- Owners can disband their bank from the dashboard by entering its exact name.
  The shared vault must be empty.
- Administrators can move a current server member between banks from the admin
  console. This does not change personal balances or bank vaults, and the member
  receives a Discord DM when delivery is available.

## Commands

- `/bank edit` is owner-only and asks for confirmation before opening a form
  prefilled with the current name and description. An empty description clears
  it; leaving either image upload empty keeps the current image. New banner
  uploads are center-cropped to 21:9. Updated profiles are posted as a new bank
  card with the banner above the bank details and profile image.
- `/bank invite member` lets the owner invite a server member.
- `/bank invites` lists the caller's pending invitations.
- `/bank accept bank_name` and `/bank decline bank_name` respond to invitations.
- `/bank view` shows the caller's bank; `/bank view bank_name` looks up any bank
  in the server, including its description, images, vault balance, capacity,
  and storage level. Its **Members leaderboard** button privately ranks up to
  25 bank members by their combined personal wallet and personal bank balance.
  Only the member who ran `/bank view` can use its button. Bank names support
  partial autocomplete; if a partial name matches multiple banks, select the
  intended result from the suggestions.
- `/view-allbank` lists all server banks, sorted by name and paginated, with
  their shared vault balance, owner, and member count. Only the person who ran
  the command can use its page controls.
- `/bank-leaderboard` shows the server's top 25 banks, ranked by shared vault
  balance, with each bank's owner and member count.
- `/bank deposit amount` and `/bank withdraw amount` move currency between a
  member's wallet and the shared vault. The owner transacts immediately; other
  members' requests are sent to the owner by DM for approval or rejection.
- `/bank shop` shows the next capacity upgrade and its cost.
- `/bank upgrade` lets the owner buy the next upgrade from their personal wallet.
- `/bank transfer-owner member` transfers ownership to a current member. Owners
  must transfer ownership before using `/bank leave`.
- `/bank leave` removes a non-owner member.
- `/bank create` and `/bank disband` are managed from the dashboard.

Membership, financial, and ownership operations are checked in the service
layer and persisted in PostgreSQL. Deposit and withdrawal changes to the wallet
and shared vault, together with their economy and bank transaction records, are
committed atomically. Owner approvals are delivered privately with persistent
Approve and Decline buttons; results are DM'd to the requester. If the owner
cannot receive DMs, the request is cancelled.

## Vault upgrades

- New banks start at level 1 with a capacity of **100,000 Fihcoins**.
- Each upgrade multiplies capacity by **1.5**, up to level 10.
- The first upgrade costs **125,000 Fihcoins**; each later upgrade costs 1.5
  times the previous upgrade.
- Upgrade costs are deducted from the owner's personal wallet. Upgrades do not
  spend money from the shared vault.
- Currency amounts are stored to two decimal places. Deposits cannot exceed
  capacity, and withdrawals cannot exceed the vault balance.
