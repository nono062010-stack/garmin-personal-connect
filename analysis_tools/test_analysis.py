from datetime import datetime, timedelta, timezone
from pathlib import Path
from runpy import run_path
from struct import pack
import unittest

from garmin_fit_sdk import CrcCalculator

from analysis_tools.activity import analyze_laps, compare_workouts, heart_rate_analysis, parse_fit
from analysis_tools.providers import historical_load, historical_trend, normalize, reconcile, session_load


def synthetic_fit():
    record_definition = bytes([0x40, 0, 0, 20, 0, 3, 253, 4, 0x86, 3, 1, 2, 6, 2, 0x84])
    samples = b"".join(pack("<BIBH", 0, 1000000000 + index * 10, 140 if index < 60 else 154, 3000)
                       for index in range(121))
    lap = bytes([0x41, 0, 0, 19, 0, 2, 8, 4, 0x86, 9, 4, 0x86])
    data = record_definition + samples + lap + pack("<BII", 1, 1200000, 360000)
    header = pack("<BBHI4s", 12, 16, 100, len(data), b".FIT")
    content = header + data
    return content + pack("<H", CrcCalculator.calculate_crc(content, 0, len(content)))


class FixtureProvider:
    def __init__(self, measurements):
        self.measurements = measurements

    def records(self):
        return self.measurements


def observation(metric, unit, value, source="Garmin fixture", *,
                time="2026-11-03T08:00:00+02:00", method="recorded", synthetic=True):
    return normalize("test-subject", "explicitly-matched-event",
                     dict(metric=metric, unit=unit, value=value, time=time, method=method),
                     source=source, synthetic=synthetic)


class AnalysisTests(unittest.TestCase):
    def test_worker_and_offline_analytics_share_the_same_sources(self):
        root = Path(__file__).resolve().parents[1]
        for name in ("activity.py", "providers.py"):
            expected = (root / "analysis_tools" / name).read_text(encoding="utf-8")
            for target in ("cloud/src", "cloud/portable"):
                self.assertEqual((root / target / name).read_text(encoding="utf-8"), expected)
        for name in ("fit_fixture.py", "synthetic_analysis.py", "demo_tools.py"):
            self.assertEqual((root / "cloud/src" / name).read_text(encoding="utf-8"),
                             (root / "cloud/portable" / name).read_text(encoding="utf-8"))

    def test_fit_integrity_samples_laps_comparison_and_drift(self):
        data = synthetic_fit()
        fit = parse_fit(data)
        fixture = run_path(str(Path(__file__).resolve().parents[1] / "cloud/src/fit_fixture.py"))
        first = fit["records"][0]["timestamp"]
        self.assertEqual(fixture["FIT_ROWS"], [
            (int((r["timestamp"] - first).total_seconds()), r["bpm"], r["speed_m_s"])
            for r in fit["records"]])
        self.assertEqual(fixture["FIT_LAPS"], fit["laps"])
        self.assertEqual(len(fit["records"]), 121)
        self.assertEqual(fit["records"][0]["bpm"], 140)
        self.assertEqual(fit["records"][0]["speed_m_s"], 3)
        self.assertEqual(fit["laps"], [{"total_timer_time": 1200, "total_distance": 3600}])
        self.assertAlmostEqual(analyze_laps(fit)["laps"][0]["pace_seconds_per_km"], 1000 / 3)
        result = heart_rate_analysis(fit["records"], [145])
        self.assertEqual(result["seconds_by_zone"], [600, 600])
        self.assertAlmostEqual(result["heart_rate_drift_pct"], 100 * (1 - 140 / 154))
        self.assertIsNone(heart_rate_analysis(fit["records"][::2], [145])["heart_rate_drift_pct"])
        self.assertIsNone(compare_workouts(fit, {"laps": [{}]})["lap_totals"]["total_distance"]["first_minus_second"])
        self.assertEqual(compare_workouts(fit, fit)["lap_totals"]["total_distance"]["first_minus_second"], 0)
        with self.assertRaisesRegex(ValueError, "integrity"):
            parse_fit(data[:-1] + bytes([data[-1] ^ 1]))

    def test_normalization_deduplication_conflict_and_fixture_isolation(self):
        garmin = observation("distance", "km", 3.6)
        fmp = observation("distance", "m", 3595, "Fitness AI fixture", method="estimated",
                          time="2026-11-03T06:00:00Z")
        other = observation("sleep_score", "points", 82, "Fitness AI fixture")
        live = observation("distance", "km", 3.6, synthetic=False)
        groups = reconcile([FixtureProvider([garmin, garmin, live]), FixtureProvider([fmp, other])])
        self.assertEqual(len(groups), 3)
        self.assertEqual(groups[0]["preferred"], garmin)
        self.assertEqual(len(groups[0]["observations"]), 2)
        self.assertTrue(groups[0]["conflict"])
        self.assertEqual(garmin.value, 3600)
        self.assertEqual(garmin.time.tzinfo, timezone.utc)
        with self.assertRaises(ValueError):
            observation("distance", "m", 1, time="2026-11-03T06:00:00")

    def test_trends_and_estimated_load(self):
        for metric, unit in (("vo2max", "mL/kg/min"), ("hrv", "ms"),
                             ("sleep_duration", "min"), ("stress", "points"), ("body_battery", "points")):
            first = observation(metric, unit, 40)
            second = observation(metric, unit, 42, time="2026-11-04T06:00:00Z")
            trend = historical_trend([second, first, first])
            self.assertEqual(trend["observations"], 2)
            self.assertEqual(trend["change"], second.value - first.value)
        self.assertIsNone(historical_trend([first])["change"])
        duration = observation("duration", "min", 30)
        exertion = observation("session_rpe", "0–10", 4)
        self.assertEqual(session_load(duration, exertion)["load_au"], 120)
        self.assertEqual(historical_load([(duration, exertion)])["days"][0]["load_au"], 120)
        with self.assertRaises(ValueError):
            historical_load([(duration, exertion), (duration, exertion)])
        with self.assertRaises(ValueError):
            session_load(duration, observation("session_rpe", "0–10", 4, method="estimated"))
