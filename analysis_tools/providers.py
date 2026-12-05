"""Portable normalization for explicitly selected, already authorized records."""
from dataclasses import dataclass
from datetime import datetime
from math import isclose
from typing import Iterable, Mapping, Protocol

if __package__:
    from .activity import number, utc
else:
    from activity import number, utc

UNITS = {
    "distance": {"m": 1, "km": 1000},
    "duration": {"s": 1, "min": 60, "h": 3600},
    "heart_rate": {"bpm": 1},
    "hrv": {"ms": 1, "s": 1000},
    "vo2max": {"mL/kg/min": 1},
    "sleep_duration": {"s": 1, "min": 60, "h": 3600},
    "deep_sleep": {"s": 1, "min": 60, "h": 3600},
    "rem_sleep": {"s": 1, "min": 60, "h": 3600},
    "light_sleep": {"s": 1, "min": 60, "h": 3600},
    "sleep_score": {"points": 1},
    "stress": {"points": 1},
    "body_battery": {"points": 1},
    "session_rpe": {"0–10": 1},
}


@dataclass(frozen=True)
class Measurement:
    subject: str
    event_id: str
    metric: str
    time: datetime
    value: float
    unit: str
    source: str
    method: str
    synthetic: bool


class Provider(Protocol):
    def records(self) -> Iterable[Measurement]: ...


def normalize(subject: str, event_id: str, fields: Mapping, *, source: str,
              synthetic: bool) -> Measurement:
    metric, unit, value = fields["metric"], fields["unit"], fields["value"]
    method = fields["method"]
    if (not subject or not event_id or not source or metric not in UNITS
            or unit not in UNITS[metric] or not number(value) or value < 0
            or method not in {"recorded", "vendor_calculated", "estimated"}
            or type(synthetic) is not bool):
        raise ValueError("Unknown measurement, unit or provenance.")
    factors = UNITS[metric]
    canonical = value * factors[unit]
    if not number(canonical):
        raise ValueError("Normalized measurement is outside the supported range.")
    return Measurement(subject, event_id, metric, utc(fields["time"]), canonical,
                       next(iter(factors)), source, method, synthetic)


def reconcile(providers: Iterable[Provider]):
    """Reconcile only explicitly matched IDs. Keep disagreements and provenance."""
    groups = {}
    for provider in providers:
        for record in provider.records():
            key = (record.synthetic, record.subject, record.event_id, record.metric, record.time)
            group = groups.setdefault(key, [])
            if record not in group:
                group.append(record)
    rank = {"recorded": 0, "vendor_calculated": 1, "estimated": 2}
    result = []
    for group in groups.values():
        group.sort(key=lambda row: (rank[row.method], row.source))
        preferred = group[0]
        result.append({"preferred": preferred, "observations": group,
                       "conflict": any(not isclose(row.value, preferred.value, abs_tol=1e-6)
                                       for row in group[1:])})
    return result


def historical_trend(records):
    """Give observed change and coverage for one subject, metric and source."""
    records = sorted(set(records), key=lambda row: row.time)
    series = {(r.subject, r.metric, r.unit, r.synthetic, r.source, r.method) for r in records}
    if len(series) > 1 or len({r.time for r in records}) != len(records):
        raise ValueError("Use one consistent measurement series with unique timestamps.")
    return {"measurement_kind": "calculated", "observations": len(records),
            "change": records[-1].value - records[0].value if len(records) >= 2 else None,
            "min": min((r.value for r in records), default=None),
            "max": max((r.value for r in records), default=None),
            "first": records[0] if records else None, "last": records[-1] if records else None}


def session_load(duration, exertion):
    """Session-RPE estimate requires recorded duration and explicitly logged RPE."""
    if (duration.metric != "duration" or exertion.metric != "session_rpe"
            or (duration.subject, duration.event_id, duration.synthetic)
            != (exertion.subject, exertion.event_id, exertion.synthetic)
            or duration.method != "recorded" or exertion.method != "recorded"
            or not 0 <= exertion.value <= 10):
        raise ValueError("Use matching recorded duration and RPE (0–10).")
    return {"measurement_kind": "estimated", "method": "recorded minutes × logged session RPE",
            "load_au": duration.value / 60 * exertion.value,
            "input_sources": [duration.source, exertion.source]}


def historical_load(sessions):
    """Summarize complete input pairs by UTC date, without inventing missed days."""
    daily = {}
    seen = set()
    series = set()
    for duration, exertion in sessions:
        load = session_load(duration, exertion)
        series.add((duration.subject, duration.synthetic))
        if duration.event_id in seen or len(series) > 1:
            raise ValueError("Use one subject and unique sessions in the same data mode.")
        seen.add(duration.event_id)
        day = duration.time.date().isoformat()
        group = daily.setdefault(day, {"load_au": 0, "sessions": 0, "input_sources": set()})
        group["load_au"] += load["load_au"]
        group["sessions"] += 1
        group["input_sources"].update(load["input_sources"])
    return {"measurement_kind": "estimated", "time_basis": "UTC date of recorded session",
            "days": [{"date": day, **group, "input_sources": sorted(group["input_sources"])}
                     for day, group in sorted(daily.items())]}
