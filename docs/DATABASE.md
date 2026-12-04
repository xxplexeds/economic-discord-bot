# PostgreSQL Database

The first database foundation uses PostgreSQL through SQLAlchemy's async engine and the asyncpg driver.

## Tables

- `players`: one player record per Discord user per guild.
- `accounts`: one wallet balance for each player.
- `banks`: shared server-bank vaults, separate from player wallets.
- `economy_transactions`: append-only records of economy operations, including sender, recipient, amount, fee, actor, and timestamp.
- `daily_reward_claims`: one daily reward claim per member and UTC calendar date.
- `shop_items`: guild-specific shop listings, prices, optional stock, and optional Discord role rewards.
- `shop_inventory_items`: durable purchase records with item/price snapshots and role-fulfillment status.

Balances use `NUMERIC(20, 2)`, not floating-point numbers. Database constraints reject negative balances, non-wallet account types, non-positive transaction amounts, and negative fees.

## Startup behavior

Both the bot and API verify the PostgreSQL connection and call SQLAlchemy `create_all` to create missing initial tables. Startup also migrates legacy personal-bank balances into member wallets and removes the old account rows. This bootstrap is not a replacement for versioned migrations; use Alembic for future production schema changes.

## Railway variables

Set `DATABASE_URL` on both the Discord Bot and FastAPI Backend services using the Railway reference:

```env
DATABASE_URL=${{Postgres.DATABASE_URL}}
```

The service name inside the reference must match the actual PostgreSQL service name in Railway.

## Transaction history

- The `/transactions` command reads the member's sent, received, and actor-initiated rows from `economy_transactions`, scoped to the current guild.
- The command response is ephemeral and read-only. Regular members can query only their own history. Discord Administrators and members with active `admin_user_grants` or `admin_role_grants` can inspect another member.
- Use the `record_transaction` helper from `economy.py` inside the same active SQLAlchemy transaction that changes account balances. This keeps the balance update and history row atomic.
- A history page contains 10 records, ordered newest-first. The view provides Previous / Next buttons and a page dropdown.

## Important implementation notes

- Keep the database URL and Discord token in Railway Variables or a local ignored `.env` file.
- Do not commit secrets.
- Future balance-changing operations must use a single database transaction and row-level locking (or conditional updates) so concurrent commands cannot overspend an account.
- Every successful balance-changing operation must write its matching transaction record in the same database transaction.
- Daily rewards and player gifts lock affected wallet rows and record balance changes in the same transaction as their history entries.
- Shop purchases lock the listing and buyer's wallet, then atomically deduct the price, decrement finite stock, add an inventory record, and append the transaction history row. Discord role assignment occurs after the database commit; its status is stored on the inventory record.
