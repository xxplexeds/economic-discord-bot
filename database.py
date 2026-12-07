from __future__ import annotations

import logging
import os
from contextlib import asynccontextmanager
from collections.abc import AsyncIterator

from dotenv import load_dotenv
from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from models import Base

load_dotenv()
logger = logging.getLogger("fihcoin.database")

_engine = None
_session_factory: async_sessionmaker[AsyncSession] | None = None


def _database_url() -> str:
    url = os.getenv("DATABASE_URL", "").strip()
    if not url:
        raise RuntimeError("DATABASE_URL is not configured.")

    # Railway may provide postgres:// or postgresql:// URLs. SQLAlchemy's
    # async engine requires the asyncpg dialect.
    if url.startswith("postgres://"):
        url = url.replace("postgres://", "postgresql+asyncpg://", 1)
    elif url.startswith("postgresql://"):
        url = url.replace("postgresql://", "postgresql+asyncpg://", 1)

    return url


def get_engine():
    global _engine, _session_factory

    if _engine is None:
        _engine = create_async_engine(
            _database_url(),
            pool_pre_ping=True,
            pool_size=5,
            max_overflow=5,
        )
        _session_factory = async_sessionmaker(
            bind=_engine,
            class_=AsyncSession,
            expire_on_commit=False,
        )

    return _engine


