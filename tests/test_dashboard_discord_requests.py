import unittest

from dashboard import _can_use_stale_discord_cache, _discord_cache_ttl, _discord_error_detail


class DiscordRequestHelperTests(unittest.TestCase):
    def test_channel_and_role_lists_use_short_cache(self):
        self.assertEqual(_discord_cache_ttl("/guilds/123/channels"), 60)
        self.assertEqual(_discord_cache_ttl("/guilds/123/roles"), 60)

    def test_member_verification_uses_shorter_cache(self):
        self.assertEqual(_discord_cache_ttl("/guilds/123/members/456"), 15)

    def test_only_channel_lists_can_use_stale_cache(self):
        self.assertTrue(_can_use_stale_discord_cache("/guilds/123/channels", []))
        self.assertFalse(_can_use_stale_discord_cache("/guilds/123/roles", []))
        self.assertFalse(_can_use_stale_discord_cache("/guilds/123/channels", None))

    def test_channel_access_error_is_not_reported_as_membership_failure(self):
        detail = _discord_error_detail("/guilds/123/channels", 403, 50001)
        self.assertIn("server channels", detail)
        self.assertNotIn("membership", detail.lower())

    def test_invalid_token_error_is_actionable(self):
        detail = _discord_error_detail("/guilds/123/channels", 401)
        self.assertIn("DISCORD_TOKEN", detail)

    def test_rate_limit_error_includes_retry_after(self):
        detail = _discord_error_detail("/guilds/123/channels", 429, retry_after="2")
        self.assertIn("2 seconds", detail)


if __name__ == "__main__":
    unittest.main()
