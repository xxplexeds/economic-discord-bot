import asyncio
import unittest
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4

import discord
from fastapi import HTTPException
from pydantic import ValidationError

from api import app
from bot import (
    ChallengeCardView,
    ChallengeRewardView,
    ShopItemDetailsView,
    ShopView,
    _economy_log_content,
    _economy_log_view,
    _send_economy_log,
    _shop_item_image_url,
    bot,
    edit_challenge_command,
    inventory,
    shop,
)
from challenges import (
    _validate_challenge_reward_amount,
    award_challenge_rewards,
)
from dashboard import (
    ChallengeChannelRequest,
    EconomyLoggingRequest,
    ShopInventoryRemovalRequest,
    ShopItemRequest,
    ShopItemStatusRequest,
    _economy_log_channel_options,
    _shop_item_payload,
    _validate_shop_role,
)
from models import (
    AdminAuditLog,
    Challenge,
    ChallengeChannelConfig,
    EconomyTransaction,
    LogChannelConfig,
    ShopInventoryItem,
    ShopItem,
)


class ShopFeatureTests(unittest.TestCase):
    def test_shop_item_request_accepts_unlimited_stock_and_no_role(self):
        item = ShopItemRequest(
            name="Golden Fish",
            emoji="🐟",
            description="A shiny fish.",
            price="125.50",
            stock=None,
        )
        self.assertEqual(item.price, Decimal("125.50"))
        self.assertIsNone(item.stock)
        self.assertIsNone(item.role_id)

    def test_shop_item_request_rejects_invalid_price_stock_and_empty_name(self):
        base = {
            "name": "Item",
            "emoji": "🎁",
            "description": "",
            "price": "1.00",
            "stock": 1,
        }
        for updates in (
            {"price": "0"},
            {"price": "1.001"},
            {"stock": -1},
            {"name": "   "},
            {"emoji": "  "},
        ):
            with self.subTest(updates=updates), self.assertRaises(ValidationError):
                ShopItemRequest(**(base | updates))

    def test_shop_status_requires_boolean(self):
        self.assertFalse(ShopItemStatusRequest(is_active=False).is_active)
        with self.assertRaises(ValidationError):
            ShopItemStatusRequest(is_active="active")

    def test_economy_logging_settings_validate_delivery_and_text_channels(self):
        settings = EconomyLoggingRequest(channel_id=123, delivery_method="webhook")
        self.assertEqual(settings.delivery_method, "webhook")
        self.assertEqual(
            _economy_log_channel_options(
                [
                    {"id": "123", "name": "economy", "type": 0},
                    {"id": "456", "name": "announcements", "type": 5},
                    {"id": "789", "name": "voice", "type": 2},
                ]
            ),
            [
                {"id": "123", "name": "economy"},
                {"id": "456", "name": "announcements"},
            ],
        )
        with self.assertRaises(ValidationError):
            EconomyLoggingRequest(channel_id=123, delivery_method="invalid")

    def test_challenge_channel_settings_allow_disabling(self):
        self.assertIsNone(ChallengeChannelRequest().channel_id)
        self.assertEqual(ChallengeChannelRequest(channel_id=123).channel_id, 123)

    def test_challenge_card_uses_components_v2_and_in_game_location(self):
        challenge = Challenge(
            id=uuid4(),
            guild_id=1,
            created_by=2,
            title="Hidden Cache",
            location="Old Lighthouse",
            description="Find the hidden cache.",
        )
        view = ChallengeCardView(challenge)
        text = "\n".join(
            child.content
            for child in view.children[0].children
            if hasattr(child, "content")
        )
        self.assertIn("Hidden Cache", text)
        self.assertIn("In-game location:", text)
        self.assertIn("Old Lighthouse", text)
        self.assertIsInstance(view, discord.ui.LayoutView)

    def test_challenge_card_includes_stored_banner(self):
        challenge = Challenge(
            id=uuid4(),
            guild_id=1,
            created_by=2,
            title="Hidden Cache",
            location="Old Lighthouse",
            description=None,
            banner_content_type="image/png",
        )
        with patch.dict("os.environ", {"DASHBOARD_API_URL": "https://api.example.com"}):
            view = ChallengeCardView(challenge)
        gallery = next(
            child
            for child in view.children[0].children
            if isinstance(child, discord.ui.MediaGallery)
        )
        self.assertEqual(
            gallery.items[0].media.url,
            f"https://api.example.com/api/challenges/{challenge.id}/banner",
        )

    def test_challenge_rewards_use_multi_selectors_and_optional_prices(self):
        view = ChallengeRewardView(
            owner_id=777341204047331348,
            guild_id=1,
            challenge_id=uuid4(),
            winner_price=Decimal("125.50"),
            participants_price=None,
        )
        self.assertEqual(len([item for item in view.children if isinstance(item, discord.ui.UserSelect)]), 2)
        self.assertFalse(view.winner_select.disabled)
        self.assertTrue(view.participant_select.disabled)
        self.assertEqual(view.winner_select.max_values, 25)
        self.assertEqual(edit_challenge_command.name, "edit-challenge")
        options = {
            option["name"]: option["required"]
            for option in edit_challenge_command.to_dict(bot.tree)["options"]
        }
        self.assertEqual(
            options,
            {
                "challenge": True,
                "winner-price": False,
                "participants-price": False,
            },
        )

    def test_challenge_reward_amount_requires_positive_cent_precision(self):
        self.assertEqual(
            _validate_challenge_reward_amount(Decimal("25.50")),
            Decimal("25.50"),
        )
        for amount in (Decimal("0"), Decimal("-1"), Decimal("1.001"), Decimal("NaN")):
            with self.subTest(amount=amount), self.assertRaises(ValueError):
                _validate_challenge_reward_amount(amount)

    def test_challenge_rewards_credit_wallets_and_complete_once(self):
        challenge = SimpleNamespace(
            id=uuid4(),
            guild_id=1,
            title="Hidden Cache",
            published_at=datetime.now(timezone.utc),
            completed_at=None,
        )
        player = SimpleNamespace(id=uuid4())
        account = SimpleNamespace(balance=Decimal("10.00"))

        @asynccontextmanager
        async def fake_transaction():
            yield

        session = SimpleNamespace(
            begin=Mock(side_effect=fake_transaction),
            scalar=AsyncMock(side_effect=[challenge, player, account, player, account]),
            execute=AsyncMock(),
            add=Mock(),
        )

        @asynccontextmanager
        async def fake_session_scope():
            yield session

        with patch("challenges.session_scope", fake_session_scope):
            result = asyncio.run(
                award_challenge_rewards(
                    guild_id=1,
                    challenge_id=challenge.id,
                    actor_discord_id=777341204047331348,
                    winners=[123],
                    participants=[123],
                    winner_price=Decimal("5.00"),
                    participants_price=Decimal("2.50"),
                )
            )

        self.assertEqual(result, ("Hidden Cache", 1, 1))
        self.assertEqual(account.balance, Decimal("17.50"))
        self.assertIsNotNone(challenge.completed_at)
        added = [call.args[0] for call in session.add.call_args_list]
        self.assertEqual(
            sum(isinstance(entry, EconomyTransaction) for entry in added),
            2,
        )
        self.assertTrue(any(isinstance(entry, AdminAuditLog) for entry in added))

    def test_challenge_rewards_reject_completed_challenges(self):
        challenge = SimpleNamespace(
            id=uuid4(),
            guild_id=1,
            title="Hidden Cache",
            published_at=datetime.now(timezone.utc),
            completed_at=datetime.now(timezone.utc),
        )

        @asynccontextmanager
        async def fake_transaction():
            yield

        session = SimpleNamespace(
            begin=Mock(side_effect=fake_transaction),
            scalar=AsyncMock(return_value=challenge),
            execute=AsyncMock(),
            add=Mock(),
        )

        @asynccontextmanager
        async def fake_session_scope():
            yield session

        with patch("challenges.session_scope", fake_session_scope):
            with self.assertRaisesRegex(ValueError, "already been completed"):
                asyncio.run(
                    award_challenge_rewards(
                        guild_id=1,
                        challenge_id=challenge.id,
                        actor_discord_id=777341204047331348,
                        winners=[123],
                        participants=[],
                        winner_price=Decimal("5.00"),
                        participants_price=None,
                    )
                )

        session.execute.assert_not_awaited()

    def test_economy_log_message_contains_transaction_details(self):
        record = EconomyTransaction(
            id=uuid4(),
            guild_id=1,
            transaction_type="daily_reward",
            actor_discord_id=123,
            amount=Decimal("25.00"),
            sender_discord_id=None,
            recipient_discord_id=None,
            fee=Decimal("0.00"),
            note="daily claim",
        )
        content = _economy_log_content(record)
        self.assertIn("daily_reward", content)
        self.assertIn("<@123>", content)
        self.assertIn("25.00", content)
        self.assertIn("daily claim", content)
        view = _economy_log_view(record)
        self.assertIsInstance(view, discord.ui.LayoutView)
        self.assertIn(
            "Economy transaction",
            view.children[0].children[0].content,
        )

    def test_economy_logs_send_components_v2_for_bot_and_webhook(self):
        record = EconomyTransaction(
            id=uuid4(),
            guild_id=1,
            transaction_type="daily_reward",
            actor_discord_id=123,
            amount=Decimal("25.00"),
            sender_discord_id=None,
            recipient_discord_id=None,
            fee=Decimal("0.00"),
            note=None,
        )
        channel = SimpleNamespace(send=AsyncMock())
        webhook = SimpleNamespace(send=AsyncMock())

        asyncio.run(_send_economy_log(channel, _economy_log_view(record), "bot", None))
        asyncio.run(_send_economy_log(channel, _economy_log_view(record), "webhook", webhook))

        bot_view = channel.send.await_args.kwargs["view"]
        webhook_view = webhook.send.await_args.kwargs["view"]
        self.assertIsInstance(bot_view, discord.ui.LayoutView)
        self.assertIsInstance(webhook_view, discord.ui.LayoutView)

    def test_inventory_removal_requires_a_reason_and_tracks_refund_choice(self):
        removal = ShopInventoryRemovalRequest(refund=True, reason="  policy violation  ")
        self.assertTrue(removal.refund)
        self.assertEqual(removal.reason, "policy violation")
        with self.assertRaises(ValidationError):
            ShopInventoryRemovalRequest(refund=False, reason="   ")

    def test_shop_item_payload_exposes_optional_image_route(self):
        item = SimpleNamespace(
            id=uuid4(),
            name="Golden Fish",
            emoji="🐟",
            description="A shiny fish.",
            price=Decimal("125.50"),
            stock=3,
            discord_role_id=None,
            image_content_type="image/png",
            is_active=True,
        )
        self.assertEqual(
            _shop_item_payload(item, {})["image_url"],
            f"/api/shop/items/{item.id}/image",
        )
        item.image_content_type = None
        self.assertIsNone(_shop_item_payload(item, {})["image_url"])

    def test_shop_role_reward_is_optional_and_must_be_assignable(self):
        self.assertIsNone(
            ShopItemRequest(
                name="Item",
                emoji="🎁",
                price="1.00",
            ).role_id
        )
        roles = [{"id": "123", "name": "Reward"}]
        _validate_shop_role(123, roles)
        _validate_shop_role(None, roles)
        with self.assertRaises(HTTPException):
            _validate_shop_role(456, roles)

    def test_shop_view_paginates_catalog_and_limits_select_options(self):
        items = [
            SimpleNamespace(
                id=uuid4(),
                name=f"Item {index}",
                emoji="🎁",
                description="A shop item.",
                price=Decimal("10.00"),
                stock=None,
                discord_role_id=None,
            )
            for index in range(26)
        ]
        view = ShopView(guild_id=1, requester_id=2, items=items)
        self.assertEqual(view.total_pages, 6)
        self.assertEqual(len(view.children[2].children[0].options), 5)
        self.assertIn("Item 0", view.children[0].children[4].content)
        self.assertIn("Page 1 of 6", view.children[0].children[3].content)
        self.assertNotIn("Item 5", view.children[0].children[4].content)

    def test_shop_item_details_are_private_components_v2_with_stock_and_role_reward(self):
        item = SimpleNamespace(
            id=uuid4(),
            name="Golden Fish",
            emoji="🐟",
            description="A shiny fish.",
            price=Decimal("125.50"),
            stock=3,
            discord_role_id=456,
        )
        shop_view = ShopView(guild_id=1, requester_id=2, items=[item])
        details = ShopItemDetailsView(shop_view=shop_view, item=item)
        text = "\n".join(
            child.content
            for child in details.children[0].children
            if hasattr(child, "content")
        )

        self.assertIn("Only you can see this", text)
        self.assertIn("3 available", text)
        self.assertIn("<@&456>", text)
        self.assertIn("granted after purchase", text)
        self.assertEqual(details.children[1].children[0].label, "Purchase item")

    def test_shop_image_urls_require_stored_images_and_public_api_url(self):
        item = SimpleNamespace(
            id=uuid4(),
            image_content_type="image/png",
        )
        with patch.dict("os.environ", {"DASHBOARD_API_URL": "https://api.example.com/"}):
            self.assertEqual(
                _shop_item_image_url(item),
                f"https://api.example.com/api/shop/items/{item.id}/image",
            )
        item.image_content_type = None
        self.assertIsNone(_shop_item_image_url(item))

    def test_shop_item_details_include_configured_image_without_loading_image_data(self):
        item = SimpleNamespace(
            id=uuid4(),
            name="Golden Fish",
            emoji="🐟",
            description="A shiny fish.",
            price=Decimal("125.50"),
            stock=3,
            discord_role_id=None,
            image_content_type="image/png",
        )
        shop_view = ShopView(guild_id=1, requester_id=2, items=[item])
        with patch.dict("os.environ", {"DASHBOARD_API_URL": "https://api.example.com/"}):
            details = ShopItemDetailsView(shop_view=shop_view, item=item)
        gallery = next(
            child
            for child in details.children[0].children
            if hasattr(child, "items")
        )
        self.assertEqual(
            gallery.items[0].media.url,
            f"https://api.example.com/api/shop/items/{item.id}/image",
        )

    def test_shop_models_enforce_price_stock_and_purchase_removal_status(self):
        item_constraints = {constraint.name for constraint in ShopItem.__table__.constraints}
        inventory_constraints = {
            constraint.name for constraint in ShopInventoryItem.__table__.constraints
        }
        self.assertIn("ck_shop_item_positive_price", item_constraints)
        self.assertIn("ck_shop_item_nonnegative_stock", item_constraints)
        self.assertIn("ck_shop_inventory_role_fulfillment_status", inventory_constraints)
        self.assertIn("ck_shop_inventory_role_revocation_status", inventory_constraints)
        self.assertIn("delivery_method", LogChannelConfig.__table__.c)
        self.assertIn("channel_id", ChallengeChannelConfig.__table__.c)
        self.assertIn("banner_data", Challenge.__table__.c)
        self.assertIn("completed_at", Challenge.__table__.c)
        self.assertIsNotNone(ShopItem.image_data)
        self.assertIsNotNone(ShopInventoryItem.removal_refunded)

    def test_shop_routes_and_commands_are_registered(self):
        paths = app.openapi()["paths"]
        self.assertIn("/api/admin/shop", paths)
        self.assertIn("/api/admin/shop/items", paths)
        self.assertIn("/api/admin/shop/items/{item_id}", paths)
        self.assertIn("/api/admin/shop/items/{item_id}/image", paths)
        self.assertIn("/api/shop/items/{item_id}/image", paths)
        self.assertIn("/api/admin/members/{discord_user_id}/shop-inventory", paths)
        self.assertIn("/api/admin/economy-logging", paths)
        self.assertIn("/api/admin/challenges/settings", paths)
        self.assertIn("/api/admin/challenges", paths)
        self.assertIn("/api/challenges/{challenge_id}/banner", paths)
        commands = {command.name for command in bot.tree.get_commands()}
        self.assertIn("shop", commands)
        self.assertIn("challenge", commands)
        self.assertIn("edit-challenge", commands)
        self.assertIn("inventory", commands)
        self.assertEqual(shop.name, "shop")
        self.assertEqual(inventory.name, "inventory")


if __name__ == "__main__":
    unittest.main()
