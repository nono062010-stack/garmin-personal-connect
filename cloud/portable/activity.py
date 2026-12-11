"""Offline, read-only activity analysis. Does not open a network connection."""
from datetime import datetime, timezone
from math import isfinite

def number(value):
    return type(value) in (int, float) and abs(value) <= 1e15 and isfinite(value)


def utc(value):
    """FIT timestamps are UTC; external providers must supply an offset."""
    if isinstance(value, str):
        value = datetime.fromisoformat(value)
    if not isinstance(value, datetime) or value.utcoffset() is None:
        raise ValueError("An offset-aware timestamp is required.")
    return value.astimezone(timezone.utc)


def parse_fit(data):
    """Decode original FIT bytes. Location and unknown fields are omitted."""
    from garmin_fit_sdk import Decoder, Stream

    if not isinstance(data, bytes) or not 14 <= len(data) <= 8 * 1024 * 1024:
        raise ValueError("Provide a binary FIT file of at most 8 MiB.")
    if not Decoder(Stream.from_byte_array(bytearray(data))).check_integrity():
        raise ValueError("FIT integrity check failed.")
    messages, errors = Decoder(Stream.from_byte_array(bytearray(data))).read()
    if errors:
        raise ValueError("FIT contains invalid messages.")
    records = []
    for row in messages.get("record_mesgs", []):
        if "timestamp" not in row:
            continue
        record = {"timestamp": utc(row["timestamp"])}
        for field, name in (("heart_rate", "bpm"), ("speed", "speed_m_s"),
                            ("enhanced_speed", "speed_m_s"), ("distance", "distance_m")):
            if number(row.get(field)):
                record[name] = row[field]
        records.append(record)
    fields = ("total_timer_time", "total_elapsed_time", "total_distance",
              "avg_heart_rate", "max_heart_rate", "total_ascent", "total_descent")
    laps = [{key: lap[key] for key in fields if number(lap.get(key))}
            for lap in messages.get("lap_mesgs", [])]
    return {"input_source": "Garmin FIT", "measurement_kind": "device_recorded",
            "records": records, "laps": laps,
            "units": {"bpm": "beats/min", "speed_m_s": "m/s", "distance_m": "m",
                      "total_distance": "m", "total_timer_time": "s", "total_elapsed_time": "s",
                      "avg_heart_rate": "beats/min", "max_heart_rate": "beats/min",
                      "total_ascent": "m", "total_descent": "m"}}


def heart_rate_analysis(records, zone_starts, max_gap_s=10):
    """Time-weight valid HR intervals; drift also requires positive speed."""
    zone_starts = list(zone_starts)
    if (any(not number(x) or x <= 0 for x in zone_starts)
            or zone_starts != sorted(set(zone_starts))
            or not number(max_gap_s) or not 1 <= max_gap_s <= 60):
        raise ValueError("Use ascending positive zone boundaries and a gap limit of 1–60 seconds.")
    times = [utc(row["timestamp"]) for row in records]
    if any(a >= b for a, b in zip(times, times[1:])):
        raise ValueError("Samples must have unique timestamps in increasing order.")
    zones = [0.0] * (len(zone_starts) + 1)
    halves = [[0.0, 0.0, 0.0], [0.0, 0.0, 0.0]]
    elapsed = (times[-1] - times[0]).total_seconds() if times else 0
    midpoint = elapsed / 2
    for row, first, last in zip(records, times, times[1:]):
        duration = (last - first).total_seconds()
        bpm, speed = row.get("bpm"), row.get("speed_m_s")
        if duration > max_gap_s or not number(bpm) or bpm <= 0:
            continue
        zones[sum(bpm >= boundary for boundary in zone_starts)] += duration
        if not number(speed) or speed <= 0:
            continue
        start = (first - times[0]).total_seconds()
        early = max(0, min(duration, midpoint - start))
        for acc, covered in zip(halves, (early, duration - early)):
            acc[0] += covered
            acc[1] += speed * covered
            acc[2] += bpm * covered
    coverage = [half[0] for half in halves]
    drift = None
    if elapsed >= 1200 and all(seconds >= midpoint * 0.8 for seconds in coverage):
        early, late = (distance / heartbeats for _, distance, heartbeats in halves)
        drift = 100 * (1 - late / early)
    return {"measurement_kind": "calculated", "zone_lower_bounds_bpm": list(zone_starts),
            "seconds_by_zone": zones, "paired_seconds_by_half": coverage,
            "elapsed_seconds": elapsed, "heart_rate_drift_pct": drift}


def analyze_laps(workout):
    """Return recorded lap fields and calculated pace for each complete lap."""
    results = []
    for index, row in enumerate(workout["laps"], start=1):
        metres, seconds = row.get("total_distance"), row.get("total_timer_time")
        pace = (seconds * 1000 / metres
                if number(metres) and metres > 0 and number(seconds) and seconds > 0 else None)
        results.append({"lap": index, "recorded": row, "pace_seconds_per_km": pace})
    return {"input_source": workout["input_source"], "laps": results,
            "pace_kind": "calculated", "pace_time_basis": "FIT lap timer time"}


def compare_workouts(first, second):
    """Compare FIT lap totals without assuming absent values are zero."""
    result = {}
    for field in ("total_distance", "total_timer_time", "total_ascent", "total_descent"):
        values = []
        for workout in (first, second):
            laps = workout["laps"]
            values.append(sum(row[field] for row in laps)
                          if laps and all(number(row.get(field)) for row in laps) else None)
        left, right = values
        result[field] = {"first": left, "second": right,
                         "first_minus_second": left - right if None not in values else None}
    return {"measurement_kind": "calculated", "lap_totals": result}
