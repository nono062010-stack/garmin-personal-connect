"""Bounded, synthetic-only MCP projections. No uploads or outbound reads."""
from dataclasses import asdict
from datetime import date, datetime, timedelta, timezone

from activity import analyze_laps, compare_workouts, heart_rate_analysis
from client import ActivityQueryError
from fit_fixture import FIT_LAPS, FIT_ROWS
from metrics import DEMO, date_value
from providers import historical_load, historical_trend, normalize, reconcile


def measurement(metric, unit, value, day, *, source="Garmin fixture", event="demo-1",
                method="recorded"):
    return normalize("synthetic-subject", event,
                     {"metric": metric, "unit": unit, "value": value,
                      "time": day.isoformat(), "method": method},
                     source=source, synthetic=True)


def fixture_workout(activity_id):
    if type(activity_id) is not str or activity_id not in ("1", "2"):
        raise ActivityQueryError("Synthetic analysis supports activity IDs 1 and 2.")
    origin = datetime(2026, 11, 3, 9, tzinfo=timezone.utc)
    # ID 1 is a bounded projection decoded from generated FIT bytes in CI.
    if activity_id == "1":
        records = [{"timestamp": origin + timedelta(seconds=elapsed), "bpm": bpm,
                    "speed_m_s": speed} for elapsed, bpm, speed in FIT_ROWS]
        return {"input_source": "Synthetic FIT projection", "records": records, "laps": FIT_LAPS}
    return {"input_source": "Synthetic reference workout", "records": [],
            "laps": [{"total_timer_time": 1200, "total_distance": 3300}]}


def activity_analysis(activity_id, compare_activity_id=None):
    if activity_id != "1":
        raise ActivityQueryError("Detailed synthetic telemetry is available for activity ID 1.")
    profile = fixture_workout(activity_id)
    rows = profile["records"]
    result = {
        "source": DEMO,
        "activity_id": activity_id,
        "provenance": {"input_source": profile["input_source"], "synthetic": True,
                       "heart_rate_and_pace_kind": "calculated"},
        "heart_rate_samples": [{**row, "timestamp": row["timestamp"].isoformat()} for row in rows],
        "heart_rate_analysis": heart_rate_analysis(rows, [130, 145, 160]),
        "lap_analysis": analyze_laps(profile),
    }
    if compare_activity_id is not None:
        reference = fixture_workout(compare_activity_id)
        result["comparison"] = {"reference_activity_id": compare_activity_id,
                                "reference_source": reference["input_source"],
                                **compare_workouts(profile, reference)}
    return result


def health_trends(kind, start_date, end_date):
    first, last = date_value(start_date), date_value(end_date)
    if not 0 <= (last - first).days < 90:
        raise ActivityQueryError("Choose an ordered range of up to 90 calendar days.")
    fields = {
        "vo2max": [("vo2max", "mL/kg/min", 45)],
        "hrv": [("hrv", "ms", 50)],
        "sleep": [("sleep_duration", "min", 460), ("sleep_score", "points", 82),
                  ("deep_sleep", "min", 70), ("rem_sleep", "min", 100), ("light_sleep", "min", 290)],
        "daily": [("stress", "points", 24), ("body_battery", "points", 62)],
    }
    if type(kind) is not str or kind not in fields:
        raise ActivityQueryError("Choose a supported synthetic trend.")
    days = sorted({first, first + (last - first) // 2, last})
    series = {}
    for metric, unit, base in fields[kind]:
        rows = [measurement(metric, unit, base + i * (3 if metric == "sleep_duration" else 1),
                            datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc))
                for i, day in enumerate(days)]
        # Each stage advances by one minute, matching the synthetic total increase.
        trend = historical_trend(rows)
        for key in ("first", "last"):
            value = trend[key]
            trend[key] = {**asdict(value), "time": value.time.isoformat()} if value else None
        series[metric] = trend
    return {"source": DEMO, "metric": kind, "sampling": "Up to three synthetic dates",
            "trends": series}


def training_load(start_date, end_date):
    first, last = date_value(start_date), date_value(end_date)
    days = sorted({first, last})
    pairs = []
    for index, day in enumerate(days, start=1):
        instant = datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc)
        event = f"demo-load-{index}"
        pairs.append((measurement("duration", "min", 30, instant, event=event),
                      measurement("session_rpe", "0–10", 4, instant, event=event)))
    return historical_load(pairs)


class FixtureProvider:
    def __init__(self, rows):
        self.rows = rows

    def records(self):
        return self.rows


def compare_providers(calendar_date):
    day = datetime.combine(date.fromisoformat(calendar_date), datetime.min.time(), tzinfo=timezone.utc)
    garmin = measurement("distance", "km", 3.6, day)
    partner = measurement("distance", "m", 3595, day,
                          source="Fitness AI fixture", method="estimated")
    sleep = measurement("sleep_score", "points", 82, day, source="Fitness AI fixture")
    reconciled = reconcile([FixtureProvider([garmin, garmin]), FixtureProvider([partner, sleep])])

    def project(row):
        return {**asdict(row), "time": row.time.isoformat()}

    return [{"preferred": project(group["preferred"]),
             "observations": [project(row) for row in group["observations"]],
             "conflict": group["conflict"]} for group in reconciled]
