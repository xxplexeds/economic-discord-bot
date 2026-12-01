import unittest
from decimal import Decimal
from unittest.mock import patch

from balance_access import (
    BALANCE_COMMAND_MANAGER_DISCORD_ID,
    can_manage_balance_command_roles,
    can_run_balance_commands,
)
from bot import (
    _parse_admin_adjustment_amount,
    _parse_gift_amount,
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
from models import BalanceCommandRoleGrant, DailyRewardClaim


class BalanceCommandTests(unittest.TestCase):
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

    def test_adjustment_amount_requires_positive_cent_precision(self):
        self.assertEqual(_parse_admin_adjustment_amount("123.45"), Decimal("123.45"))
        for value in ("0", "-1", "1.001", "NaN", "1e100"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                _parse_admin_adjustment_amount(value)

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
