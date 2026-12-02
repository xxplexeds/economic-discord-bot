from __future__ import annotations

import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation
from uuid import UUID

from sqlalchemy import func, or_, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import load_only

from database import session_scope
from models import (
    Account,
    AdminAuditLog,
    AdminRoleGrant,
    AdminUserGrant,
    DailyRewardClaim,
    EconomyTransaction,
    Player,
    ShopInventoryItem,
    ShopItem,
)

MONEY_CENT = Decimal("0.01")
MAX_ACCOUNT_BALANCE = Decimal("999999999999999999.99")
DAILY_REWARD_MIN = 300
DAILY_REWARD_MAX = 1000
MAX_GIFT_AMOUNT_PER_12_HOURS = Decimal("10000.00")


def _validate_positive_currency_amount(amount: Decimal) -> Decimal:
    try:
        amount = Decimal(amount)
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError("Enter a positive amount with up to two decimal places.") from error
    if not amount.is_finite() or amount <= 0:
        raise ValueError("Enter a positive amount with up to two decimal places.")
    try:
        has_extra_precision = amount.quantize(MONEY_CENT) != amount
    except InvalidOperation as error:
        raise ValueError("Enter a positive amount with up to two decimal places.") from error
    if has_extra_precision:
        raise ValueError("Enter a positive amount with up to two decimal places.")
    return amount


def gift_limit_remaining(sent_in_window: Decimal) -> Decimal:
    """Return a sender's remaining gift allowance in the rolling 12-hour window."""
    sent = Decimal(sent_in_window or 0)
    return max(Decimal("0.00"), MAX_GIFT_AMOUNT_PER_12_HOURS - sent)


def random_daily_reward_amount() -> Decimal:
    """Choose an inclusive whole-currency reward in the configured daily range."""
    return Decimal(secrets.randbelow(DAILY_REWARD_MAX - DAILY_REWARD_MIN + 1) + DAILY_REWARD_MIN)


@dataclass(frozen=True)
class ShopPurchaseResult:
    inventory_item_id: UUID
    item_name: str
    item_emoji: str
    price_paid: Decimal
    wallet_balance: Decimal
    discord_role_id: int | None


@dataclass(frozen=True)
class ShopInventoryRemovalResult:
    inventory_item_id: UUID
    item_name: str
    price_paid: Decimal
    wallet_balance: Decimal | None
    discord_role_id: int | None
    role_revocation_status: str


async def _get_locked_wallet_accounts(
    session,
    guild_id: int,
    discord_user_ids: list[int],
) -> tuple[dict[int, Player], dict[UUID, Account]]:
    """Create missing member wallets, then lock them in a consistent order."""
    user_ids = sorted(set(discord_user_ids))
    await session.execute(
        pg_insert(Player)
        .values(
            [
                {"guild_id": guild_id, "discord_user_id": user_id}
                for user_id in user_ids
            ]
        )
        .on_conflict_do_nothing(constraint="uq_player_guild_user")
    )
    players = list(
        (
            await session.scalars(
                select(Player)
                .where(
                    Player.guild_id == guild_id,
                    Player.discord_user_id.in_(user_ids),
                )
                .order_by(Player.discord_user_id)
            )
        ).all()
    )
    if len(players) != len(user_ids):
        raise RuntimeError("Could not load all member economy profiles.")

    await session.execute(
        pg_insert(Account)
        .values(
            [
                {"player_id": player.id, "account_type": "wallet"}
                for player in players
            ]
        )
        .on_conflict_do_nothing(constraint="uq_account_player_type")
    )
    wallets = list(
        (
            await session.scalars(
                select(Account)
                .where(
                    Account.player_id.in_([player.id for player in players]),
                    Account.account_type == "wallet",
                )
                .order_by(Account.player_id)
                .with_for_update()
            )
        ).all()
    )
    if len(wallets) != len(players):
        raise RuntimeError("Could not load all member wallets.")

    return (
        {player.discord_user_id: player for player in players},
        {wallet.player_id: wallet for wallet in wallets},
    )


