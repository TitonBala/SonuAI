"""v1.5.3 Phase-0 regression tests — day/night time context +
timezone migration for legacy profiles (user directive 2026-12-08)."""
import unittest
from datetime import datetime, timezone

import user_profile as up


class LocalTimeContextTest(unittest.TestCase):

    def test_day_night_by_timezone(self):
        # 18:30 UTC + 06:00 → 00:30 local (Bangladesh) → night
        tc = up.local_time_context(
            datetime(2026, 12, 8, 18, 30, tzinfo=timezone.utc),
            "Bangladesh · UTC+06:00 (Dhaka)")
        self.assertEqual(tc["part_of_day"], "night")
        self.assertEqual(tc["offset"], "UTC+06:00")
        # 03:00 UTC + 05:30 → 08:30 local (India) → morning
        tc2 = up.local_time_context(
            datetime(2026, 12, 8, 3, 0, tzinfo=timezone.utc),
            "India · UTC+05:30 (Kolkata)")
        self.assertEqual(tc2["part_of_day"], "morning")
        # 14:00 UTC + 05:30 → 19:30 → evening
        tc3 = up.local_time_context(
            datetime(2026, 12, 8, 14, 0, tzinfo=timezone.utc),
            "India · UTC+05:30 (Kolkata)")
        self.assertEqual(tc3["part_of_day"], "evening")

    def test_fallback_india_when_label_missing(self):
        tc = up.local_time_context(
            datetime(2026, 12, 8, 0, 0, tzinfo=timezone.utc), "")
        self.assertEqual(tc["offset"], "UTC+05:30")

    def test_never_raises(self):
        tc = up.local_time_context("garbage", "garbage")  # type: ignore
        self.assertIsInstance(tc, dict)


class PromptTimeInjectionTest(unittest.TestCase):

    def test_prompt_includes_local_time_block(self):
        prof = up.save_profile({
            "wizard_completed": True, "language": "bn",
            "active_character": "bestfriend",
            "user": {"name": "Titon", "age": "22", "dob": "14/03/2004",
                     "timezone": "India · UTC+05:30 (Kolkata)"}})
        extras = up.prompt_extras(prof)
        self.assertIn("[LOCAL TIME]", extras)
        self.assertIn("UTC+05:30", extras)
        self.assertIn("local time", extras.lower())
        self.assertIn("Greet by the time of day", extras)

    def test_prompt_keeps_dob_and_tz(self):
        prof = up.save_profile({
            "user": {"name": "Titon", "dob": "14/03/2004",
                     "timezone": "Bangladesh · UTC+06:00 (Dhaka)"}})
        extras = up.prompt_extras(prof)
        self.assertIn("14/03/2004", extras)
        self.assertIn("Bangladesh", extras)


class TimezoneMigrationTest(unittest.TestCase):
    """Old profiles (pre-dropdown) must get the India default."""

    def test_legacy_profile_gets_india_default(self):
        prof = up.save_profile({
            "wizard_completed": True,
            "user": {"name": "Legacy", "age": "30"}})   # no timezone key
        cur = up.get_profile()
        self.assertTrue(str(cur["user"].get("timezone", "")).startswith("India"))

    def test_existing_timezone_not_overwritten(self):
        up.save_profile({
            "user": {"name": "Titon",
                     "timezone": "Bangladesh · UTC+06:00 (Dhaka)"}})
        cur = up.get_profile()
        self.assertIn("Bangladesh", cur["user"]["timezone"])


if __name__ == "__main__":
    unittest.main()
