import asyncio
import unittest
from types import SimpleNamespace

from banks import (
    DEFAULT_BANK_MAINTENANCE_MESSAGE,
    BankError,
    bank_action_disabled_reason,
    ensure_bank_action_enabled,
)


class FakeSession:
    def __init__(self, config):
        self.config = config

    async def get(self, model, guild_id):
        return self.config


def make_settings(**overrides):
    values = {
        "bank_enabled": True,
        "maintenance_enabled": False,
        "maintenance_message": DEFAULT_BANK_MAINTENANCE_MESSAGE,
        "allow_creation": True,
        "allow_transfers": True,
        "allow_invitations": True,
    }
    values.update(overrides)
    return SimpleNamespace(**values)


class BankActionGuardTests(unittest.TestCase):
    def test_missing_settings_keep_existing_bank_behavior(self):
        for action in ("management", "creation", "invitations", "transfers"):
            with self.subTest(action=action):
                self.assertIsNone(bank_action_disabled_reason(None, action))

    def test_global_shutdown_blocks_every_bank_action(self):
        config = make_settings(bank_enabled=False)
        for action in ("management", "creation", "invitations", "transfers"):
            with self.subTest(action=action):
                self.assertIn("shut down", bank_action_disabled_reason(config, action))

    def test_maintenance_mode_uses_configured_message(self):
        message = "Scheduled bank maintenance."
        reason = bank_action_disabled_reason(
            make_settings(maintenance_enabled=True, maintenance_message=message),
            "management",
        )
        self.assertEqual(reason, message)

    def test_feature_switches_only_block_their_related_actions(self):
        config = make_settings(
            allow_creation=False,
            allow_invitations=False,
            allow_transfers=False,
        )
        self.assertIsNotNone(bank_action_disabled_reason(config, "creation"))
        self.assertIsNotNone(bank_action_disabled_reason(config, "invitations"))
        self.assertIsNotNone(bank_action_disabled_reason(config, "transfers"))
        self.assertIsNone(bank_action_disabled_reason(config, "management"))

    def test_suspended_bank_rejects_actions_but_verified_banks_remain_active(self):
        from banks import ensure_bank_not_suspended

        ensure_bank_not_suspended(SimpleNamespace(admin_status="verified"))
        ensure_bank_not_suspended(SimpleNamespace(admin_status="verified_plus"))
        with self.assertRaisesRegex(BankError, "suspended"):
            ensure_bank_not_suspended(SimpleNamespace(admin_status="suspended"))

    def test_service_guard_rejects_a_disabled_action(self):
        with self.assertRaisesRegex(BankError, "shut down"):
            asyncio.run(
                ensure_bank_action_enabled(
                    FakeSession(make_settings(bank_enabled=False)),
                    123,
                    "transfers",
                )
            )


if __name__ == "__main__":
    unittest.main()