async def claim_daily_reward(
    guild_id: int,
    discord_user_id: int,
) -> tuple[Decimal, Decimal, datetime]:
    """Grant one random wallet reward per UTC calendar day."""
    now = datetime.now(timezone.utc)
    reward_day = now.date()
    next_reset = datetime.combine(
        reward_day + timedelta(days=1),
        datetime.min.time(),
        tzinfo=timezone.utc,
    )
    amount = random_daily_reward_amount()

    async with session_scope() as session:
        async with session.begin():
            players, wallets = await _get_locked_wallet_accounts(
                session,
                guild_id,
                [discord_user_id],
            )
            player = players[discord_user_id]
            wallet = wallets[player.id]
            claim_id = await session.scalar(
                pg_insert(DailyRewardClaim)
                .values(
                    guild_id=guild_id,
                    discord_user_id=discord_user_id,
                    claimed_on_utc=reward_day,
                    amount=amount,
                )
                .on_conflict_do_nothing(constraint="uq_daily_reward_guild_user_date")
                .returning(DailyRewardClaim.id)
            )
            if claim_id is None:
                raise ValueError("You already claimed today's reward. Daily rewards reset at 00:00 UTC.")

            previous_balance = Decimal(wallet.balance)
            new_balance = previous_balance + amount
            if new_balance > MAX_ACCOUNT_BALANCE:
                raise ValueError("Your wallet is at its maximum supported balance.")
            wallet.balance = new_balance
            await record_transaction(
                session,
                guild_id=guild_id,
                transaction_type="daily_reward",
                amount=amount,
                actor_discord_id=discord_user_id,
                recipient_discord_id=discord_user_id,
                note=f"Daily reward for {reward_day.isoformat()} UTC",
            )
            return amount, new_balance, next_reset


async def give_currency(
    guild_id: int,
    sender_discord_id: int,
    recipient_discord_id: int,
    amount: Decimal,
) -> tuple[Decimal, Decimal]:
    """Transfer wallet currency while enforcing the sender's rolling 12-hour limit."""
    if sender_discord_id == recipient_discord_id:
        raise ValueError("You can't give currency to yourself.")
    amount = _validate_positive_currency_amount(amount)
    cutoff = datetime.now(timezone.utc) - timedelta(hours=12)

    async with session_scope() as session:
        async with session.begin():
            players, wallets = await _get_locked_wallet_accounts(
                session,
                guild_id,
                [sender_discord_id, recipient_discord_id],
            )
            sender = players[sender_discord_id]
            recipient = players[recipient_discord_id]
            sender_wallet = wallets[sender.id]
            recipient_wallet = wallets[recipient.id]

            sent_in_window = await session.scalar(
                select(func.coalesce(func.sum(EconomyTransaction.amount), Decimal("0.00"))).where(
                    EconomyTransaction.guild_id == guild_id,
                    EconomyTransaction.sender_discord_id == sender_discord_id,
                    EconomyTransaction.transaction_type == "player_gift",
                    EconomyTransaction.created_at >= cutoff,
                )
            )
            remaining = gift_limit_remaining(sent_in_window or Decimal("0.00"))
            if amount > remaining:
                raise ValueError(
                    f"You can give up to {remaining:,.2f} more currency in the next 12 hours."
                )

            sender_previous = Decimal(sender_wallet.balance)
            recipient_previous = Decimal(recipient_wallet.balance)
            if sender_previous < amount:
                raise ValueError(
                    f"You only have {sender_previous:,.2f} currency in your wallet."
                )
            recipient_new = recipient_previous + amount
            if recipient_new > MAX_ACCOUNT_BALANCE:
                raise ValueError("The recipient's wallet is at its maximum supported balance.")

            sender_wallet.balance = sender_previous - amount
            recipient_wallet.balance = recipient_new
            await record_transaction(
                session,
                guild_id=guild_id,
                transaction_type="player_gift",
                amount=amount,
                actor_discord_id=sender_discord_id,
                sender_discord_id=sender_discord_id,
                recipient_discord_id=recipient_discord_id,
                note="Player gift",
            )
            return sender_previous - amount, recipient_new


