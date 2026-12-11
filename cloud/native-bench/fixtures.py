"""Generate the native benchmark cases from the Python synthetic business logic."""
import json
import sys
from dataclasses import asdict
from random import Random
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from client import METRICS, activity_page, activity_query
from demo_tools import EXTRA_TOOLS, call_extra
from metrics import ACTIVITY, DAILY_GROUPS, DEMO, SLEEP, UNITS
from aggregation import compare_activities, summarize_activities
from synthetic_analysis import FixtureProvider, fixture_workout, measurement
from providers import historical_load, historical_trend, reconcile
from fit_fixture import FIT_ROWS, FIT_LAPS
from datetime import date, datetime, timedelta, timezone
from math import ceil
from time import perf_counter, process_time


day = "2026-11-03"
activities = [
    {"id": identifier, "startTimeLocal": stamp + " 09:00:00", "activityType": "walking",
     "distance": lap["total_distance"], "duration": lap["total_timer_time"]}
    for identifier, stamp in [("1", day), ("2", "2026-10-27")]
    for lap in fixture_workout(identifier)["laps"]
]
health_origin = date(2026, 11, 1)
health_cycle_days = 7
session_rpe = 4
dates = {"start_date": day, "end_date": day}
cases = [
    ("list_activities", {**dates, "limit": 1}),
    ("list_activities", {"start_date": "2025-11-02", "end_date": day, "limit": 50, "offset": 10000}),
    ("get_activity_details", {"activity_id": "1", "include_analysis": True}),
    ("get_activity_details", {"activity_id": "1", "include_analysis": True,
                              "sample_limit": 121, "compare_activity_id": "2"}),
    ("get_health_history", {**dates, "kind": "sleep"}),
    ("get_health_history", {"start_date": "2026-08-06", "end_date": day, "kind": "sleep"}),
    *[("get_health_history", {"start_date": "2026-08-06", "end_date": day,
                              "kind": kind, "include_trend": True})
      for kind in ("sleep", "hrv", "daily", "vo2max")],
    ("get_training_summary", {**dates, "grouping": "week"}),
    ("get_training_summary", {"start_date": "2025-11-03", "end_date": day, "grouping": "week",
                              "include_estimated_load": True, "compare_to": {
                                  "start_date": "2024-11-02", "end_date": "2025-11-02"}}),
    ("get_daily_snapshot", {"calendar_date": day, "detail": "compact"}),
    ("get_daily_snapshot", {"calendar_date": day, "detail": "expanded",
                             "include_provider_comparison": True}),
    ("get_training_summary", {**dates, "grouping": "week", "include_estimated_load": True,
                              "compare_to": {"start_date": "2026-10-27", "end_date": "2026-10-27"}}),
    ("list_activities", {"start_date": "2026-10-27", "end_date": day, "limit": 1, "offset": 1}),
    *[("get_health_history", {"start_date": "2026-11-01", "end_date": day, "kind": kind,
                              "include_trend": trend}) for kind in ("sleep", "hrv") for trend in (False, True)],
]

# Deliberately outside the original lookup table. A reproducible seed exercises
# argument combinations without checking any expected response into the Worker.
random = Random(250205)
for i in range(6):
    first = date(2025, 1, 1) + timedelta(days=random.randrange(365))
    end = first + timedelta(days=random.randrange(90))
    window = {"start_date": first.isoformat(), "end_date": end.isoformat()}
    cases.extend([
        ("list_activities", {**window, "limit": random.randint(1,50), "offset": i}),
        ("get_activity_details", {"activity_id":"1", "include_analysis":True, "include_workout":bool(i%2),
                                  "sample_offset":random.randint(0,121), "sample_limit":random.randint(0,121),
                                  "compare_activity_id":str(1+i%2)}),
        ("get_health_history", {**window, "kind":("vo2max","daily","sleep","hrv")[i%4],
                                "include_trend":bool(i%2)}),
        ("get_training_summary", {**window, "grouping":("week","month","year")[i%3],
                                  "include_estimated_load":True}),
        ("get_daily_snapshot", {"calendar_date":end.isoformat(), "detail":"expanded",
                                 "include_provider_comparison":True}),
    ])


def selected(start, end):
    return [{key: value for key, value in row.items() if key != "id"} for row in activities
            if start <= row["startTimeLocal"][:10] <= end]


