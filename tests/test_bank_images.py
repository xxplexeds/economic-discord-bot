from io import BytesIO
import asyncio
import os
import unittest
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4
from unittest.mock import AsyncMock, patch

import discord
from PIL import Image, ImageSequence

from banks import BankDetails, BankLeaderboardEntry, BankMemberLeaderboardEntry
from bot import (
    BankLeaderboardView,
    BankDirectoryView,
    BankMembersLeaderboardButton,
    BankMembersLeaderboardView,
    _bank_profile_image_url,
    bank_details_view,
    bank_leaderboard,
    bot,
    bank_group,
    view_all_banks,
)
from bank_images import center_crop_bank_banner
from models import Bank


class BankLeaderboardTests(unittest.TestCase):
    def setUp(self):
        self.bank = Bank(
            id=uuid4(),
            guild_id=1,
            name="Golden Fish",
            normalized_name="golden fish",
            owner_discord_id=100,
            balance=Decimal("1250.50"),
            upgrade_level=1,
        )

    def test_bank_view_includes_members_leaderboard_button(self):
        view = bank_details_view(
            SimpleNamespace(name="Test Server"),
            BankDetails(self.bank, [100, 200], 2),
            requester_id=123,
            owner_badge_suffix=" <:administrator:123>",
            member_badge_suffixes={100: " <:administrator:123>", 200: " <:verified:456>"},
        )
        rendered = "\n".join(
            child.content
            for child in view.children[0].children
            if hasattr(child, "content")
        )
        self.assertIn("<@100> <:administrator:123>", rendered)
        self.assertIn("<@200> <:verified:456>", rendered)
        action_row = next(
            child for child in view.children if isinstance(child, discord.ui.ActionRow)
        )
        self.assertEqual(action_row.children[0].label, "Members leaderboard")
        self.assertIsInstance(view, discord.ui.LayoutView)

    def test_bank_view_button_is_only_usable_by_the_command_invoker(self):
        interaction = SimpleNamespace(
            user=SimpleNamespace(id=456),
            response=SimpleNamespace(send_message=AsyncMock()),
        )
        button = BankMembersLeaderboardButton(
            requester_id=123,
            guild_id=1,
            bank_id=self.bank.id,
            bank_name=self.bank.name,
        )

        asyncio.run(button.callback(interaction))

        interaction.response.send_message.assert_awaited_once()
        self.assertIn("Use `/bank view` yourself", interaction.response.send_message.await_args.args[0])
        self.assertTrue(interaction.response.send_message.await_args.kwargs["ephemeral"])

    def test_all_banks_navigation_is_only_usable_by_the_command_invoker(self):
        directory = BankDirectoryView(
            guild_id=1,
            guild_name="Test Server",
            requester_id=123,
            entries=[],
            total_count=0,
        )
        interaction = SimpleNamespace(
            user=SimpleNamespace(id=456),
            response=SimpleNamespace(send_message=AsyncMock()),
        )

        asyncio.run(directory.navigate(interaction, 2))

        interaction.response.send_message.assert_awaited_once()
        self.assertIn("Use `/view-allbank` yourself", interaction.response.send_message.await_args.args[0])
        self.assertTrue(interaction.response.send_message.await_args.kwargs["ephemeral"])

    def test_members_leaderboard_mentions_ranked_members_and_balances(self):
        view = BankMembersLeaderboardView(
            bank_name="Golden Fish",
            entries=[
                BankMemberLeaderboardEntry(100, Decimal("2000.00")),
                BankMemberLeaderboardEntry(200, Decimal("125.50")),
            ],
            total_count=2,
            badge_suffixes={100: " <:administrator:123>", 200: " <:verified:456>"},
        )
        text = "\n".join(
            child.content
            for child in view.children[0].children
            if hasattr(child, "content")
        )
        self.assertIn("<@100>", text)
        self.assertIn("2,000.00", text)
        self.assertIn("<@200> <:verified:456>", text)
        self.assertIn("<@100> <:administrator:123>", text)
        self.assertIn("125.50", text)
        self.assertIn("wallet balance", text)

    def test_bank_leaderboard_shows_shared_vault_balances_and_owners(self):
        view = BankLeaderboardView(
            [BankLeaderboardEntry(self.bank, 4)]
        )
        text = "\n".join(
            child.content
            for child in view.children[0].children
            if hasattr(child, "content")
        )
        self.assertIn("Golden Fish", text)
        self.assertIn("1,250.50", text)
        self.assertIn("<@100>", text)
        self.assertIn("4 members", text)
        self.assertIn("shared vault balance", text)

    def test_bank_leaderboard_command_is_registered(self):
        self.assertEqual(bank_leaderboard.name, "bank-leaderboard")
        self.assertIn(
            "bank-leaderboard",
            {command.name for command in bot.tree.get_commands()},
        )

    def test_bank_directory_and_partial_bank_autocomplete_are_registered(self):
        self.assertEqual(view_all_banks.name, "view-allbank")
        self.assertIn("view-allbank", {command.name for command in bot.tree.get_commands()})
        bank_view_command = bank_group.get_command("view")
        options = bank_view_command.to_dict(bot.tree)["options"]
        self.assertTrue(options[0]["autocomplete"])