async def list_active_shop_items(guild_id: int) -> list[ShopItem]:
    async with session_scope() as session:
        result = await session.scalars(
            select(ShopItem)
            .options(
                load_only(
                    ShopItem.id,
                    ShopItem.guild_id,
                    ShopItem.name,
                    ShopItem.emoji,
                    ShopItem.description,
                    ShopItem.price,
                    ShopItem.stock,
                    ShopItem.discord_role_id,
                    ShopItem.image_content_type,
                )
            )
            .where(ShopItem.guild_id == guild_id, ShopItem.is_active.is_(True))
            .order_by(ShopItem.name, ShopItem.id)
        )
        return list(result.all())


async def purchase_shop_item(
    guild_id: int,
    buyer_discord_id: int,
    shop_item_id: UUID,
    *,
    expected_price: Decimal,
    expected_role_id: int | None,
) -> ShopPurchaseResult:
    async with session_scope() as session:
        async with session.begin():
            item = await session.scalar(
                select(ShopItem)
                .options(
                    load_only(
                        ShopItem.id,
                        ShopItem.guild_id,
                        ShopItem.name,
                        ShopItem.emoji,
                        ShopItem.price,
                        ShopItem.stock,
                        ShopItem.discord_role_id,
                        ShopItem.is_active,
                    )
                )
                .where(
                    ShopItem.guild_id == guild_id,
                    ShopItem.id == shop_item_id,
                    ShopItem.is_active.is_(True),
                )
                .with_for_update()
            )
            if item is None:
                raise ValueError("That shop item is no longer available.")
            if (
                Decimal(item.price) != Decimal(expected_price)
                or item.discord_role_id != expected_role_id
            ):
                raise ValueError("That shop item changed. Reopen `/shop` to review it.")
            if item.stock is not None and item.stock < 1:
                raise ValueError("That shop item is out of stock.")

            players, wallets = await _get_locked_wallet_accounts(
                session,
                guild_id,
                [buyer_discord_id],
            )
            buyer = players[buyer_discord_id]
            wallet = wallets[buyer.id]
            price = Decimal(item.price)
            previous_balance = Decimal(wallet.balance)
            if previous_balance < price:
                raise ValueError(
                    f"You need {price:,.2f} currency, but your wallet only has "
                    f"{previous_balance:,.2f}."
                )
            new_balance = previous_balance - price

            if item.stock is not None:
                item.stock -= 1
            wallet.balance = new_balance
            inventory_item = ShopInventoryItem(
                guild_id=guild_id,
                owner_discord_id=buyer_discord_id,
                shop_item_id=item.id,
                item_name=item.name,
                item_emoji=item.emoji,
                price_paid=price,
                discord_role_id=item.discord_role_id,
                role_fulfillment_status=(
                    "pending" if item.discord_role_id is not None else "not_required"
                ),
            )
            session.add(inventory_item)
            await record_transaction(
                session,
                guild_id=guild_id,
                transaction_type="shop_purchase",
                amount=price,
                actor_discord_id=buyer_discord_id,
                note=f"Shop purchase: {item.emoji} {item.name}"[:500],
            )
            await session.flush()
            return ShopPurchaseResult(
                inventory_item_id=inventory_item.id,
                item_name=item.name,
                item_emoji=item.emoji,
                price_paid=price,
                wallet_balance=new_balance,
                discord_role_id=item.discord_role_id,
            )