def instant(day):
    return datetime.combine(day, datetime.min.time(), tzinfo=timezone.utc)


def health(kind, day):
    step = (day - health_origin).days % health_cycle_days
    datum = {"date": day.isoformat()}
    if kind == "sleep":
        stages = {"deepSleepSeconds": 4200 + step * 60, "remSleepSeconds": 6000 + step * 60,
                  "lightSleepSeconds": 17400 + step * 60}
        return {**datum, **stages, "sleepTimeSeconds": sum(stages.values()), "sleepScore": 82 + step}
    if kind == "hrv":
        weekly = sum(50 + ((day - health_origin).days - i) % health_cycle_days
                     for i in range(7)) / 7
        return {**datum, "lastNightAvg": 50 + step, "weeklyAvg": weekly}
    if kind == "vo2max":
        return {**datum, "garmin_bucket": "generic", "vo2MaxValue": 45 + step}
    return {**datum, "movement": {"steps": {"value": 6000}}, "heartRate": {"restingValue": 60},
            "stress": {"avgLevel": 24 + step}, "bodyBattery": {"endOfDayValue": 62 + step}}


trend_fields = {
    "sleep": {"sleep_duration": ("s", "sleepTimeSeconds"), "sleep_score": ("points", "sleepScore"),
              "deep_sleep": ("s", "deepSleepSeconds"), "rem_sleep": ("s", "remSleepSeconds"),
              "light_sleep": ("s", "lightSleepSeconds")},
    "hrv": {"hrv": ("ms", "lastNightAvg")},
    "vo2max": {"vo2max": ("mL/kg/min", "vo2MaxValue")},
    "daily": {"stress": ("points", "stress", "avgLevel"),
              "body_battery": ("points", "bodyBattery", "endOfDayValue")},
}


def pick(row, path):
    for key in path:
        row = row[key]
    return row


