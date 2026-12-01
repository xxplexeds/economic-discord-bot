import unittest
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

from fastapi import HTTPException
from pydantic import ValidationError

from api import app
from bot import ShopView, bot, inventory, shop
from dashboard import ShopItemRequest, ShopItemStatusRequest, _validate_shop_role
from models import ShopInventoryItem, ShopItem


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
        self.assertEqual(view.total_pages, 3)
        self.assertEqual(len(view.children[0].options), 12)
        self.assertIn("Item 0", view.embed().description)

    def test_shop_models_enforce_price_stock_and_role_fulfillment(self):
        item_constraints = {constraint.name for constraint in ShopItem.__table__.constraints}
        inventory_constraints = {
            constraint.name for constraint in ShopInventoryItem.__table__.constraints
        }
        self.assertIn("ck_shop_item_positive_price", item_constraints)
        self.assertIn("ck_shop_item_nonnegative_stock", item_constraints)
        self.assertIn("ck_shop_inventory_role_fulfillment_status", inventory_constraints)

    def test_shop_routes_and_commands_are_registered(self):
        paths = app.openapi()["paths"]
        self.assertIn("/api/admin/shop", paths)
        self.assertIn("/api/admin/shop/items", paths)
        self.assertIn("/api/admin/shop/items/{item_id}", paths)
        commands = {command.name for command in bot.tree.get_commands()}
        self.assertIn("shop", commands)
        self.assertIn("inventory", commands)
        self.assertEqual(shop.name, "shop")
        self.assertEqual(inventory.name, "inventory")


if __name__ == "__main__":
    unittest.main()