async def get_shop_inventory(
    guild_id: int,
    owner_discord_id: int,
    *,
    limit: int = 25,
) -> list[ShopInventoryItem]:
    safe_limit = max(1, min(limit, 100))
    async with session_scope() as session:
        result = await session.scalars(
            select(ShopInventoryItem)
            .where(
                ShopInventoryItem.guild_id == guild_id,
                ShopInventoryItem.owner_discord_id == owner_discord_id,
            )
            .order_by(ShopInventoryItem.created_at.desc(), ShopInventoryItem.id.desc())
            .limit(safe_limit)
        )
        return list(result.all())


async def remove_shop_inventory_item(
    guild_id: int,
    owner_discord_id: int,
    inventory_item_id: UUID,
    *,
    admin_discord_id: int,
    refund: bool,
    reason: str,
) -> ShopInventoryRemovalResult:
    async with session_scope() as session:
        async with session.begin():
            inventory_item = await session.scalar(
                select(ShopInventoryItem)
                .where(
                    ShopInventoryItem.guild_id == guild_id,
                    ShopInventoryItem.owner_discord_id == owner_discord_id,
                    ShopInventoryItem.id == inventory_item_id,
                )
                .with_for_update()
            )
            if inventory_item is None:
                raise ValueError("That purchase receipt was not found for this member.")
            if inventory_item.is_removed:
                raise ValueError("That purchase was already removed.")

            shop_item = await session.scalar(
                select(ShopItem)
                .where(
                    ShopItem.guild_id == guild_id,
                    ShopItem.id == inventory_item.shop_item_id,
                )
                .with_for_update()
            )
            if shop_item is None:
                raise RuntimeError("The shop item associated with this receipt is missing.")
            if shop_item.stock is not None and shop_item.stock >= 2_147_483_647:
                raise ValueError("The item's stock is at its maximum and cannot be restored.")

            wallet_balance: Decimal | None = None
            price_paid = Decimal(inventory_item.price_paid)
            if refund:
                players, wallets = await _get_locked_wallet_accounts(
                    session,
                    guild_id,
                    [owner_discord_id],
                )
                wallet = wallets[players[owner_discord_id].id]
                wallet_balance = Decimal(wallet.balance) + price_paid
                if wallet_balance > MAX_ACCOUNT_BALANCE:
                    raise ValueError("Refund would exceed the member's maximum wallet balance.")
                wallet.balance = wallet_balance
                await record_transaction(
                    session,
                    guild_id=guild_id,
                    transaction_type="shop_refund",
                    amount=price_paid,
                    actor_discord_id=admin_discord_id,
                    recipient_discord_id=owner_discord_id,
                    note=f"Admin shop refund: {reason}"[:500],
                )

            if shop_item.stock is not None:
                shop_item.stock += 1
            role_revocation_status = (
                "pending" if inventory_item.discord_role_id is not None else "not_required"
            )
            inventory_item.is_removed = True
            inventory_item.removed_at = func.now()
            inventory_item.removed_by = admin_discord_id
            inventory_item.removal_refunded = refund
            inventory_item.removal_reason = reason
            inventory_item.role_revocation_status = role_revocation_status
            session.add(
                AdminAuditLog(
                    guild_id=guild_id,
                    actor_discord_id=admin_discord_id,
                    action="shop_inventory_item_removed",
                    target_type="shop_purchase",
                    target_id=str(inventory_item.id),
                    details={
                        "owner_discord_id": owner_discord_id,
                        "item_name": inventory_item.item_name,
                        "price_paid": str(price_paid),
                        "refunded": refund,
                        "reason": reason,
                        "stock_restored": shop_item.stock is not None,
                    },
                )
            )
            return ShopInventoryRemovalResult(
                inventory_item_id=inventory_item.id,
                item_name=inventory_item.item_name,
                price_paid=price_paid,
                wallet_balance=wallet_balance,
                discord_role_id=inventory_item.discord_role_id,
                role_revocation_status=role_revocation_status,
            )


