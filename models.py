from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Optional

from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Integer,
    JSON, LargeBinary, Numeric, String, Text, UniqueConstraint, func,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    pass


class Player(Base):
    __tablename__ = "players"
    __table_args__ = (
        UniqueConstraint("guild_id", "discord_user_id", name="uq_player_guild_user"),
        Index("ix_players_discord_user_id", "discord_user_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    discord_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class Bank(Base):
    __tablename__ = "banks"
    __table_args__ = (
        UniqueConstraint("guild_id", "normalized_name", name="uq_bank_guild_name"),
        UniqueConstraint("guild_id", "owner_discord_id", name="uq_bank_guild_owner"),
        CheckConstraint("balance >= 0", name="ck_bank_nonnegative_balance"),
        CheckConstraint("upgrade_level BETWEEN 1 AND 10", name="ck_bank_upgrade_level"),
        Index("ix_banks_guild_created", "guild_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(32), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(64), nullable=False)
    owner_discord_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    admin_status: Mapped[str] = mapped_column(String(16), nullable=False, default="unverified", server_default="unverified")
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    banner_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    logo_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    banner_data: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    banner_content_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    logo_data: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    logo_content_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    balance: Mapped[Decimal] = mapped_column(
        Numeric(20, 2),
        nullable=False,
        default=Decimal("0.00"),
        server_default="0.00",
    )
    upgrade_level: Mapped[int] = mapped_column(Integer, nullable=False, default=1, server_default="1")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class BankSystemSettings(Base):
    """Per-guild bank availability and operational controls."""
    __tablename__ = "bank_system_settings"

    guild_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    bank_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    maintenance_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    allow_creation: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    allow_transfers: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    allow_invitations: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    maintenance_message: Mapped[str] = mapped_column(
        String(500),
        nullable=False,
        default="The bank is temporarily unavailable. Please try again later.",
        server_default="The bank is temporarily unavailable. Please try again later.",
    )
    updated_by: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class BadgeAssignment(Base):
    """A manually granted badge attached to one member or Discord role."""
    __tablename__ = "badge_assignments"
    __table_args__ = (
        CheckConstraint("target_type IN ('user', 'role')", name="ck_badge_assignment_target_type"),
        UniqueConstraint(
            "guild_id", "target_type", "target_id", "badge_type",
            name="uq_badge_assignment_target_type",
        ),
        Index("ix_badge_assignments_guild_target", "guild_id", "target_type", "target_id"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    target_type: Mapped[str] = mapped_column(String(8), nullable=False)
    target_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    badge_type: Mapped[str] = mapped_column(String(32), nullable=False)
    assigned_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class MemberBadgePreference(Base):
    """Badge visibility preferences for an individual economy member."""
    __tablename__ = "member_badge_preferences"
    __table_args__ = (
        UniqueConstraint("guild_id", "discord_user_id", name="uq_member_badge_preference"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    discord_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    hidden_badge_types: Mapped[list[str]] = mapped_column(JSON, nullable=False, default=list, server_default="[]")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class BadgeAsset(Base):
    """Uploaded badge artwork used by the dashboard and Discord emoji sync."""
    __tablename__ = "badge_assets"
    __table_args__ = (
        UniqueConstraint("guild_id", "badge_type", name="uq_badge_asset_guild_type"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    badge_type: Mapped[str] = mapped_column(String(32), nullable=False)
    file_name: Mapped[str] = mapped_column(String(128), nullable=False)
    content_type: Mapped[str] = mapped_column(String(64), nullable=False, default="image/png")
    image_data: Mapped[bytes] = mapped_column(LargeBinary, nullable=False)
    updated_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class BankMembership(Base):
    __tablename__ = "bank_memberships"
    __table_args__ = (
        UniqueConstraint("guild_id", "discord_user_id", name="uq_bank_member_guild_user"),
        UniqueConstraint("bank_id", "discord_user_id", name="uq_bank_member_bank_user"),
        Index("ix_bank_memberships_bank_joined", "bank_id", "joined_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    bank_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("banks.id", ondelete="CASCADE"),
        nullable=False,
    )
    discord_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    joined_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class BankInvite(Base):
    __tablename__ = "bank_invites"
    __table_args__ = (
        UniqueConstraint("guild_id", "bank_id", "invitee_discord_id", name="uq_bank_invite_target"),
        CheckConstraint(
            "status IN ('pending', 'accepted', 'declined', 'cancelled')",
            name="ck_bank_invite_status",
        ),
        Index("ix_bank_invites_guild_invitee_status", "guild_id", "invitee_discord_id", "status"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    bank_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("banks.id", ondelete="CASCADE"),
        nullable=False,
    )
    inviter_discord_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    invitee_discord_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", server_default="pending")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class BankRequest(Base):
    __tablename__ = "bank_requests"
    __table_args__ = (
        CheckConstraint("action IN ('deposit', 'withdraw')", name="ck_bank_request_action"),
        CheckConstraint(
            "status IN ('pending', 'approved', 'declined', 'cancelled', 'failed')",
            name="ck_bank_request_status",
        ),
        CheckConstraint("amount > 0", name="ck_bank_request_positive_amount"),
        Index("ix_bank_requests_bank_status_created", "bank_id", "status", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    bank_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("banks.id", ondelete="CASCADE"),
        nullable=False,
    )
    requester_discord_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    action: Mapped[str] = mapped_column(String(16), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending", server_default="pending")
    reviewer_discord_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    responded_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class BankTransaction(Base):
    __tablename__ = "bank_transactions"
    __table_args__ = (
        CheckConstraint(
            "action IN ('deposit', 'withdraw', 'upgrade', 'ownership_transfer')",
            name="ck_bank_transaction_action",
        ),
        CheckConstraint("amount >= 0", name="ck_bank_transaction_nonnegative_amount"),
        CheckConstraint("balance_after >= 0", name="ck_bank_transaction_nonnegative_balance"),
        Index("ix_bank_transactions_bank_created", "bank_id", "created_at"),
        Index("ix_bank_transactions_guild_log_pending", "guild_id", "logged_at", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    bank_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("banks.id", ondelete="CASCADE"),
        nullable=False,
    )
    actor_discord_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    balance_after: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    note: Mapped[Optional[str]] = mapped_column(String(250), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    logged_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class Account(Base):
    __tablename__ = "accounts"
    __table_args__ = (
        UniqueConstraint("player_id", "account_type", name="uq_account_player_type"),
        CheckConstraint("account_type = 'wallet'", name="ck_account_type"),
        CheckConstraint("balance >= 0", name="ck_account_nonnegative_balance"),
        Index("ix_accounts_player_id", "player_id"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    player_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("players.id", ondelete="CASCADE"), nullable=False)
    account_type: Mapped[str] = mapped_column(String(16), nullable=False)
    balance: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False, default=Decimal("0.00"), server_default="0.00")
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class EconomyTransaction(Base):
    __tablename__ = "economy_transactions"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_transaction_positive_amount"),
        CheckConstraint("fee >= 0", name="ck_transaction_nonnegative_fee"),
        Index("ix_transactions_guild_created", "guild_id", "created_at"),
        Index("ix_transactions_actor_created", "actor_discord_id", "created_at"),
        Index("ix_transactions_sender_created", "sender_discord_id", "created_at"),
        Index("ix_transactions_recipient_created", "recipient_discord_id", "created_at"),
        Index("ix_transactions_guild_log_pending", "guild_id", "logged_at", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    actor_discord_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    sender_discord_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    recipient_discord_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    transaction_type: Mapped[str] = mapped_column(String(32), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    fee: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False, default=Decimal("0.00"), server_default="0.00")
    note: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    logged_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class DailyRewardClaim(Base):
    __tablename__ = "daily_reward_claims"
    __table_args__ = (
        UniqueConstraint(
            "guild_id",
            "discord_user_id",
            "claimed_on_utc",
            name="uq_daily_reward_guild_user_date",
        ),
        CheckConstraint(
            "amount BETWEEN 300 AND 1000",
            name="ck_daily_reward_claim_amount_range",
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    discord_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    claimed_on_utc: Mapped[date] = mapped_column(Date, nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class ShopItem(Base):
    __tablename__ = "shop_items"
    __table_args__ = (
        CheckConstraint("price > 0", name="ck_shop_item_positive_price"),
        CheckConstraint("stock IS NULL OR stock >= 0", name="ck_shop_item_nonnegative_stock"),
        Index("ix_shop_items_guild_active", "guild_id", "is_active"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    name: Mapped[str] = mapped_column(String(80), nullable=False)
    emoji: Mapped[str] = mapped_column(String(60), nullable=False)
    description: Mapped[str] = mapped_column(String(500), nullable=False, default="", server_default="")
    price: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    stock: Mapped[Optional[int]] = mapped_column(Integer, nullable=True)
    discord_role_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    image_data: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    image_content_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    updated_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class ShopInventoryItem(Base):
    __tablename__ = "shop_inventory_items"
    __table_args__ = (
        CheckConstraint("price_paid > 0", name="ck_shop_inventory_positive_price"),
        CheckConstraint(
            "role_fulfillment_status IN ('not_required', 'pending', 'applied', 'failed')",
            name="ck_shop_inventory_role_fulfillment_status",
        ),
        CheckConstraint(
            "role_revocation_status IN ('not_required', 'pending', 'revoked', 'not_present', 'failed')",
            name="ck_shop_inventory_role_revocation_status",
        ),
        Index("ix_shop_inventory_guild_owner_created", "guild_id", "owner_discord_id", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    owner_discord_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    shop_item_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("shop_items.id", ondelete="RESTRICT"),
        nullable=False,
    )
    item_name: Mapped[str] = mapped_column(String(80), nullable=False)
    item_emoji: Mapped[str] = mapped_column(String(60), nullable=False)
    price_paid: Mapped[Decimal] = mapped_column(Numeric(20, 2), nullable=False)
    discord_role_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    role_fulfillment_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="not_required",
        server_default="not_required",
    )
    role_revocation_status: Mapped[str] = mapped_column(
        String(20),
        nullable=False,
        default="not_required",
        server_default="not_required",
    )
    is_removed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    removed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    removed_by: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    removal_refunded: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    removal_reason: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AdminUserGrant(Base):
    """Explicit management access granted to a Discord User ID."""
    __tablename__ = "admin_user_grants"
    __table_args__ = (UniqueConstraint("guild_id", "discord_user_id", name="uq_admin_user_grant"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    discord_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    granted_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class AdminRoleGrant(Base):
    """Explicit management access granted to members with a Discord Role ID."""
    __tablename__ = "admin_role_grants"
    __table_args__ = (UniqueConstraint("guild_id", "discord_role_id", name="uq_admin_role_grant"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    discord_role_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    granted_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class BalanceCommandRoleGrant(Base):
    """Roles explicitly allowed to run administrative balance commands."""
    __tablename__ = "balance_command_role_grants"
    __table_args__ = (
        UniqueConstraint("guild_id", "discord_role_id", name="uq_balance_command_role_grant"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    discord_role_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    granted_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class EconomyTestAccessSettings(Base):
    """Guild-wide beta access switch for member economy commands."""
    __tablename__ = "economy_test_access_settings"
    guild_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    updated_by: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class EconomyTestRoleGrant(Base):
    """Roles allowed to use member economy commands while beta access is enabled."""
    __tablename__ = "economy_test_role_grants"
    __table_args__ = (
        UniqueConstraint("guild_id", "discord_role_id", name="uq_economy_test_role_grant"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    discord_role_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    granted_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)


class BlockedUser(Base):
    """Economy-level block; this is not a Discord server ban."""
    __tablename__ = "blocked_users"
    __table_args__ = (
        UniqueConstraint("guild_id", "discord_user_id", name="uq_blocked_user_guild_user"),
        Index("ix_blocked_users_active", "guild_id", "is_active"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    discord_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    reason: Mapped[str] = mapped_column(String(500), nullable=False)
    blocked_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    blocked_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    unblocked_by: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    unblocked_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class AdminAuditLog(Base):
    """Application audit event for sensitive administrative actions."""
    __tablename__ = "admin_audit_logs"
    __table_args__ = (
        Index("ix_admin_audit_guild_created", "guild_id", "created_at"),
        Index("ix_admin_audit_actor_created", "actor_discord_id", "created_at"),
        Index("ix_admin_audit_action_created", "action", "created_at"),
        Index("ix_admin_audit_guild_log_pending", "guild_id", "logged_at", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    actor_discord_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    action: Mapped[str] = mapped_column(String(80), nullable=False)
    target_type: Mapped[Optional[str]] = mapped_column(String(40), nullable=True)
    target_id: Mapped[Optional[str]] = mapped_column(String(100), nullable=True)
    details: Mapped[Optional[dict]] = mapped_column(JSON, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    logged_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)


class DashboardSession(Base):
    __tablename__ = "dashboard_sessions"
    __table_args__ = (
        Index("ix_dashboard_sessions_user_expires", "discord_user_id", "expires_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    discord_user_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class GuildSettings(Base):
    """Per-guild operational settings, including maintenance mode."""
    __tablename__ = "guild_settings"
    guild_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    maintenance_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default="false")
    maintenance_message: Mapped[str] = mapped_column(
        String(500), nullable=False,
        default="Fihcoin is temporarily under maintenance. Please try again later.",
        server_default="Fihcoin is temporarily under maintenance. Please try again later.",
    )
    updated_by: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class LogChannelConfig(Base):
    """Maps an event category to a configured Discord text channel."""
    __tablename__ = "log_channel_configs"
    __table_args__ = (
        UniqueConstraint("guild_id", "event_type", name="uq_log_channel_guild_event"),
        CheckConstraint(
            "delivery_method IN ('bot', 'webhook')",
            name="ck_log_channel_delivery_method",
        ),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    event_type: Mapped[str] = mapped_column(String(48), nullable=False)
    channel_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True, server_default="true")
    delivery_method: Mapped[str] = mapped_column(
        String(16),
        nullable=False,
        default="bot",
        server_default="bot",
    )
    webhook_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    updated_by: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), onupdate=func.now(), nullable=False)


class ChallengeChannelConfig(Base):
    __tablename__ = "challenge_channel_configs"
    guild_id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    channel_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    updated_by: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        onupdate=func.now(),
        nullable=False,
    )


class Challenge(Base):
    __tablename__ = "challenges"
    __table_args__ = (
        Index("ix_challenges_guild_created", "guild_id", "created_at"),
        Index("ix_challenges_pending_publish", "guild_id", "published_at", "created_at"),
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    guild_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    created_by: Mapped[int] = mapped_column(BigInteger, nullable=False)
    title: Mapped[str] = mapped_column(String(100), nullable=False)
    location: Mapped[str] = mapped_column(String(150), nullable=False)
    description: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    banner_data: Mapped[Optional[bytes]] = mapped_column(LargeBinary, nullable=True)
    banner_content_type: Mapped[Optional[str]] = mapped_column(String(32), nullable=True)
    discord_channel_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    discord_message_id: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    published_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
    last_publish_error: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False,
    )


class BackupRecord(Base):
    """Metadata for backups stored outside the live PostgreSQL database."""
    __tablename__ = "backup_records"
    __table_args__ = (Index("ix_backup_records_created", "created_at"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    storage_provider: Mapped[str] = mapped_column(String(40), nullable=False)
    object_key: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    size_bytes: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    checksum: Mapped[Optional[str]] = mapped_column(String(128), nullable=True)
    created_by: Mapped[Optional[int]] = mapped_column(BigInteger, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), nullable=False)
    completed_at: Mapped[Optional[datetime]] = mapped_column(DateTime(timezone=True), nullable=True)
