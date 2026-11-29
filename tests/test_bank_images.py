import os
import unittest
from uuid import uuid4
from unittest.mock import patch

from bot import _bank_profile_image_url
from models import Bank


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
