import unittest

from badges import BADGE_TYPES, badge_definitions, build_badge_display_suffix, build_visible_badges


class BadgeDisplayTests(unittest.TestCase):
    def test_all_seven_badge_types_are_defined(self):
        definitions = badge_definitions()
        self.assertEqual(len(definitions), 7)
        self.assertEqual(
            {badge["type"] for badge in definitions},
            {
                "administrator",
                "moderator",
                "tester",
                "verified",
                "verified-plus",
                "bank-verified",
                "bank-verified-plus",
            },
        )

    def test_only_assigned_badges_are_displayed(self):
        visible = build_visible_badges(["verified", "bank-verified", "unknown"])
        self.assertEqual(
            [badge["type"] for badge in visible],
            ["verified", "bank-verified"],
        )

    def test_badge_definitions_use_supplied_server_emojis(self):
        definitions = {item["type"]: item for item in badge_definitions()}
        self.assertEqual(definitions["administrator"]["emoji"], "<:administrator:1579321613323862036>")
        self.assertEqual(definitions["moderator"]["emoji"], "<:moderator:1579321614871306390>")
        self.assertEqual(definitions["tester"]["emoji"], "<:tester:1579321616003764274>")
        self.assertEqual(definitions["verified"]["emoji"], "<:verified:1579321617274900640>")
        self.assertEqual(definitions["verified-plus"]["emoji"], "<:verifiedplus:1579321618457567344>")
        self.assertEqual(definitions["bank-verified"]["emoji"], "<:verified:1579321617274900640>")
        self.assertEqual(definitions["bank-verified-plus"]["emoji"], "<:verifiedplus:1579321618457567344>")

    def test_badge_display_includes_readable_fallback_labels(self):
        suffix = build_badge_display_suffix(
            [{"type": "verified", "label": "Verified", "emoji": "✅"}]
        )
        self.assertEqual(suffix, "  ✅ Verified")

    def test_configured_server_emoji_takes_precedence_over_uploaded_artwork(self):
        suffix = build_badge_display_suffix(
            [{"type": "verified", "label": "Verified", "emoji": "<:verified:1579321617274900640>"}],
            {"verified": "<:fih_badge_verified:123456789>"},
        )
        self.assertEqual(suffix, "  <:verified:1579321617274900640> Verified")

    def test_members_can_hide_badges_without_removing_assignments(self):
        assigned = ["administrator", "verified", "bank-verified-plus"]
        visible = build_visible_badges(assigned, ["verified"])
        self.assertEqual(
            [badge["type"] for badge in visible],
            ["administrator", "bank-verified-plus"],
        )
        self.assertIn("verified", BADGE_TYPES)

    def test_multiple_badges_keep_the_defined_order(self):
        visible = build_visible_badges(["tester", "moderator", "verified"])
        self.assertEqual(
            [badge["type"] for badge in visible],
            ["moderator", "tester", "verified"],
        )


if __name__ == "__main__":
    unittest.main()
