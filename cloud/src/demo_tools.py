from client import ActivityQueryError, activity_query, activity_page
from aggregation import summarize_activities
from metrics import DEMO, SOURCE, activity_details, activity_history, history, snapshot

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
        "Calculate weekly, monthly, or yearly totals; pace uses paired running duration and distance.",
        {**DATES, "grouping": {"type": "string", "enum": ["week", "month", "year"]}},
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
    records = activity_history(provider, arguments["start_date"], arguments["end_date"])
    return {"source": SOURCE if provider is not None else DEMO,
            **summarize_activities(records, grouping)}
