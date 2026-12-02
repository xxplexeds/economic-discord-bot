from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Optional, Sequence
from uuid import UUID

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.orm import load_only

from database import session_scope
from economy import MAX_ACCOUNT_BALANCE, record_transaction
from models import Account, AdminAuditLog, Challenge, ChallengeChannelConfig, Player


def new_challenge(
    *,
    guild_id: int,
    created_by: int,
    title: str,
    location: str,
    description: Optional[str],
    banner_data: Optional[bytes],
    banner_content_type: Optional[str],
) -> Challenge:
    return Challenge(
        guild_id=guild_id,
        created_by=created_by,
        title=title,
        location=location,
        description=description,
        banner_data=banner_data,
        banner_content_type=banner_content_type,
    )


async def create_challenge(
    *,
    guild_id: int,
    created_by: int,
    title: str,
    location: str,
    description: Optional[str],
    banner_data: Optional[bytes],
    banner_content_type: Optional[str],
) -> Challenge:
    async with session_scope() as session:
        async with session.begin():
            challenge = new_challenge(
                guild_id=guild_id,
                created_by=created_by,
                title=title,
                location=location,
                description=description,
                banner_data=banner_data,
                banner_content_type=banner_content_type,
            )
            session.add(challenge)
            await session.flush()
            session.add(
                AdminAuditLog(
                    guild_id=guild_id,
                    actor_discord_id=created_by,
                    action="challenge_created",
                    target_type="challenge",
                    target_id=str(challenge.id),
                    details={"title": title, "location": location},
                )
            )
            return challenge


async def get_challenge_channel_id(guild_id: int) -> Optional[int]:
    async with session_scope() as session:
        config = await session.get(ChallengeChannelConfig, guild_id)
        return config.channel_id if config is not None else None


async def get_pending_challenges(*, limit: int = 20) -> list[Challenge]:
    async with session_scope() as session:
        results = await session.scalars(
            select(Challenge)
            .options(
                load_only(
                    Challenge.id,
                    Challenge.guild_id,
                    Challenge.created_by,
                    Challenge.title,
                    Challenge.location,
                    Challenge.description,
                    Challenge.banner_content_type,
                    Challenge.created_at,
                )
            )
            .where(Challenge.published_at.is_(None))
            .order_by(Challenge.created_at, Challenge.id)
            .limit(max(1, min(limit, 100)))
        )
        return list(results.all())


async def list_recent_challenges(guild_id: int, *, limit: int = 20) -> list[Challenge]:
    async with session_scope() as session:
        results = await session.scalars(
            select(Challenge)
            .options(
                load_only(
                    Challenge.id,
                    Challenge.guild_id,
                    Challenge.created_by,
                    Challenge.title,
                    Challenge.location,
                    Challenge.description,
                    Challenge.banner_content_type,
                    Challenge.discord_channel_id,
                    Challenge.discord_message_id,
                    Challenge.published_at,
                    Challenge.completed_at,
                    Challenge.last_publish_error,
                    Challenge.created_at,
                )
            )
            .where(Challenge.guild_id == guild_id)
            .order_by(Challenge.created_at.desc(), Challenge.id.desc())
            .limit(max(1, min(limit, 100)))
        )
        return list(results.all())


async def list_active_challenges(guild_id: int, *, limit: int = 25) -> list[Challenge]:
    async with session_scope() as session:
        results = await session.scalars(
            select(Challenge)
            .options(load_only(Challenge.id, Challenge.title, Challenge.created_at))
            .where(
                Challenge.guild_id == guild_id,
                Challenge.published_at.is_not(None),
                Challenge.completed_at.is_(None),
            )
            .order_by(Challenge.created_at.desc(), Challenge.id.desc())
            .limit(max(1, min(limit, 25)))
        )
        return list(results.all())


def _validate_challenge_reward_amount(amount: Decimal) -> Decimal:
    try:
        value = Decimal(amount)
    except (InvalidOperation, TypeError, ValueError) as error:
        raise ValueError("Reward amounts must be positive, with up to two decimal places.") from error
    if not value.is_finite() or value <= 0 or value > MAX_ACCOUNT_BALANCE:
        raise ValueError("Reward amounts must be positive, with up to two decimal places.")
    try:
        if value.quantize(Decimal("0.01")) != value:
            raise ValueError("Reward amounts must be positive, with up to two decimal places.")
    except InvalidOperation as error:
        raise ValueError("Reward amounts must be positive, with up to two decimal places.") from error
    return value