def health_history(args):
    kind = args["kind"]
    start, end = (date.fromisoformat(args[key]) for key in ("start_date", "end_date"))
    base = {"source": DEMO, "metric": kind}
    if not args.get("include_trend"):
        return {**base, "units": UNITS, "records": [health(kind, start + timedelta(days=index))
                  for index in range((end - start).days + 1)]}
    days = sorted({start, start + (end - start) // 2, end})
    records = [(day, health(kind, day)) for day in days]
    trends = {}
    for metric, (unit, *path) in trend_fields[kind].items():
        trend = historical_trend([measurement(metric, unit, pick(row, path), instant(day))
                                  for day, row in records])
        for key in ("first", "last"):
            row = trend[key]
            trend[key] = {**asdict(row), "time": row.time.isoformat()}
        trends[metric] = trend
    return {**base, "sampling": "Up to three synthetic dates", "trends": trends}


def provider_comparison(day):
    stamp = instant(day)
    garmin_distance = measurement("distance", "m", activities[0]["distance"], stamp)
    garmin_sleep = measurement("sleep_score", "points", health("sleep", day)["sleepScore"], stamp)
    partner_distance = measurement("distance", "m", 3595, stamp,
                                   source="Fitness AI fixture", method="estimated")
    partner_sleep = measurement("sleep_score", "points", 82, stamp, source="Fitness AI fixture")
    groups = reconcile([FixtureProvider([garmin_distance, garmin_distance, garmin_sleep]),
                        FixtureProvider([partner_distance, partner_sleep])])

    def project(row):
        return {**asdict(row), "time": row.time.isoformat()}

    # Garmin remains the primary source for Garmin snapshot fields.
    return [{**group, "preferred": project(next(row for row in group["observations"]
                                                  if row.source == "Garmin fixture")),
             "observations": [project(row) for row in group["observations"]]} for group in groups]


def result(name, args):
    if name == "list_activities":
        query = activity_query(**args)
        return activity_page(selected(query["startDate"], query["endDate"])[query["start"]:], query, DEMO)
    if name == "get_health_history":
        return health_history(args)
    if name == "get_activity_details":
        output = call_extra(name, args, None)
        row = next((row for row in activities if row["id"] == args["activity_id"]), None)
        if row:
            output.update(summary={key: row[key] for key in ("distance", "duration")}, status="available")
        return output
    if name == "get_daily_snapshot":
        output = call_extra(name, {**args, "include_provider_comparison": False}, None)
        day = date.fromisoformat(args["calendar_date"])
        output["metrics"] = {kind: [health(kind, day)] for kind in output["metrics"]}
        recent = selected((day - timedelta(days=6)).isoformat(), day.isoformat())
        output["latest_activity_in_7_day_window"] = recent[0] if recent else None
        if args.get("include_provider_comparison"):
            same_day = day.isoformat() == activities[0]["startTimeLocal"][:10]
            output["provider_comparison"] = provider_comparison(day) if same_day else []
        return output
    start, end = (args[key] for key in ("start_date", "end_date"))
    rows = selected(start, end)
    output = {"source": DEMO, **summarize_activities(rows, args["grouping"])}
    if reference := args.get("compare_to"):
        other_start, other_end = (reference[key] for key in ("start_date", "end_date"))
        comparison = compare_activities(rows, selected(other_start, other_end),
                                        tuple(map(date.fromisoformat, (start, end))),
                                        tuple(map(date.fromisoformat, (other_start, other_end))))
        comparison["provenance"] = {"input_source": DEMO, "input_kind": "synthetic_fixture",
                                    "output_kind": "calculated", "units": {"distance_metres": "m",
                                     "duration_seconds": "s", "running_pace_seconds_per_km": "s/km",
                                     "percentage_change": "%"}}
        output["comparison"] = comparison
    if args.get("include_estimated_load"):
        pairs = []
        for row in rows:
            stamp = datetime.fromisoformat(row["startTimeLocal"]).replace(tzinfo=timezone.utc)
            event = row["startTimeLocal"]
            pairs.append((measurement("duration", "s", row["duration"], stamp, event=event),
                          measurement("session_rpe", "0–10", session_rpe, stamp, event=event)))
        output["estimated_session_load"] = historical_load(pairs)
    return output


def benchmark():
    def stats(samples):
        samples = sorted(samples)
        return [round(samples[ceil(len(samples) * q) - 1], 3) for q in (0.5, 0.95, 1)]

    for index, (name, args) in enumerate(cases, 1):
        cpu, wall = [], []
        for _ in range(21):
            start, started = process_time(), perf_counter()
            for _ in range(60):
                response = result(name, args)
                output = json.dumps({"jsonrpc":"2.0", "id":1, "result":{
                    "structuredContent": response, "content":[
                        {"type":"text", "text":json.dumps(response, separators=(",", ":"), allow_nan=False)}]
                }}, separators=(",", ":"), allow_nan=False)
            cpu.append((process_time() - start) * 1000 / 60)
            wall.append((perf_counter() - started) * 1000 / 60)
        print(json.dumps({"label":f"{name} #{index}", "cpu":stats(cpu), "wall":stats(wall),
                          "bytes":len(output.encode())}, separators=(",", ":")))


if __name__ == "__main__" and sys.argv[1:] == ["--oracle"]:
    for line in sys.stdin:
        request = json.loads(line)
        start = process_time()
        value = result(request["name"], request["arguments"])
        elapsed = (process_time() - start) * 1000
        print(json.dumps({"value": value, "cpuMs": elapsed}, allow_nan=False,
                         separators=(",", ":")), flush=True)
elif __name__ == "__main__" and sys.argv[1:] == ["--benchmark"]:
    benchmark()
elif __name__ == "__main__":
    from demo_tools import PROPERTIES
    definitions = {"list_activities": ("Read one synthetic activity summary page.",
                                       PROPERTIES, ["start_date", "end_date"]), **EXTRA_TOOLS}
    tools = [{"name": name, "description": description,
              "inputSchema": {"type": "object", "properties": properties, "required": required,
                              "additionalProperties": False},
              "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}}
             for name, (description, properties, required) in definitions.items()]
    output = {"tools": tools, "data": {"units": UNITS, "fitRows": FIT_ROWS, "fitLaps": FIT_LAPS,
              "activities": activities, "healthOrigin": health_origin.isoformat(),
              "healthCycleDays": health_cycle_days, "sessionRpe": session_rpe, "trendFields": trend_fields,
              "liveFields": {"list": METRICS, "activity": ACTIVITY.split(), "sleep": SLEEP.split(),
                             "daily": {key: fields.split() for key, fields in DAILY_GROUPS.items()}}}}
    if sys.argv[1:] != ["--runtime"]:
        output["cases"] = [{"name": name, "arguments": args, "expected": result(name, args)}
                           for name, args in cases]
    print(json.dumps(output, allow_nan=False, separators=(",", ":")))