class BankBannerCropTests(unittest.TestCase):
    def _image_bytes(self, image_format, size, *, frames=None):
        output = BytesIO()
        if frames:
            frames[0].save(
                output,
                format=image_format,
                save_all=True,
                append_images=frames[1:],
                duration=100,
                loop=0,
            )
        else:
            Image.new("RGB", size, "red").save(output, format=image_format)
        return output.getvalue()

    def test_banner_is_center_cropped_to_exact_21_by_9_dimensions(self):
        original = self._image_bytes("PNG", (1000, 1000))

        cropped = center_crop_bank_banner(original, "image/png")
        with Image.open(BytesIO(cropped)) as image:
            self.assertEqual(image.width * 3, image.height * 7)
            self.assertLess(image.height, 1000)

    def test_animated_banner_keeps_all_frames(self):
        frames = [
            Image.new("RGB", (700, 400), "red"),
            Image.new("RGB", (700, 400), "blue"),
        ]
        original = self._image_bytes("GIF", (700, 400), frames=frames)

        cropped = center_crop_bank_banner(original, "image/gif")
        with Image.open(BytesIO(cropped)) as image:
            self.assertEqual(image.n_frames, 2)
            self.assertEqual(image.width * 3, image.height * 7)
            self.assertEqual(len(list(ImageSequence.Iterator(image))), 2)

    def test_banner_content_type_must_match_image_format(self):
        original = self._image_bytes("PNG", (700, 300))
        with self.assertRaises(ValueError):
            center_crop_bank_banner(original, "image/jpeg")


class BankProfileImageUrlTests(unittest.TestCase):
    def setUp(self):
        self.bank = Bank(
            id=uuid4(),
            guild_id=1,
            name="Test Bank",
            normalized_name="test bank",
            owner_discord_id=2,
        )

    def test_dashboard_stored_image_uses_public_api_url(self):
        self.bank.logo_data = b"image"
        with patch.dict(os.environ, {"DASHBOARD_API_URL": "https://api.example.com/"}):
            self.assertEqual(
                _bank_profile_image_url(self.bank, "logo"),
                f"https://api.example.com/api/banks/{self.bank.id}/images/logo",
            )

    def test_existing_discord_image_url_remains_supported(self):
        self.bank.banner_url = "https://cdn.example.com/banner.png"
        self.assertEqual(
            _bank_profile_image_url(self.bank, "banner"),
            "https://cdn.example.com/banner.png",
        )

    def test_dashboard_image_is_omitted_when_api_url_is_unconfigured(self):
        self.bank.banner_data = b"image"
        with patch.dict(os.environ, {"DASHBOARD_API_URL": ""}):
            self.assertIsNone(_bank_profile_image_url(self.bank, "banner"))


if __name__ == "__main__":
    unittest.main()
