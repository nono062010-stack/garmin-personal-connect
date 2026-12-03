from client import ActivityQueryError, activity_query, activity_page
from aggregation import compare_activities, summarize_activities
from metrics import DEMO, SOURCE, activity_details, activity_history, date_value, history, snapshot

TOOL_NAME = "list_activities"


PROPERTIES = {
    "start_date": {"type": "string", "format": "date", "description": "First Garmin calendar date."},
    "end_date": {"type": "string", "format": "date", "description": "Last Garmin calendar date."},
    "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
    "offset": {"type": "integer", "minimum": 0, "maximum": 10_000, "default": 0},
}


DATES = {key: PROPERTIES[key] for key in ("start_date", "end_date")}


EXTRA_TOOLS = {
    "get_health_history": (
        "Read dated sleep, HRV, daily wellness, or VO2 max records.",
        {**DATES, "kind": {"type": "string", "enum": ["sleep", "hrv", "daily", "vo2max"]}},
        ["kind", *DATES],
    ),
    "get_activity_details": (
        "Read location-free detail for a recorded activity. Demo ID is 1.",
        {"activity_id": {"type": "string", "pattern": "^[1-9][0-9]{0,18}$"},
         "include_workout": {"type": "boolean", "default": False}},
        ["activity_id"],
    ),
    "get_training_summary": (
        "Calculate calendar-period totals and optionally compare two equal-length date ranges.",
        {**DATES, "grouping": {"type": "string", "enum": ["week", "month", "year"]},
         "compare_to": {"type": "object", "properties": DATES, "required": list(DATES),
                        "additionalProperties": False}},
        [*DATES, "grouping"],
    ),
    "get_daily_snapshot": (
        "Read a compact daily summary of sleep, HRV, wellness and recent activity.",
        {"calendar_date": {"type": "string", "format": "date"},
         "detail": {"type": "string", "enum": ["compact", "expanded"], "default": "compact"}},
        ["calendar_date"],
    ),
}


def call_extra(name, arguments, provider):
    if name == "get_health_history":
        return history(provider, **arguments)
    if name == "get_activity_details":
        return activity_details(provider, **arguments)
    if name == "get_daily_snapshot":
        return snapshot(provider, detail=arguments.get("detail", "compact"),
                        calendar_date=arguments["calendar_date"])
    grouping = arguments["grouping"]
    if type(grouping) is not str or grouping not in ("week", "month", "year"):
        raise ActivityQueryError("Choose week, month, or year grouping.")
    start, end = arguments["start_date"], arguments["end_date"]
    source = SOURCE if provider is not None else DEMO
    if "compare_to" not in arguments:
        return {"source": source, **summarize_activities(activity_history(provider, start, end), grouping)}

    reference = arguments["compare_to"]
    if not isinstance(reference, dict) or set(reference) != set(DATES):
        raise ActivityQueryError("Provide comparison start_date and end_date.")
    current_range = date_value(start), date_value(end)
    reference_range = date_value(reference["start_date"]), date_value(reference["end_date"])
    days = (current_range[1] - current_range[0]).days
    if not 0 <= days < 366 or days != (reference_range[1] - reference_range[0]).days:
        raise ActivityQueryError("Compare ordered ranges of equal length, up to 366 calendar days each.")
    records = activity_history(provider, start, end)
    reference_records = activity_history(provider, reference["start_date"], reference["end_date"])
    comparison = compare_activities(records, reference_records, current_range, reference_range)
    comparison["provenance"] = {
        "input_source": source,
        "input_kind": "synthetic_fixture" if provider is None else "recorded_activity_summary",
        "output_kind": "calculated",
        "units": {"distance_metres": "m", "duration_seconds": "s",
                  "running_pace_seconds_per_km": "s/km", "percentage_change": "%"},
    }
    return {"source": source, **summarize_activities(records, grouping),
            "comparison": comparison}
