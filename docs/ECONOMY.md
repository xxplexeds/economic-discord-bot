# Economy Rules

This document records the current economy direction. Values and policies not explicitly approved remain configurable decisions.

## Currency model

- **Release 1 uses one currency only: Fihcoins.** Multiple currencies are out of scope for the first release.
- The currency name is **Fihcoins** (singular: **Fihcoin**), meaning **Fish Coin**.
- The official Discord currency emoji is `<:fihcoin:1575710572907987064>`.
- The bot should use the configured custom emoji when displaying currency amounts, with a sensible text fallback if the emoji is unavailable.
- The project targets one Discord server; there is no need for multi-server economy configuration in Release 1.

The account model has two balances:

- **Wallet:** currency available for everyday spending and transfers.
- **Bank:** currency stored separately from the wallet.

A member receives zero-balance wallet and bank accounts automatically the first time their profile is looked up with `/balance`. The public Components V2 profile shows wallet, bank, and combined total using two decimal places, with the member's avatar. `/balance user:@member` can look up another member in the server. `/leaderboard` shows the top 10 members ranked by combined wallet and bank balance; ties are ordered consistently by Discord user ID.

Deposits move currency from wallet to bank. Withdrawals move currency from bank to wallet. These are internal virtual-currency movements and do not represent real-world money.

Bank limits and the exact deposit/withdrawal rules still need to be decided.

## Daily rewards and player gifts

- `/daily` grants a random whole-currency wallet reward from 300 to 1,000 Fihcoins, inclusive.
- A member may claim once per UTC calendar day; the claim window resets at 00:00 UTC.
- `/give member amount` transfers currency from the sender's wallet to another current server member.
- A sender may give at most 10,000 Fihcoins total in any rolling 12-hour period. Gifts are limited by the sender's remaining allowance in that window.
- Successful rewards and gifts are recorded in transaction history and applied atomically with wallet changes.
- The dashboard's Access Control panel can optionally restrict `/balance`,
  `/daily`, `/give`, `/shop`, and `/inventory` to the designated manager and
  members with assigned tester roles. The restriction is enabled by default
  until the commands are ready for public release; tester roles are independent
  of `/add` and `/subtract` access.

## Shop

- `/shop` posts a paginated Components V2 catalog. The page controls are limited to the member who opened it; item details, optional image, and purchase button are shown only to that member. `/inventory` shows receipt IDs and recent purchase history.
- Dashboard shop management is limited to the designated balance-command manager and members with roles that manager assigned for `/add` and `/subtract`.
- Shop listings have a name, emoji, description, optional PNG/JPEG/GIF/WebP image (up to 8 MB), Fihcoin price, finite or unlimited stock, and an optional Discord role reward.
- Every purchase stores an inventory record and transaction history entry while deducting wallet currency and finite stock atomically.
- If an item has an optional Discord role reward, the bot grants it after the purchase commits and records whether the role grant succeeded. The bot must have Manage Roles permission and a role hierarchy high enough to grant the role.
- Purchase receipts remain in `/inventory` and admin member lookup if an administrator removes the item. Admins can remove a member's purchase with or without a wallet refund; finite stock is restored, the reward role is revoked when present, and the action is audited.
- The Access control panel can optionally route admin audit actions, wallet transactions, and shared-bank activity to one text channel. Logs can be sent by the bot or by a webhook created/reused by the bot; webhook delivery requires Manage Webhooks permission.
- Economy and admin log entries are delivered as Components V2 cards for both bot and webhook delivery.
- Successful `/add` and `/subtract` adjustments are posted publicly as Components V2 cards with the member, actor, amount, account, before/after balance, and required reason. Access-denied and invalid-input responses remain private; processing failures are public but omit balance details.
- The designated Access control manager can configure a challenge channel and publish announcements using `/challenge` or the dashboard Engagement section. Challenge cards use Components V2, require a title and in-game location, and support an optional description and 21:9 banner.
- `/edit-challenge` lets the manager select an active published challenge, set separate winner and participant wallet amounts, and choose multiple recipients in private controls (up to 25 per selection; repeat selections for more). Rewards, transaction history, and the audit log are recorded atomically; the challenge closes after a successful payout and cannot be paid twice.

## Taxes

Taxes are administrator-configurable. Each tax type has its own rate and administrator-controlled destination.

| Tax type | Proposed trigger | Treatment |
| --- | --- | --- |
| Income tax | A member receives eligible earnings | Deduct from the earning amount |
| Transfer tax | A member sends currency to another member | Deduct from the transfer amount |
| Purchase tax | A member buys an item | Add to the purchase cost |
| Withdrawal tax | A member moves bank funds into their wallet | Deduct from the withdrawn amount |

### Confirmed tax requirements

- Each tax type has an independently configurable rate.
- Tax proceeds go to an administrator-controlled destination.
- Tax deductions appear in transaction history.

### Withdrawal tax clarification

The proposed meaning of withdrawal tax is a fee applied when moving funds from the bank to the wallet. Whether this tax type is included in the first release is still undecided.

### Transaction integrity

A taxed operation must be processed as one logical transaction. The balance movement, tax collection, and history records must either all succeed or all fail. The system must prevent negative balances unless a future, explicit policy allows them.

Tax configuration must validate rates and destination accounts before it can be used.

## Transaction history

History should make it possible to understand:

- Who initiated the operation.
- Which account or balance was affected.
- The gross amount.
- The tax or fee, if any.
- The net amount received or spent.
- The destination or source.
- When it occurred.
- Whether it was a member action or an administrative adjustment.

Administrative adjustments should record the acting administrator and a reason.

## Administrative currency operations

Requested Candy Bot-inspired operations include adding, removing, and subtracting currency. Exact command semantics, permissions, and confirmation behavior are still to be specified.

All administrative balance changes must be logged and must not silently overwrite history.
