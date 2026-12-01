from __future__ import annotations

from sqlalchemy import select

from database import session_scope
from models import (
    BalanceCommandRoleGrant,
    EconomyTestAccessSettings,
    EconomyTestRoleGrant,
)

BALANCE_COMMAND_MANAGER_DISCORD_ID = 777341204047331348


def can_manage_balance_command_roles(discord_user_id: int) -> bool:
    return discord_user_id == BALANCE_COMMAND_MANAGER_DISCORD_ID


def can_run_balance_commands(
    discord_user_id: int,
    member_role_ids: list[int],
    assigned_role_ids: set[int],
) -> bool:
    return can_manage_balance_command_roles(discord_user_id) or bool(
        assigned_role_ids.intersection(member_role_ids)
    )


async def has_balance_command_access(
    guild_id: int,
    discord_user_id: int,
    role_ids: list[int],
) -> bool:
    if can_manage_balance_command_roles(discord_user_id):
        return True
    if not role_ids:
        return False
    async with session_scope() as session:
        grants = await session.scalars(
            select(BalanceCommandRoleGrant.discord_role_id).where(
                BalanceCommandRoleGrant.guild_id == guild_id,
                BalanceCommandRoleGrant.discord_role_id.in_(role_ids),
                BalanceCommandRoleGrant.is_active.is_(True),
            )
        )
        assigned_role_ids = set(grants.all())
    return can_run_balance_commands(discord_user_id, role_ids, assigned_role_ids)


def can_run_economy_test_commands(
    discord_user_id: int,
    member_role_ids: list[int],
    *,
    enabled: bool,
    assigned_role_ids: set[int],
) -> bool:
    if not enabled:
        return True
    return can_manage_balance_command_roles(discord_user_id) or bool(
        assigned_role_ids.intersection(member_role_ids)
    )


async def has_economy_test_command_access(
    guild_id: int,
    discord_user_id: int,
    role_ids: list[int],
) -> bool:
    async with session_scope() as session:
        settings = await session.get(EconomyTestAccessSettings, guild_id)
        enabled = settings.enabled if settings is not None else True
        if not enabled or can_manage_balance_command_roles(discord_user_id):
            return True
        if not role_ids:
            return False
        grants = await session.scalars(
            select(EconomyTestRoleGrant.discord_role_id).where(
                EconomyTestRoleGrant.guild_id == guild_id,
                EconomyTestRoleGrant.discord_role_id.in_(role_ids),
                EconomyTestRoleGrant.is_active.is_(True),
            )
        )
        assigned_role_ids = set(grants.all())
    return can_run_economy_test_commands(
        discord_user_id,
        role_ids,
        enabled=enabled,
        assigned_role_ids=assigned_role_ids,
    )