async def set_shop_role_revocation_status(
    guild_id: int,
    inventory_item_id: UUID,
    status: str,
) -> bool:
    if status not in {"revoked", "not_present", "failed"}:
        raise ValueError("Invalid shop role revocation status.")
    async with session_scope() as session:
        async with session.begin():
            result = await session.execute(
                update(ShopInventoryItem)
                .where(
                    ShopInventoryItem.guild_id == guild_id,
                    ShopInventoryItem.id == inventory_item_id,
                    ShopInventoryItem.is_removed.is_(True),
                )
                .values(role_revocation_status=status)
            )
            return result.rowcount == 1


async def set_shop_role_fulfillment_status(
    guild_id: int,
    inventory_item_id: UUID,
    status: str,
) -> bool:
    if status not in {"applied", "failed"}:
        raise ValueError("Invalid shop role fulfillment status.")
    async with session_scope() as session:
        async with session.begin():
            result = await session.execute(
                update(ShopInventoryItem)
                .where(
                    ShopInventoryItem.guild_id == guild_id,
                    ShopInventoryItem.id == inventory_item_id,
                    ShopInventoryItem.role_fulfillment_status == "pending",
                )
                .values(role_fulfillment_status=status)
            )
            return result.rowcount == 1


async def get_or_create_balances(
    guild_id: int,
    discord_user_id: int,
) -> tuple[Decimal, Decimal]:
    """Return a member's wallet and bank balances, creating zeroed accounts if needed."""
    async with session_scope() as session:
        async with session.begin():
            await session.execute(
                pg_insert(Player)
                .values(guild_id=guild_id, discord_user_id=discord_user_id)
                .on_conflict_do_nothing(constraint="uq_player_guild_user")
            )

            player = await session.scalar(
                select(Player).where(
                    Player.guild_id == guild_id,
                    Player.discord_user_id == discord_user_id,
                )
            )
            if player is None:
                raise RuntimeError("Could not create or retrieve the player's economy profile.")

            await session.execute(
                pg_insert(Account)
                .values(
                    [
                        {"player_id": player.id, "account_type": "wallet"},
                        {"player_id": player.id, "account_type": "bank"},
                    ]
                )
                .on_conflict_do_nothing(constraint="uq_account_player_type")
            )

            result = await session.execute(
                select(Account.account_type, Account.balance).where(
                    Account.player_id == player.id
                )
            )
            balances = {account_type: balance for account_type, balance in result.all()}

            return (
                balances.get("wallet", Decimal("0.00")),
                balances.get("bank", Decimal("0.00")),
            )


async def get_player_profile(
    guild_id: int,
    discord_user_id: int,
) -> tuple[Decimal, Decimal, Decimal, int, datetime, int]:
    """Return a member's balances, leaderboard rank, account age, and activity count."""
    wallet, bank = await get_or_create_balances(guild_id, discord_user_id)
    total = wallet + bank

    async with session_scope() as session:
        player = await session.scalar(
            select(Player).where(
                Player.guild_id == guild_id,
                Player.discord_user_id == discord_user_id,
            )
        )
        if player is None:
            raise RuntimeError("Could not retrieve the player's economy profile.")

        ranked_totals = (
            select(
                Player.id.label("player_id"),
                func.sum(Account.balance).label("total_balance"),
            )
            .join(Account, Account.player_id == Player.id)
            .where(Player.guild_id == guild_id)
            .group_by(Player.id)
            .subquery()
        )
        rank = int(
            await session.scalar(
                select(func.count())
                .select_from(ranked_totals)
                .where(ranked_totals.c.total_balance > total)
            )
            or 0
        ) + 1

        member_activity = or_(
            EconomyTransaction.sender_discord_id == discord_user_id,
            EconomyTransaction.recipient_discord_id == discord_user_id,
            EconomyTransaction.actor_discord_id == discord_user_id,
        )
        transaction_count = await session.scalar(
            select(func.count(EconomyTransaction.id)).where(
                EconomyTransaction.guild_id == guild_id,
                member_activity,
            )
        )

        return (
            wallet,
            bank,
            total,
            rank,
            player.created_at,
            int(transaction_count or 0),
        )


