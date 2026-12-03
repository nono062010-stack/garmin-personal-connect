from unittest import TestCase
from unittest.mock import Mock

from client import ActivityQueryError, GarminError
from metrics import activity_details, activity_history, history, project_history


class MetricProjectionTests(TestCase):
    def test_sleep_and_hrv_ignore_identifiers_and_missing_values(self):
        day = "2026-11-01"
        sleep = list(project_history("sleep", [{
            "calendarDate": day, "sleepTimeSeconds": 28000, "deepSleepSeconds": 0,
            "avgHeartRate": True, "userProfilePK": 100, "userNote": "private",
            "sleepScores": {"overall": {"value": 81, "qualifierKey": "GOOD"}},
        }]))
        self.assertEqual(sleep, [{"date": day, "sleepTimeSeconds": 28000,
                                  "deepSleepSeconds": 0, "sleepScore": 81}])
        hrv = list(project_history("hrv", {"hrvSummaries": [{
            "calendarDate": day, "lastNightAvg": 58, "baseline": {"balancedLow": 44, "secret": 7},
        }], "userProfilePk": 100}))
        self.assertEqual(hrv, [{"date": day, "lastNightAvg": 58, "baseline": {"balancedLow": 44}}])

    def test_daily_and_vo2_keep_provider_groupings(self):
        day = "2026-11-01"
        daily = list(project_history("daily", {"data": [{
            "calendarDate": day, "bodyBattery": {"latestValue": 71, "activityEvents": [{"activityName": "private"}]},
            "movement": {"steps": {"value": 0}}, "heartRate": {"restingValue": 62},
        }]}))
        self.assertEqual(daily, [{"date": day, "bodyBattery": {"latestValue": 71},
                                  "movement": {"steps": {"value": 0}}, "heartRate": {"restingValue": 62}}])
        vo2 = list(project_history("vo2max", [{"cycling": {"calendarDate": day, "vo2MaxValue": 49}}]))
        self.assertEqual(vo2, [{"date": day, "garmin_bucket": "cycling", "vo2MaxValue": 49}])

    def test_range_split_and_bounded_query(self):
        provider = Mock()
        provider.read.return_value = []
        reply = history(provider, "sleep", "2026-10-01", "2026-11-02")
        self.assertEqual(reply["records"], [])
        params = [call.args[1] for call in provider.read.call_args_list]
        self.assertEqual(params, [
            {"startDate": "2026-10-01", "endDate": "2026-10-30"},
            {"startDate": "2026-10-31", "endDate": "2026-11-02"},
        ])
        with self.assertRaises(ActivityQueryError):
            history(provider, "sleep", "2026-01-01", "2026-11-02")

    def test_activity_detail_strips_location_and_untrusted_notes(self):
        provider = Mock()
        provider.read.side_effect = [
            {"locationName": "private", "summaryDTO": {"distance": 2000, "startLatitude": 12},
             "splitSummaries": [{"distance": 1000, "startLongitude": 45}]},
            [{"workoutName": "private", "sport": "RUNNING",
              "steps": [{"stepIndex": 1, "durationValue": 12, "notes": "private"}]}],
        ]
        result = activity_details(provider, "12", include_workout=True)
        self.assertEqual(result["summary"], {"distance": 2000})
        self.assertEqual(result["split_summaries"], [{"distance": 1000}])
        self.assertEqual(result["recorded_workouts"], [{
            "sport": "RUNNING", "steps": [{"stepIndex": 1, "durationValue": 12}],
        }])
        with self.assertRaises(ActivityQueryError):
            activity_details(provider, "../workouts")

    def test_pagination_deduplicates_and_rejects_missing_id(self):
        provider = Mock()
        activity = {"activityId": 1, "distance": 3, "startTimeLocal": "2026-11-01 09:00:00"}
        provider.read.side_effect = [[activity] * 50, [activity]]
        result = activity_history(provider, "2026-11-01", "2026-11-02")
        self.assertEqual(result, [{"distance": 3, "startTimeLocal": "2026-11-01 09:00:00"}])
        self.assertEqual([call.args[1]["start"] for call in provider.read.call_args_list], [0, 50])
        provider.read.side_effect = None
        provider.read.return_value = [{"distance": 3}]
        with self.assertRaises(GarminError):
            activity_history(provider, "2026-11-01", "2026-11-02")
