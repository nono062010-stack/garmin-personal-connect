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
        {**DATES, "kind": {"type": "string", "enum": ["sleep", "hrv", "daily", "vo2max"]},
         "include_trend": {"type": "boolean", "default": False}},
        ["kind", *DATES],
    ),
    "get_activity_details": (
        "Read location-free detail for a recorded activity. Demo ID is 1.",
        {"activity_id": {"type": "string", "pattern": "^[1-9][0-9]{0,18}$"},
         "include_workout": {"type": "boolean", "default": False},
         "include_analysis": {"type": "boolean", "default": False},
         "sample_limit": {"type": "integer", "minimum": 0, "maximum": 121, "default": 30,
                          "description": "Number of synthetic telemetry samples to return. Zero gives summaries only."},
         "sample_offset": {"type": "integer", "minimum": 0, "maximum": 121, "default": 0},
         "compare_activity_id": {"type": "string", "enum": ["1", "2"]}},
        ["activity_id"],
    ),
    "get_training_summary": (
        "Calculate calendar-period totals and optionally compare two equal-length date ranges.",
        {**DATES, "grouping": {"type": "string", "enum": ["week", "month", "year"]},
         "include_estimated_load": {"type": "boolean", "default": False},
         "compare_to": {"type": "object", "properties": DATES, "required": list(DATES),
                        "additionalProperties": False}},
        [*DATES, "grouping"],
    ),
    "get_daily_snapshot": (
        "Read a compact daily summary of sleep, HRV, wellness and recent activity.",
        {"calendar_date": {"type": "string", "format": "date"},
         "detail": {"type": "string", "enum": ["compact", "expanded"], "default": "compact"},
         "include_provider_comparison": {"type": "boolean", "default": False}},
        ["calendar_date"],
    ),
}


def synthetic_option(arguments, name, provider):
    enabled = arguments.get(name, False)
    if type(enabled) is not bool:
        raise ActivityQueryError("Use a boolean for " + name + ".")
    if enabled and provider is not None:
        raise ActivityQueryError("This analysis currently uses synthetic fixtures only.")
    return enabled


def call_extra(name, arguments, provider):
    if name == "get_health_history":
        inputs = {key: arguments[key] for key in ("kind", *DATES)}
        if synthetic_option(arguments, "include_trend", provider):
            from synthetic_analysis import health_trends

            return health_trends(**inputs)
        return history(provider, **inputs)
    if name == "get_activity_details":
        enabled = synthetic_option(arguments, "include_analysis", provider)
        if not enabled and {"sample_limit", "sample_offset"}.intersection(arguments):
            raise ActivityQueryError("Enable analysis before requesting a sample page.")
        if "compare_activity_id" in arguments and (
                not enabled or arguments["compare_activity_id"] not in ("1", "2")):
            raise ActivityQueryError("To compare, enable analysis and choose synthetic ID 1 or 2.")
        result = activity_details(provider, arguments["activity_id"],
                                  arguments.get("include_workout", False))
        if enabled:
            from synthetic_analysis import activity_analysis

            result["analysis"] = activity_analysis(arguments["activity_id"],
                                                   arguments.get("compare_activity_id"),
                                                   arguments.get("sample_limit", 30),
                                                   arguments.get("sample_offset", 0))
        return result
    if name == "get_daily_snapshot":
        enabled = synthetic_option(arguments, "include_provider_comparison", provider)
        calendar_date = arguments["calendar_date"]
        result = snapshot(provider, detail=arguments.get("detail", "compact"),
                          calendar_date=calendar_date)
        if enabled:
            from synthetic_analysis import compare_providers

            result["provider_comparison"] = compare_providers(calendar_date)
        return result
    grouping = arguments["grouping"]
    if type(grouping) is not str or grouping not in ("week", "month", "year"):
        raise ActivityQueryError("Choose week, month, or year grouping.")
    start, end = arguments["start_date"], arguments["end_date"]
    source = SOURCE if provider is not None else DEMO
    estimate = synthetic_option(arguments, "include_estimated_load", provider)
    if estimate:
        from synthetic_analysis import training_load
    if "compare_to" not in arguments:
        result = {"source": source, **summarize_activities(activity_history(provider, start, end), grouping)}
        if estimate:
            result["estimated_session_load"] = training_load(start, end)
        return result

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
    result = {"source": source, **summarize_activities(records, grouping), "comparison": comparison}
    if estimate:
        result["estimated_session_load"] = training_load(start, end)
    return result