async def award_challenge_rewards(
    *,
    guild_id: int,
    challenge_id: UUID,
    actor_discord_id: int,
    winners: Sequence[int],
    participants: Sequence[int],
    winner_price: Optional[Decimal],
    participants_price: Optional[Decimal],
) -> tuple[str, int, int]:
    winner_ids = list(dict.fromkeys(winners))
    participant_ids = list(dict.fromkeys(participants))
    if not winner_ids and not participant_ids:
        raise ValueError("Select at least one winner or participant.")
    if winner_price is not None and not winner_ids:
        raise ValueError("Select winners or omit the winner price.")
    if participants_price is not None and not participant_ids:
        raise ValueError("Select participants or omit the participant price.")
    if any(user_id <= 0 for user_id in winner_ids + participant_ids):
        raise ValueError("Challenge rewards can only be sent to server members.")
    winner_amount = (
        _validate_challenge_reward_amount(winner_price)
        if winner_ids and winner_price is not None
        else None
    )
    participant_amount = (
        _validate_challenge_reward_amount(participants_price)
        if participant_ids and participants_price is not None
        else None
    )
    if winner_ids and winner_amount is None:
        raise ValueError("Enter a winner price when selecting winners.")
    if participant_ids and participant_amount is None:
        raise ValueError("Enter a participant price when selecting participants.")

    async with session_scope() as session:
        async with session.begin():
            challenge = await session.scalar(
                select(Challenge)
                .where(
                    Challenge.id == challenge_id,
                    Challenge.guild_id == guild_id,
                )
                .with_for_update()
            )
            if challenge is None or challenge.published_at is None:
                raise ValueError("That challenge is not published or does not exist.")
            if challenge.completed_at is not None:
                raise ValueError("That challenge has already been completed and rewarded.")

            rewards = sorted(
                [
                    *((user_id, winner_amount, "winner") for user_id in winner_ids),
                    *((user_id, participant_amount, "participant") for user_id in participant_ids),
                ],
                key=lambda reward: reward[0],
            )
            for user_id, amount, reward_type in rewards:
                await session.execute(
                    pg_insert(Player)
                    .values(guild_id=guild_id, discord_user_id=user_id)
                    .on_conflict_do_nothing(constraint="uq_player_guild_user")
                )
                player = await session.scalar(
                    select(Player)
                    .where(
                        Player.guild_id == guild_id,
                        Player.discord_user_id == user_id,
                    )
                    .with_for_update()
                )
                if player is None:
                    raise RuntimeError("Could not load a challenge recipient's economy profile.")

                await session.execute(
                    pg_insert(Account)
                    .values(player_id=player.id, account_type="wallet")
                    .on_conflict_do_nothing(constraint="uq_account_player_type")
                )
                account = await session.scalar(
                    select(Account)
                    .where(
                        Account.player_id == player.id,
                        Account.account_type == "wallet",
                    )
                    .with_for_update()
                )
                if account is None:
                    raise RuntimeError("Could not load a challenge recipient's wallet.")

                previous_balance = Decimal(account.balance)
                new_balance = previous_balance + amount
                if new_balance > MAX_ACCOUNT_BALANCE:
                    raise ValueError(
                        f"<@{user_id}>'s wallet would exceed the maximum supported balance."
                    )
                account.balance = new_balance
                await record_transaction(
                    session,
                    guild_id=guild_id,
                    transaction_type="challenge_reward",
                    amount=amount,
                    actor_discord_id=actor_discord_id,
                    recipient_discord_id=user_id,
                    note=f"Challenge {reward_type} reward: {challenge.title}",
                )

            challenge.completed_at = func.now()
            session.add(
                AdminAuditLog(
                    guild_id=guild_id,
                    actor_discord_id=actor_discord_id,
                    action="challenge_rewards_awarded",
                    target_type="challenge",
                    target_id=str(challenge.id),
                    details={
                        "winner_ids": winner_ids,
                        "participant_ids": participant_ids,
                        "winner_price": str(winner_amount) if winner_amount is not None else None,
                        "participants_price": (
                            str(participant_amount)
                            if participant_amount is not None
                            else None
                        ),
                    },
                )
            )
            return challenge.title, len(winner_ids), len(participant_ids)


async def get_challenge_banner(challenge_id: UUID) -> tuple[Optional[bytes], Optional[str]]:
    async with session_scope() as session:
        row = await session.execute(
            select(Challenge.banner_data, Challenge.banner_content_type).where(
                Challenge.id == challenge_id
            )
        )
        result = row.one_or_none()
        if result is None:
            return None, None
        data, content_type = result
        return data, content_type


async def mark_challenge_published(
    challenge_id: UUID,
    *,
    channel_id: int,
    message_id: int,
) -> bool:
    async with session_scope() as session:
        result = await session.execute(
            update(Challenge)
            .where(Challenge.id == challenge_id, Challenge.published_at.is_(None))
            .values(
                discord_channel_id=channel_id,
                discord_message_id=message_id,
                published_at=func.now(),
                last_publish_error=None,
            )
        )
        await session.commit()
        return result.rowcount == 1


async def mark_challenge_publish_failed(challenge_id: UUID, error: str) -> None:
    async with session_scope() as session:
        await session.execute(
            update(Challenge)
            .where(Challenge.id == challenge_id, Challenge.published_at.is_(None))
            .values(last_publish_error=error[:500])
        )
        await session.commit()