async def get_leaderboard_page(
    guild_id: int,
    *,
    limit: int = 10,
    offset: int = 0,
) -> tuple[list[tuple[int, Decimal]], int]:
    """Return one leaderboard page and the total number of ranked members."""
    from sqlalchemy import func

    safe_limit = max(1, min(limit, 25))
    safe_offset = max(0, offset)
    async with session_scope() as session:
        total_count = await session.scalar(
            select(func.count(func.distinct(Player.id)))
            .join(Account, Account.player_id == Player.id)
            .where(Player.guild_id == guild_id)
        )
        result = await session.execute(
            select(
                Player.discord_user_id,
                func.sum(Account.balance).label("total_balance"),
            )
            .join(Account, Account.player_id == Player.id)
            .where(Player.guild_id == guild_id)
            .group_by(Player.id, Player.discord_user_id)
            .order_by(
                func.sum(Account.balance).desc(),
                Player.discord_user_id.asc(),
            )
            .limit(safe_limit)
            .offset(safe_offset)
        )
        entries = [
            (discord_user_id, total_balance)
            for discord_user_id, total_balance in result.all()
        ]
        return entries, int(total_count or 0)


async def get_transaction_history_page(
    guild_id: int,
    discord_user_id: int,
    *,
    limit: int = 10,
    offset: int = 0,
) -> tuple[list[EconomyTransaction], int]:
    """Return one member's sent, received, and actor-initiated transaction history."""
    safe_limit = max(1, min(limit, 25))
    safe_offset = max(0, offset)
    member_activity = or_(
        EconomyTransaction.sender_discord_id == discord_user_id,
        EconomyTransaction.recipient_discord_id == discord_user_id,
        EconomyTransaction.actor_discord_id == discord_user_id,
    )

    async with session_scope() as session:
        total_count = await session.scalar(
            select(func.count(EconomyTransaction.id)).where(
                EconomyTransaction.guild_id == guild_id,
                member_activity,
            )
        )
        result = await session.execute(
            select(EconomyTransaction)
            .where(
                EconomyTransaction.guild_id == guild_id,
                member_activity,
            )
            .order_by(
                EconomyTransaction.created_at.desc(),
                EconomyTransaction.id.desc(),
            )
            .limit(safe_limit)
            .offset(safe_offset)
        )
        return list(result.scalars().all()), int(total_count or 0)


async def has_admin_history_access(
    guild_id: int,
    discord_user_id: int,
    role_ids: list[int],
) -> bool:
    """Check explicit per-guild user or role grants for cross-member history access."""
    async with session_scope() as session:
        user_grant = await session.scalar(
            select(AdminUserGrant.id).where(
                AdminUserGrant.guild_id == guild_id,
                AdminUserGrant.discord_user_id == discord_user_id,
                AdminUserGrant.is_active.is_(True),
            ).limit(1)
        )
        if user_grant is not None:
            return True

        if not role_ids:
            return False

        role_grant = await session.scalar(
            select(AdminRoleGrant.id).where(
                AdminRoleGrant.guild_id == guild_id,
                AdminRoleGrant.discord_role_id.in_(role_ids),
                AdminRoleGrant.is_active.is_(True),
            ).limit(1)
        )
        return role_grant is not None


