"""Deterministic summaries of Garmin activity rows by local calendar period."""

from collections import Counter, defaultdict
from datetime import date, timedelta
from math import fsum, isfinite


def _measurement(value):
    if type(value) in (int, float) and 0 <= value <= 1e15 and isfinite(value):
        return float(value)
    return None


def _local_date(row):
    value = row.get("startTimeLocal")
    if not isinstance(value, str):
        return None
    try:
        return date.fromisoformat(value[:10])
    except ValueError:
        return None


def _summarize_period(period, activities):
    counts = Counter()
    distances, durations, running_pairs = [], [], []
    missing_type = 0
    running = 0
    for activity in activities:
        kind = activity.get("activityType")
        if isinstance(kind, str) and kind:
            counts[kind] += 1
        else:
            missing_type += 1
        distance = _measurement(activity.get("distance"))
        duration = _measurement(activity.get("duration"))
        if distance is not None:
            distances.append(distance)
        if duration is not None:
            durations.append(duration)
        if isinstance(kind, str) and (kind == "running" or kind.endswith("_running")):
            running += 1
            if distance and duration:
                running_pairs.append((distance, duration))
    paired_distance = fsum(pair[0] for pair in running_pairs)
    paired_duration = fsum(pair[1] for pair in running_pairs)
    return {
        "period_start": period.isoformat(),
        "activity_count": len(activities),
        "activity_types": dict(sorted(counts.items())),
        "distance_metres": round(fsum(distances), 3) if distances else None,
        "duration_seconds": round(fsum(durations), 3) if durations else None,
        "running_pace_seconds_per_km": (
            round(paired_duration * 1000 / paired_distance, 3)
            if paired_distance and isfinite(paired_duration * 1000 / paired_distance)
            else None
        ),
        "running_pace_sample_count": len(running_pairs),
        "missing": {
            "distance": len(activities) - len(distances),
            "duration": len(activities) - len(durations),
            "activity_type": missing_type,
            "running_pace": running - len(running_pairs),
        },
    }


def summarize_activities(rows, grouping):
    """Group fetched rows by calendar period; null denotes absent totals."""
    if grouping not in ("week", "month", "year"):
        raise ValueError("Grouping must be week, month, or year.")
    periods = defaultdict(list)
    undated_count = 0
    for row in rows:
        day = _local_date(row)
        if day is None:
            undated_count += 1
            continue
        if grouping == "week":
            period = day - timedelta(days=day.weekday())
        elif grouping == "month":
            period = day.replace(day=1)
        else:
            period = day.replace(month=1, day=1)
        periods[period].append(row)
    return {
        "grouping": grouping,
        "periods": [_summarize_period(period, periods[period]) for period in sorted(periods)],
        "undated_activity_count": undated_count,
        "pace_method": "Recorded running duration divided by distance for paired positive readings.",
    }


def compare_activities(current_rows, reference_rows, current_range, reference_range):
    """Compare two equal-length date ranges without treating missing readings as zero."""
    def summarize_range(rows, bounds):
        start, end = bounds
        dated = []
        for row in rows:
            day = _local_date(row)
            if day is not None and start <= day <= end:
                dated.append(row)
        return _summarize_period(start, dated)

    current = summarize_range(current_rows, current_range)
    reference = summarize_range(reference_rows, reference_range)
    keys = ("activity_count", "distance_metres", "duration_seconds", "running_pace_seconds_per_km")
    deltas, changes, availability = {}, {}, {}
    for key in keys:
        left, right = current[key], reference[key]
        missing_field = {"distance_metres": "distance", "duration_seconds": "duration",
                         "running_pace_seconds_per_km": "running_pace"}.get(key)
        complete = missing_field is None or not (
            current["missing"][missing_field] or reference["missing"][missing_field])
        deltas[key] = round(left - right, 3) if complete and left is not None and right is not None else None
        changes[key] = round(100 * deltas[key] / right, 3) if deltas[key] is not None and right else None
        availability[key] = (
            "missing_inputs" if left is None or right is None else
            "partial_inputs" if not complete else
            "zero_reference" if not right else "available"
        )
    return {
        "current": {**current, "period_end": current_range[1].isoformat()},
        "reference": {**reference, "period_end": reference_range[1].isoformat()},
        "current_minus_reference": deltas,
        "percentage_change": changes,
        "availability": availability,
        "method": "Calculated from recorded activity summaries. Missing inputs suppress the affected delta. A negative pace delta means faster running.",
    }
