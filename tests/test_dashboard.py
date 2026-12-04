import asyncio
import unittest
from decimal import Decimal
from types import SimpleNamespace

from fastapi import HTTPException
from pydantic import ValidationError

from dashboard import (
    BalanceSetRequest,
    _command_access_role_options,
    _csrf_token,
    _find_command_access_role,
    _has_discord_administrator_permission,
    _require_balance_access_manager,
    _require_shop_access,
    _session_cookie_options,
    _signed_state,
    _validate_bank_image,
    _verify_state,
)


class DashboardSecurityTests(unittest.TestCase):
    def test_oauth_state_round_trip_and_rejects_mismatch(self):
        cookie = _signed_state("state-value", "pkce-verifier", "a" * 40)
        self.assertEqual(_verify_state(cookie, "state-value", "a" * 40), "pkce-verifier")
        with self.assertRaises(HTTPException):
            _verify_state(cookie, "different-state", "a" * 40)

    def test_oauth_state_rejects_tampering(self):
        cookie = _signed_state("state-value", "pkce-verifier", "a" * 40)
        tampered = cookie[:-1] + ("A" if cookie[-1] != "A" else "B")
        with self.assertRaises(HTTPException):
            _verify_state(tampered, "state-value", "a" * 40)

    def test_csrf_token_is_bound_to_session_token(self):
        self.assertNotEqual(_csrf_token("session-a"), _csrf_token("session-b"))
        self.assertEqual(len(_csrf_token("session-a")), 64)

    def test_admin_permission_comes_from_owner_or_assigned_admin_role(self):
        guild = {"owner_id": "100"}
        self.assertTrue(_has_discord_administrator_permission(100, guild, {"roles": []}, []))
        self.assertTrue(
            _has_discord_administrator_permission(
                200,
                guild,
                {"roles": ["10"]},
                [{"id": "10", "permissions": str(1 << 3)}],
            )
        )
        self.assertFalse(
            _has_discord_administrator_permission(
                200,
                guild,
                {"roles": ["10"]},
                [{"id": "10", "permissions": "0"}],
            )
        )

    def test_only_designated_user_can_manage_balance_command_roles(self):
        manager = SimpleNamespace(
            session=SimpleNamespace(discord_user_id=777341204047331348)
        )
        _require_balance_access_manager(manager)
        other_user = SimpleNamespace(session=SimpleNamespace(discord_user_id=123))
        with self.assertRaises(HTTPException) as error:
            _require_balance_access_manager(other_user)
        self.assertEqual(error.exception.status_code, 403)

    def test_command_access_lists_include_managed_roles_but_exclude_everyone(self):
        roles = [
            {"id": "1", "name": "@everyone", "managed": False},
            {"id": "2", "name": "Member", "managed": False, "position": 1},
            {"id": "3", "name": "Integration", "managed": True, "position": 2},
        ]

        options = _command_access_role_options(1, roles, {3})

        self.assertEqual([role["id"] for role in options], ["2", "3"])
        self.assertTrue(options[1]["assigned"])
        self.assertEqual(_find_command_access_role(roles, 1, 3), roles[2])
        self.assertIsNone(_find_command_access_role(roles, 1, 1))

    def test_shop_management_uses_balance_command_access(self):
        manager = SimpleNamespace(
            session=SimpleNamespace(guild_id=1, discord_user_id=777341204047331348),
            member={"roles": []},
        )
        asyncio.run(_require_shop_access(manager))

        unauthorized = SimpleNamespace(
            session=SimpleNamespace(guild_id=1, discord_user_id=123),
            member={"roles": []},
        )
        with self.assertRaises(HTTPException) as error:
            asyncio.run(_require_shop_access(unauthorized))
        self.assertEqual(error.exception.status_code, 403)

    def test_cross_site_sessions_require_secure_none_cookie(self):
        self.assertEqual(
            _session_cookie_options("https://api.example.com", "https://app.example.net"),
            {"secure": True, "samesite": "none"},
        )
        self.assertEqual(
            _session_cookie_options("http://localhost:8000", "http://localhost:3000"),
            {"secure": False, "samesite": "lax"},
        )

    def test_balance_set_requires_nonnegative_cent_precision_and_reason(self):
        payload = BalanceSetRequest(account_type="wallet", balance="123.45", reason="  correction  ")
        self.assertEqual(payload.balance, Decimal("123.45"))
        self.assertEqual(payload.reason, "correction")
        for invalid in (
            {"account_type": "wallet", "balance": "-1.00", "reason": "reason"},
            {"account_type": "bank", "balance": "1.00", "reason": "reason"},
            {"account_type": "wallet", "balance": "1.001", "reason": "reason"},
            {"account_type": "wallet", "balance": "1.00", "reason": "   "},
        ):
            with self.subTest(payload=invalid), self.assertRaises(ValidationError):
                BalanceSetRequest(**invalid)

    def test_bank_images_require_matching_supported_content_types(self):
        _validate_bank_image(b"\x89PNG\r\n\x1a\nimage", "image/png")
        _validate_bank_image(b"\xff\xd8\xffimage", "image/jpeg")
        _validate_bank_image(b"GIF89aimage", "image/gif")
        _validate_bank_image(b"RIFFxxxxWEBPimage", "image/webp")
        with self.assertRaises(HTTPException):
            _validate_bank_image(b"\x89PNG\r\n\x1a\nimage", "image/jpeg")
        with self.assertRaises(HTTPException):
            _validate_bank_image(b"<svg></svg>", "image/svg+xml")

    def test_bank_image_upload_size_is_capped(self):
        with self.assertRaises(HTTPException) as error:
            _validate_bank_image(b"x" * (8 * 1024 * 1024 + 1), "image/png")
        self.assertEqual(error.exception.status_code, 413)


if __name__ == "__main__":
    unittest.main()
