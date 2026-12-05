"""Generate the native benchmark cases from the Python synthetic business logic."""
import json
import sys
from random import Random
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
from client import activity_page, activity_query
from demo_tools import EXTRA_TOOLS, call_extra
from metrics import DEMO, SLEEP, UNITS, demo_activity, history
from fit_fixture import FIT_ROWS, FIT_LAPS
from datetime import date, timedelta
from math import ceil
from time import perf_counter, process_time


class SleepFixture:
    def read(self, _route, params):
        start, end = (date.fromisoformat(params[key]) for key in ("startDate", "endDate"))
        return [{"calendarDate": (start + timedelta(days=i)).isoformat(),
                 **dict.fromkeys(SLEEP.split(), 60), "sleepScores": {"overall": {"value": 83}}}
                for i in range((end - start).days + 1)]


day = "2026-11-03"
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


def result(name, args):
    if name == "list_activities":
        query = activity_query(**args)
        return activity_page([] if query["start"] else [demo_activity(query["startDate"])], query, DEMO)
    if name == "get_health_history" and args["kind"] == "sleep" and not args.get("include_trend"):
        return {**history(SleepFixture(), **{key: args[key] for key in ("kind","start_date","end_date")}),
                "source": DEMO}
    return call_extra(name, args, None)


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
              "sleepFields": dict.fromkeys(SLEEP.split(), 60)}}
    if sys.argv[1:] != ["--runtime"]:
        output["cases"] = [{"name": name, "arguments": args, "expected": result(name, args)}
                           for name, args in cases]
    print(json.dumps(output, allow_nan=False, separators=(",", ":")))
