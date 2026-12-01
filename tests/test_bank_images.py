from io import BytesIO
import os
import unittest
from uuid import uuid4
from unittest.mock import patch

from PIL import Image, ImageSequence

from bot import _bank_profile_image_url
from bank_images import center_crop_bank_banner
from models import Bank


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
