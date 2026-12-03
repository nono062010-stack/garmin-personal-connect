from datetime import date
import math
import re

DATE_PATTERN = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"


LOCAL_TIME_PATTERN = DATE_PATTERN + r"[ T][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?"


METRICS = (
    "distance", "duration", "averageSpeed", "averageHR", "maxHR",
    "averageRunningCadenceInStepsPerMinute", "elevationGain",
)


class GarminError(RuntimeError):
    """A fixed message safe to return through MCP."""


class ActivityQueryError(ValueError):
    """A fixed validation message safe to return through MCP."""


def activity_query(start_date, end_date, limit=20, offset=0):
    try:
        if any(type(value) is not str or not re.fullmatch(DATE_PATTERN, value)
               for value in (start_date, end_date)):
            raise ValueError
        days = (date.fromisoformat(end_date) - date.fromisoformat(start_date)).days
        if not 0 <= days <= 366:
            raise ValueError
    except ValueError:
        raise ActivityQueryError("Use valid YYYY-MM-DD dates in order, up to 366 days apart.") from None
    if type(limit) is not int or not 1 <= limit <= 50:
        raise ActivityQueryError("Limit must be an integer between 1 and 50.")
    if type(offset) is not int or not 0 <= offset <= 10_000:
        raise ActivityQueryError("Offset must be an integer between 0 and 10000.")
    return {"startDate": start_date, "endDate": end_date, "limit": limit, "start": offset}


def summarize_activity(item):
    summary = {}
    for field in METRICS:
        value = item.get(field)
        if (type(value) is int and abs(value) < 10**15) or (
            type(value) is float and math.isfinite(value)
        ):
            summary[field] = value
    local_time = item.get("startTimeLocal")
    if isinstance(local_time, str) and re.fullmatch(LOCAL_TIME_PATTERN, local_time):
        summary["startTimeLocal"] = local_time
    kind = item.get("activityType")
    if isinstance(kind, dict):
        kind = kind.get("typeKey")
    if isinstance(kind, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,49}", kind):
        summary["activityType"] = kind
    return summary


def activity_page(result, query, source):
    if isinstance(result, dict):
        result = result.get("data", result.get("activities"))
    if not isinstance(result, list) or any(not isinstance(item, dict) for item in result):
        raise GarminError("Garmin returned an unexpected activity response.")
    limit, offset = query["limit"], query["start"]
    next_offset = offset + limit
    return {
        "source": source,
        "activities": [summarize_activity(item) for item in result[:limit]],
        "offset": offset,
        "limit": limit,
        "next_offset": next_offset if len(result) >= limit and next_offset <= 10_000 else None,
        "pagination_note": "A full page may have more results. Narrow the dates if the offset cap is reached.",
    }
