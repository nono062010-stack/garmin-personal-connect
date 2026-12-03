import unittest

from aggregation import summarize_activities


class AggregationTests(unittest.TestCase):
    def test_weekly_totals_and_paired_running_pace(self):
        rows = [
            {"startTimeLocal": "2026-11-03 10:00:00", "activityType": "running",
             "distance": 5000, "duration": 1500},
            {"startTimeLocal": "2026-11-08 10:00:00", "activityType": "trail_running",
             "distance": 10000, "duration": 4000},
            {"startTimeLocal": "2026-11-04 10:00:00", "activityType": "cycling",
             "distance": 20000, "duration": 3000},
            {"startTimeLocal": "2026-11-05 10:00:00", "activityType": "running",
             "distance": 5000},
            {"startTimeLocal": "2026-11-09 10:00:00", "activityType": "walking",
             "distance": 3000, "duration": 2100},
        ]
        result = summarize_activities(list(reversed(rows)), "week")
        first, second = result["periods"]
        self.assertEqual(first["period_start"], "2026-11-02")
        self.assertEqual(second["period_start"], "2026-11-09")
        self.assertEqual(first["activity_count"], 4)
        self.assertEqual(first["activity_types"], {"cycling": 1, "running": 2, "trail_running": 1})
        self.assertEqual(first["distance_metres"], 40000)
        self.assertEqual(first["duration_seconds"], 8500)
        self.assertEqual(first["running_pace_seconds_per_km"], 366.667)
        self.assertEqual(first["running_pace_sample_count"], 2)
        self.assertEqual(first["missing"]["running_pace"], 1)

    def test_monthly_missing_and_explicit_zero(self):
        result = summarize_activities([
            {"startTimeLocal": "2026-11-30 08:00:00", "distance": 0, "duration": True},
            {"startTimeLocal": "2026-12-01 08:00:00", "distance": float("nan")},
            {"startTimeLocal": "2026-02-30 08:00:00"}, {},
        ], "month")
        november, december = result["periods"]
        self.assertEqual(result["undated_activity_count"], 2)
        self.assertEqual(november["period_start"], "2026-11-01")
        self.assertEqual(november["distance_metres"], 0)
        self.assertIsNone(november["duration_seconds"])
        self.assertIsNone(december["distance_metres"])
        self.assertIsNone(december["running_pace_seconds_per_km"])
        self.assertEqual(december["missing"]["activity_type"], 1)

    def test_empty_and_invalid_grouping(self):
        self.assertEqual(summarize_activities([], "month")["periods"], [])
        with self.assertRaises(ValueError):
            summarize_activities([], "day")
