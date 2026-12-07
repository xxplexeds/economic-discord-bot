import unittest

from badges import BADGE_TYPES, badge_definitions, build_visible_badges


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
