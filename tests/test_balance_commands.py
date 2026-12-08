import asyncio
import unittest
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import discord
from balance_access import (
    BALANCE_COMMAND_MANAGER_DISCORD_ID,
    can_manage_balance_command_roles,
    can_run_balance_commands,
    can_run_economy_test_commands,
)
from bot import (
    AdminBalanceAdjustmentView,
    EconomyProfileView,
    _ensure_economy_command_access,
    _parse_admin_adjustment_amount,
    _parse_gift_amount,
    _run_admin_balance_command,
    add_balance,
    bot,
    daily_reward_command,
    give,
    subtract_balance,
)
from economy import (
    DAILY_REWARD_MAX,
    DAILY_REWARD_MIN,
    gift_limit_remaining,
    random_daily_reward_amount,
)
from models import (
    BalanceCommandRoleGrant,
    DailyRewardClaim,
    EconomyTestAccessSettings,
    EconomyTestRoleGrant,
)


class BalanceCommandTests(unittest.TestCase):
    def test_balance_view_shows_wallet_once_without_redundant_total(self):
        view = EconomyProfileView(
            heading="Member's Fihcoin Balance",
            description="",
            avatar_url="https://example.com/avatar.png",
            balance_section="**Wallet:** **15.00 Fihcoins**",
        )
        text_parts = []

        def collect(item):
            if hasattr(item, "content"):
                text_parts.append(item.content)
            for nested in getattr(item, "children", []):
                collect(nested)

        collect(view)
        content = "\n".join(text_parts)
        self.assertEqual(content.count("15.00"), 1)
        self.assertNotIn("Total", content)

    def test_profile_heading_uses_mention_instead_of_display_name_labels(self):
        view = EconomyProfileView(
            heading="<@456>'s Fihcoin Profile",
            description="",
            avatar_url="https://example.com/avatar.png",
            description_sections=(
                "**Member:** <@456>",
                "**Wallet:** **15.00 Fihcoins**",
            ),
        )
        text_parts = []

        def collect(item):
            if hasattr(item, "content"):
                text_parts.append(item.content)
            for nested in getattr(item, "children", []):
                collect(nested)

        collect(view)
        text = "\n".join(text_parts)
        self.assertIn("<@456>'s Fihcoin Profile", text)
        self.assertNotIn("Administrator", text)
        self.assertNotIn("Verified", text)

    def test_only_designated_user_can_manage_role_assignments(self):
        self.assertTrue(can_manage_balance_command_roles(BALANCE_COMMAND_MANAGER_DISCORD_ID))
        self.assertFalse(can_manage_balance_command_roles(BALANCE_COMMAND_MANAGER_DISCORD_ID + 1))

    def test_only_designated_user_or_members_with_assigned_roles_can_adjust_balances(self):
        self.assertTrue(
            can_run_balance_commands(
                BALANCE_COMMAND_MANAGER_DISCORD_ID,
                [],
                set(),
            )
        )
        self.assertTrue(can_run_balance_commands(123, [10, 20], {20}))
        self.assertFalse(can_run_balance_commands(123, [10], {20}))

    def test_economy_commands_are_public_until_beta_access_is_enabled(self):
        self.assertTrue(
            can_run_economy_test_commands(
                123,
                [],
                enabled=False,
                assigned_role_ids=set(),
            )
        )

    def test_enabled_economy_beta_access_requires_a_tester_role_or_manager(self):
        self.assertTrue(
            can_run_economy_test_commands(
                123,
                [10, 20],
                enabled=True,
                assigned_role_ids={20},
            )
        )
        self.assertFalse(
            can_run_economy_test_commands(
                123,
                [10],
                enabled=True,
                assigned_role_ids={20},
            )
        )
        self.assertTrue(
            can_run_economy_test_commands(
                BALANCE_COMMAND_MANAGER_DISCORD_ID,
                [],
                enabled=True,
                assigned_role_ids=set(),
            )
        )

    def test_economy_command_denial_is_private(self):
        response = SimpleNamespace(send_message=AsyncMock())
        interaction = SimpleNamespace(
            guild=SimpleNamespace(id=1),
            user=SimpleNamespace(id=123, roles=[SimpleNamespace(id=10)]),
            response=response,
        )
        with patch(
            "bot.has_economy_test_command_access",
            new=AsyncMock(return_value=False),
        ):
            allowed = asyncio.run(_ensure_economy_command_access(interaction))

        self.assertFalse(allowed)
        self.assertTrue(response.send_message.await_args.kwargs["ephemeral"])

    def test_adjustment_amount_requires_positive_cent_precision(self):
        self.assertEqual(_parse_admin_adjustment_amount("123.45"), Decimal("123.45"))
        for value in ("0", "-1", "1.001", "NaN", "1e100"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                _parse_admin_adjustment_amount(value)

    def test_successful_admin_adjustment_is_public_components_v2(self):
        response = SimpleNamespace(
            send_message=AsyncMock(),
            defer=AsyncMock(),
        )
        followup = SimpleNamespace(send=AsyncMock())
        interaction = SimpleNamespace(
            guild=SimpleNamespace(id=1),
            user=SimpleNamespace(id=123, roles=[]),
            response=response,
            followup=followup,
        )
        member = SimpleNamespace(id=456, mention="<@456>")
        with (
            patch("bot.has_balance_command_access", new=AsyncMock(return_value=True)),
            patch(
                "bot.apply_admin_balance_adjustment",
                new=AsyncMock(return_value=(Decimal("10.00"), Decimal("35.50"))),
            ),
        ):
            asyncio.run(
                _run_admin_balance_command(
                    interaction,
                    member,
                    "25.50",
                    "testing adjustment",
                    "add",
                )
            )

        self.assertEqual(response.defer.await_args.kwargs, {"thinking": True})
        view = followup.send.await_args.kwargs["view"]
        self.assertIsInstance(view, AdminBalanceAdjustmentView)
        self.assertIsInstance(view, discord.ui.LayoutView)
        text = "\n".join(
            child.content
            for child in view.children[0].children
            if hasattr(child, "content")
        )
        self.assertIn("<@456>", text)
        self.assertIn("25.50", text)
        self.assertIn("35.50", text)
        self.assertIn("testing adjustment", text)

    def test_admin_adjustment_access_denial_stays_private(self):
        response = SimpleNamespace(
            send_message=AsyncMock(),
            defer=AsyncMock(),
        )
        interaction = SimpleNamespace(
            guild=SimpleNamespace(id=1),
            user=SimpleNamespace(id=123, roles=[]),
            response=response,
            followup=SimpleNamespace(send=AsyncMock()),
        )
        with patch(
            "bot.has_balance_command_access",
            new=AsyncMock(return_value=False),
        ):
            asyncio.run(
                _run_admin_balance_command(
                    interaction,
                    SimpleNamespace(id=456),
                    "25.50",
                    "testing adjustment",
                    "add",
                )
            )

        self.assertTrue(response.send_message.await_args.kwargs["ephemeral"])
        response.defer.assert_not_awaited()

    def test_add_and_subtract_commands_are_registered(self):
        commands = {command.name for command in bot.tree.get_commands()}
        self.assertIn("add", commands)
        self.assertIn("subtract", commands)
        self.assertEqual(add_balance.name, "add")
        self.assertEqual(subtract_balance.name, "subtract")

    def test_daily_reward_and_gift_commands_are_registered(self):
        commands = {command.name for command in bot.tree.get_commands()}
        self.assertIn("daily", commands)
        self.assertIn("give", commands)
        self.assertEqual(daily_reward_command.name, "daily")
        self.assertEqual(give.name, "give")

    def test_daily_reward_amount_includes_both_range_endpoints(self):
        with patch(
            "economy.secrets.randbelow",
            side_effect=[0, DAILY_REWARD_MAX - DAILY_REWARD_MIN],
        ):
            self.assertEqual(random_daily_reward_amount(), Decimal(DAILY_REWARD_MIN))
            self.assertEqual(random_daily_reward_amount(), Decimal(DAILY_REWARD_MAX))

    def test_gift_amount_and_rolling_allowance(self):
        self.assertEqual(_parse_gift_amount("125.50"), Decimal("125.50"))
        with self.assertRaises(ValueError):
            _parse_gift_amount("10000.01")
        self.assertEqual(gift_limit_remaining(Decimal("2500")), Decimal("7500"))
        self.assertEqual(gift_limit_remaining(Decimal("10000")), Decimal("0.00"))

    def test_balance_role_grants_are_guild_scoped_and_unique(self):
        unique_constraint = next(
            constraint
            for constraint in BalanceCommandRoleGrant.__table__.constraints
            if constraint.name == "uq_balance_command_role_grant"
        )
        self.assertEqual(
            {column.name for column in unique_constraint.columns},
            {"guild_id", "discord_role_id"},
        )

    def test_economy_test_role_grants_are_guild_scoped_and_unique(self):
        unique_constraint = next(
            constraint
            for constraint in EconomyTestRoleGrant.__table__.constraints
            if constraint.name == "uq_economy_test_role_grant"
        )
        self.assertEqual(
            {column.name for column in unique_constraint.columns},
            {"guild_id", "discord_role_id"},
        )
        self.assertTrue(EconomyTestAccessSettings.enabled.default.arg)

    def test_daily_claims_are_unique_per_member_and_utc_date(self):
        unique_constraint = next(
            constraint
            for constraint in DailyRewardClaim.__table__.constraints
            if constraint.name == "uq_daily_reward_guild_user_date"
        )
        self.assertEqual(
            {column.name for column in unique_constraint.columns},
            {"guild_id", "discord_user_id", "claimed_on_utc"},
        )


if __name__ == "__main__":
    unittest.main()