async def apply_admin_balance_adjustment(
    guild_id: int,
    actor_discord_id: int,
    target_discord_id: int,
    account_type: str,
    amount: Decimal,
    action: str,
    reason: str,
) -> tuple[Decimal, Decimal]:
    if account_type not in {"wallet", "bank"}:
        raise ValueError("Choose either wallet or personal bank.")
    if action not in {"add", "subtract"}:
        raise ValueError("Invalid balance adjustment.")
    amount = Decimal(amount)
    if (
        not amount.is_finite()
        or amount <= 0
        or amount > MAX_ACCOUNT_BALANCE
    ):
        raise ValueError("Enter a positive amount with no more than two decimal places.")
    try:
        has_extra_precision = amount.quantize(MONEY_CENT) != amount
    except InvalidOperation as error:
        raise ValueError("Enter a positive amount with no more than two decimal places.") from error
    if has_extra_precision:
        raise ValueError("Enter a positive amount with no more than two decimal places.")

    async with session_scope() as session:
        async with session.begin():
            await session.execute(
                pg_insert(Player)
                .values(guild_id=guild_id, discord_user_id=target_discord_id)
                .on_conflict_do_nothing(constraint="uq_player_guild_user")
            )
            player = await session.scalar(
                select(Player)
                .where(
                    Player.guild_id == guild_id,
                    Player.discord_user_id == target_discord_id,
                )
                .with_for_update()
            )
            if player is None:
                raise RuntimeError("Could not load the member's economy profile.")

            await session.execute(
                pg_insert(Account)
                .values(player_id=player.id, account_type=account_type)
                .on_conflict_do_nothing(constraint="uq_account_player_type")
            )
            account = await session.scalar(
                select(Account)
                .where(
                    Account.player_id == player.id,
                    Account.account_type == account_type,
                )
                .with_for_update()
            )
            if account is None:
                raise RuntimeError("Could not load the selected account.")

            previous_balance = Decimal(account.balance)
            delta = amount if action == "add" else -amount
            new_balance = previous_balance + delta
            if new_balance < 0:
                raise ValueError(
                    f"Cannot subtract {amount:,.2f}; the member only has "
                    f"{previous_balance:,.2f} in their {account_type}."
                )
            if new_balance > MAX_ACCOUNT_BALANCE:
                raise ValueError("The new balance exceeds the supported account limit.")

            account.balance = new_balance
            await record_transaction(
                session,
                guild_id=guild_id,
                transaction_type=f"admin_balance_{action}",
                amount=amount,
                actor_discord_id=actor_discord_id,
                sender_discord_id=target_discord_id if action == "subtract" else None,
                recipient_discord_id=target_discord_id if action == "add" else None,
                note=f"Admin {action}: {reason}"[:500],
            )
            session.add(
                AdminAuditLog(
                    guild_id=guild_id,
                    actor_discord_id=actor_discord_id,
                    action=f"balance_{action}",
                    target_type="discord_user",
                    target_id=str(target_discord_id),
                    details={
                        "account_type": account_type,
                        "amount": str(amount),
                        "previous_balance": str(previous_balance),
                        "new_balance": str(new_balance),
                        "reason": reason,
                    },
                )
            )
            return previous_balance, new_balance


async def record_transaction(
    session,
    *,
    guild_id: int,
    transaction_type: str,
    amount: Decimal,
    actor_discord_id: int | None = None,
    sender_discord_id: int | None = None,
    recipient_discord_id: int | None = None,
    fee: Decimal = Decimal("0.00"),
    note: str | None = None,
) -> EconomyTransaction:
    """Stage an immutable history row in the caller's active balance transaction.

    Call this before committing the same session transaction that changes balances.
    The caller owns the transaction boundary so a balance update and its history
    record can commit or roll back together.
    """
    amount = Decimal(amount)
    fee = Decimal(fee)
    if amount <= 0:
        raise ValueError("Transaction amount must be greater than zero.")
    if fee < 0:
        raise ValueError("Transaction fee cannot be negative.")

    record = EconomyTransaction(
        guild_id=guild_id,
        actor_discord_id=actor_discord_id,
        sender_discord_id=sender_discord_id,
        recipient_discord_id=recipient_discord_id,
        transaction_type=transaction_type[:32],
        amount=amount,
        fee=fee,
        note=note[:500] if note else None,
    )
    session.add(record)
    return record