async def initialize_database() -> None:
    """Verify PostgreSQL connectivity and create the initial schema if needed."""
    engine = get_engine()

    async with engine.begin() as connection:
        # The bot and API may boot at the same time. Serialize the initial
        # create_all operation so they cannot race to create the same tables.
        await connection.execute(text("SELECT pg_advisory_xact_lock(68421057)"))
        await connection.execute(
            text(
                """
                DO $$
                BEGIN
                    IF to_regclass('clans') IS NOT NULL
                       AND to_regclass('banks') IS NULL THEN
                        ALTER TABLE clans RENAME TO banks;
                    END IF;
                    IF to_regclass('clan_memberships') IS NOT NULL
                       AND to_regclass('bank_memberships') IS NULL THEN
                        ALTER TABLE clan_memberships RENAME TO bank_memberships;
                    END IF;
                    IF to_regclass('clan_invites') IS NOT NULL
                       AND to_regclass('bank_invites') IS NULL THEN
                        ALTER TABLE clan_invites RENAME TO bank_invites;
                    END IF;
                END
                $$;
                """
            )
        )
        await connection.run_sync(Base.metadata.create_all)
        await connection.execute(
            text("ALTER TABLE banks ADD COLUMN IF NOT EXISTS admin_status VARCHAR(16) NOT NULL DEFAULT 'unverified'")
        )
        await connection.execute(
            text(
                """
                INSERT INTO accounts (id, player_id, account_type, balance)
                SELECT gen_random_uuid(), old_bank.player_id, 'wallet', 0
                FROM accounts AS old_bank
                WHERE old_bank.account_type = 'bank'
                ON CONFLICT (player_id, account_type) DO NOTHING
                """
            )
        )
        await connection.execute(
            text(
                """
                UPDATE accounts AS wallet
                SET balance = wallet.balance + old_bank.balance,
                    updated_at = now()
                FROM accounts AS old_bank
                WHERE wallet.player_id = old_bank.player_id
                  AND wallet.account_type = 'wallet'
                  AND old_bank.account_type = 'bank'
                """
            )
        )
        await connection.execute(
            text("DELETE FROM accounts WHERE account_type = 'bank'")
        )
        await connection.execute(
            text(
                "ALTER TABLE accounts "
                "DROP CONSTRAINT IF EXISTS ck_account_type"
            )
        )
        await connection.execute(
            text(
                "ALTER TABLE accounts "
                "ADD CONSTRAINT ck_account_type CHECK (account_type = 'wallet')"
            )
        )
        await connection.execute(
            text(
                "ALTER TABLE challenges "
                "ADD COLUMN IF NOT EXISTS completed_at TIMESTAMPTZ"
            )
        )
        await connection.execute(
            text(
                "ALTER TABLE economy_transactions "
                "ADD COLUMN IF NOT EXISTS logged_at TIMESTAMPTZ"
            )
        )
        await connection.execute(
            text(
                "ALTER TABLE bank_transactions "
                "ADD COLUMN IF NOT EXISTS logged_at TIMESTAMPTZ"
            )
        )
        await connection.execute(
            text(
                "ALTER TABLE admin_audit_logs "
                "ADD COLUMN IF NOT EXISTS logged_at TIMESTAMPTZ"
            )
        )
        await connection.execute(
            text(
                "ALTER TABLE log_channel_configs "
                "ALTER COLUMN channel_id DROP NOT NULL, "
                "ADD COLUMN IF NOT EXISTS delivery_method VARCHAR(16) "
                "NOT NULL DEFAULT 'bot', "
                "ADD COLUMN IF NOT EXISTS webhook_id BIGINT"
            )
        )
        await connection.execute(
            text(
                "ALTER TABLE log_channel_configs "
                "DROP CONSTRAINT IF EXISTS ck_log_channel_delivery_method"
            )
        )
        await connection.execute(
            text(
                "ALTER TABLE log_channel_configs "
                "ADD CONSTRAINT ck_log_channel_delivery_method "
                "CHECK (delivery_method IN ('bot', 'webhook'))"
            )
        )
        await connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_transactions_guild_log_pending "
                "ON economy_transactions (guild_id, logged_at, created_at)"
            )
        )
        await connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_bank_transactions_guild_log_pending "
                "ON bank_transactions (guild_id, logged_at, created_at)"
            )
        )
        await connection.execute(
            text(
                "CREATE INDEX IF NOT EXISTS ix_admin_audit_guild_log_pending "
                "ON admin_audit_logs (guild_id, logged_at, created_at)"
            )
        )
        await connection.execute(
            text(
                "ALTER TABLE shop_items "
                "ADD COLUMN IF NOT EXISTS image_data BYTEA, "
                "ADD COLUMN IF NOT EXISTS image_content_type VARCHAR(32)"
            )
        )
        await connection.execute(
            text(
                "ALTER TABLE shop_inventory_items "
                "ADD COLUMN IF NOT EXISTS role_revocation_status VARCHAR(20) "
                "NOT NULL DEFAULT 'not_required', "
                "ADD COLUMN IF NOT EXISTS is_removed BOOLEAN NOT NULL DEFAULT false, "
                "ADD COLUMN IF NOT EXISTS removed_at TIMESTAMPTZ, "
                "ADD COLUMN IF NOT EXISTS removed_by BIGINT, "
                "ADD COLUMN IF NOT EXISTS removal_refunded BOOLEAN NOT NULL DEFAULT false, "
                "ADD COLUMN IF NOT EXISTS removal_reason TEXT"
            )
        )
        await connection.execute(
            text(
                "ALTER TABLE shop_inventory_items "
                "DROP CONSTRAINT IF EXISTS ck_shop_inventory_role_revocation_status"
            )
        )
        await connection.execute(
            text(
                "ALTER TABLE shop_inventory_items "
                "ADD CONSTRAINT ck_shop_inventory_role_revocation_status "
                "CHECK (role_revocation_status IN "
                "('not_required', 'pending', 'revoked', 'not_present', 'failed'))"
            )
        )
        await connection.execute(
            text(
                "ALTER TABLE banks "
                "ADD COLUMN IF NOT EXISTS balance NUMERIC(20, 2) NOT NULL DEFAULT 0.00"
            )
        )
        await connection.execute(
            text(
                "ALTER TABLE banks "
                "ADD COLUMN IF NOT EXISTS upgrade_level INTEGER NOT NULL DEFAULT 1"
            )
        )
        await connection.execute(
            text(
                "ALTER TABLE banks "
                "ADD COLUMN IF NOT EXISTS description TEXT, "
                "ADD COLUMN IF NOT EXISTS banner_url TEXT, "
                "ADD COLUMN IF NOT EXISTS logo_url TEXT, "
                "ADD COLUMN IF NOT EXISTS banner_data BYTEA, "
                "ADD COLUMN IF NOT EXISTS banner_content_type VARCHAR(32), "
                "ADD COLUMN IF NOT EXISTS logo_data BYTEA, "
                "ADD COLUMN IF NOT EXISTS logo_content_type VARCHAR(32)"
            )
        )
        await connection.execute(
            text(
                """
                DO $$
                BEGIN
                    IF NOT EXISTS (
                        SELECT 1 FROM pg_constraint
                        WHERE conrelid = 'banks'::regclass
                          AND conname = 'ck_bank_nonnegative_balance'
                    ) THEN
                        ALTER TABLE banks
                        ADD CONSTRAINT ck_bank_nonnegative_balance CHECK (balance >= 0);
                    END IF;
                    IF NOT EXISTS (
                        SELECT 1 FROM pg_constraint
                        WHERE conrelid = 'banks'::regclass
                          AND conname = 'ck_bank_upgrade_level'
                    ) THEN
                        ALTER TABLE banks
                        ADD CONSTRAINT ck_bank_upgrade_level
                        CHECK (upgrade_level BETWEEN 1 AND 10);
                    END IF;
                END
                $$;
                """
            )
        )

    logger.info("PostgreSQL connection verified; database schema is ready.")


async def check_database_connection() -> bool:
    engine = get_engine()
    async with engine.connect() as connection:
        await connection.execute(text("SELECT 1"))
    return True



@asynccontextmanager
async def session_scope() -> AsyncIterator[AsyncSession]:
    """Provide a scoped async session; callers control transaction boundaries."""
    get_engine()
    if _session_factory is None:
        raise RuntimeError("Database session factory was not initialized.")

    async with _session_factory() as session:
        yield session


async def get_session() -> AsyncIterator[AsyncSession]:
    get_engine()
    if _session_factory is None:
        raise RuntimeError("Database session factory was not initialized.")

    async with _session_factory() as session:
        yield session


async def close_database() -> None:
    global _engine, _session_factory

    if _engine is not None:
        await _engine.dispose()

    _engine = None
    _session_factory = None
