"""Bounded projections from the documented Garmin Personal API."""
from datetime import date, timedelta
from math import isfinite
import re

from client import ActivityQueryError, GarminError, activity_query, summarize_activity

SOURCE = "Garmin Connect Personal API"
DEMO = "Synthetic demo data"
RANGE_PATHS = {
    "sleep": "/sleep-service/sleep/dailySleepSummariesByDate",
    "daily": "/usersummary-service/v2/dailysummaries",
    "hrv": "/hrv-service/hrv/daily/{start}/{end}",
    "vo2max": "/metrics-service/metrics/maxmet/daily/{start}/{end}",
}
DETAIL = "/activity-service/activity/{id}"
WORKOUTS = DETAIL + "/workouts"
UNITS = {
    "sleepTimeSeconds": "seconds", "sleep stages": "seconds", "sleep timestamps": "Unix milliseconds",
    "heart rate": "beats/min", "HRV": "milliseconds", "VO2 max": "mL/kg/min",
    "respiration": "breaths/min", "SpO2": "%", "distance and elevation": "meters",
    "duration": "seconds", "speed": "m/s", "power": "watts", "strideLength": "cm",
    "verticalOscillation": "cm", "groundContactTime": "milliseconds",
    "run cadence": "steps/min", "bike cadence": "rev/min", "swim cadence": "strokes/min",
}
SLEEP = """sleepTimeSeconds napTimeSeconds deepSleepSeconds lightSleepSeconds remSleepSeconds
awakeSleepSeconds awakeCount sleepStartTimestampGMT sleepEndTimestampGMT avgHeartRate avgSleepStress
averageSpO2Value lowestSpO2Value averageRespirationValue lowestRespirationValue highestRespirationValue"""
ACTIVITY = """distance duration movingDuration elapsedDuration elevationGain elevationLoss maxSpeed
averageSpeed averageMovingSpeed averageHR minHR maxHR averageRunCadence averageBikeCadence
averageSwimCadence maxSwimCadence averagePower maxPower normalizedPower strideLength groundContactTime
groundContactBalanceLeft verticalOscillation verticalRatio trainingEffect anaerobicTrainingEffect
activityTrainingLoad directWorkoutComplianceScore lactateThresholdSpeed lactateThresholdHeartRate
totalSets activeSets totalReps totalExerciseReps numberOfActiveLengths totalNumberOfStrokes
averageStrokes averageSWOLF minSWOLF poolLength noOfSplits"""
DAILY_GROUPS = {
    "heartRate": "minValue maxValue restingValue",
    "intensityMinutes": "moderate vigorous",
    "stress": "avgLevel maxLevel totalDurationInMillis",
    "bodyBattery": "minValue maxValue chargedValue drainedValue latestValue endOfDayValue",
    "respiration": "avgValue maxValue minValue latestValue",
    "pulseOx": "avgValue minValue latestValue",
}


def obj(value):
    return value if isinstance(value, dict) else {}


def rows(value):
    if not isinstance(value, list) or any(not isinstance(item, dict) for item in value):
        raise GarminError("Garmin returned an unexpected record collection.")
    return value


def numbers(value, names):
    value = obj(value)
    return {name: number for name in names.split() if
            (type(number := value.get(name)) is int and abs(number) < 10**15)
            or (type(number) is float and isfinite(number))}


def label(value):
    return value if isinstance(value, str) and re.fullmatch(r"[a-zA-Z0-9_ -]{1,64}", value) else None


def date_value(value):
    try:
        if type(value) is str and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", value):
            return date.fromisoformat(value)
    except ValueError:
        pass
    raise ActivityQueryError("Use a valid YYYY-MM-DD date.")


def day_label(value):
    try:
        return date_value(value).isoformat()
    except ActivityQueryError:
        return None


def health_row(kind, row):
    result = {"date": day_label(row.get("calendarDate"))}
    if kind == "sleep":
        result.update(numbers(row, SLEEP))
        result["sleepScore"] = numbers(obj(row.get("sleepScores")).get("overall"), "value").get("value")
    elif kind == "hrv":
        result.update(numbers(row, "weeklyAvg lastNightAvg lastNight5MinHigh"))
        result["baseline"] = numbers(row.get("baseline"), "lowUpper balancedLow balancedUpper markerValue")
        result["status"] = label(row.get("status"))
    else:
        for group, fields in DAILY_GROUPS.items():
            result[group] = numbers(row.get(group), fields)
        movement = obj(row.get("movement"))
        result["movement"] = {key: numbers(movement[key], "value distanceInMeters")
                              for key in ("steps", "floorsAscended", "floorsDescended") if key in movement}
    return {key: value for key, value in result.items() if value is not None and value != {}}


def project_history(kind, payload):
    if kind in {"daily", "hrv"}:
        payload = obj(payload).get("data" if kind == "daily" else "hrvSummaries")
    for row in rows(payload):
        if kind != "vo2max":
            record = health_row(kind, row)
            if record.get("date"):
                yield record
            continue
        for sport in ("generic", "cycling", "rowing"):
            metric = obj(row.get(sport))
            day = day_label(metric.get("calendarDate"))
            values = numbers(metric, "vo2MaxPreciseValue vo2MaxValue")
            if day and values:
                yield {"date": day, "garmin_bucket": sport, **values}


def demo_activity(day):
    return {"startTimeLocal": day + " 09:00:00", "activityType": {"typeKey": "walking"},
            "distance": 2500, "duration": 1800}


def history(client, kind, start_date, end_date):
    if type(kind) is not str or kind not in RANGE_PATHS:
        raise ActivityQueryError("Choose sleep, hrv, daily, or vo2max.")
    start, end = date_value(start_date), date_value(end_date)
    if not 0 <= (end - start).days < 90:
        raise ActivityQueryError("Choose an ordered range of up to 90 calendar days.")
    if client is None:
        sample = {"date": start_date}
        sample.update({
            "sleep": {"sleepTimeSeconds": 28800, "sleepScore": 82},
            "hrv": {"lastNightAvg": 50, "weeklyAvg": 51},
            "daily": {"movement": {"steps": {"value": 6000}}, "heartRate": {"restingValue": 60}},
            "vo2max": {"garmin_bucket": "generic", "vo2MaxValue": 45},
        }[kind])
        return {"source": DEMO, "metric": kind, "records": [sample], "units": UNITS}
    records = []
    while start <= end:
        chunk_end = min(end, start + timedelta(days=min(29, (end - start).days)))
        first, last = start.isoformat(), chunk_end.isoformat()
        route = RANGE_PATHS[kind]
        params = {"startDate": first, "endDate": last} if kind in {"sleep", "daily"} else None
        payload = client.read(route.format(start=first, end=last), params)
        records.extend(row for row in project_history(kind, payload) if first <= row["date"] <= last)
        if len(records) > 270:
            raise GarminError("Garmin returned too many historical records.")
        if chunk_end == end:
            break
        start = chunk_end + timedelta(days=1)
    return {"source": SOURCE, "metric": kind, "records": records, "units": UNITS}


def activity_details(client, activity_id, include_workout=False):
    if type(activity_id) is not str or not re.fullmatch(r"[1-9][0-9]{0,18}", activity_id) or int(activity_id) > 2**63 - 1:
        raise ActivityQueryError("Use a positive Garmin activity ID as a decimal string.")
    if type(include_workout) is not bool:
        raise ActivityQueryError("include_workout must be a boolean.")
    result = {"source": SOURCE if client else DEMO, "activity_id": activity_id, "units": UNITS}
    if client is None:
        result["summary"] = {"distance": 2500, "duration": 1800} if activity_id == "1" else {}
        result["status"] = "available" if result["summary"] else "no_demo_record"
        if include_workout:
            result["recorded_workouts"] = []
        return result
    raw = client.read(DETAIL.format(id=activity_id))
    if not isinstance(raw, dict):
        raise GarminError("Garmin returned an unexpected activity detail.")
    summary = obj(raw.get("summaryDTO"))
    result["summary"] = numbers(summary, ACTIVITY)
    result["summary"].update(summarize_activity({
        "startTimeLocal": summary.get("startTimeLocal"),
        "activityType": raw.get("activityTypeDTO"),
    }))
    pool_unit = label(obj(summary.get("unitOfPoolLength")).get("unitKey"))
    if pool_unit and "poolLength" in result["summary"]:
        result["summary"]["poolLengthUnit"] = pool_unit
    elif "poolLength" in result["summary"]:
        del result["summary"]["poolLength"]
    splits = rows(raw.get("splitSummaries") or [])
    result["split_summaries"] = [numbers(item, ACTIVITY) for item in splits[:20]]
    result["splits_truncated"] = len(splits) > 20
    if include_workout:
        workouts = rows(client.read(WORKOUTS.format(id=activity_id)))
        result["recorded_workouts"] = [{
            "sport": label(workout.get("sport")),
            "steps": [{
                **numbers(step, "stepIndex durationValue targetValue targetValueLow targetValueHigh exerciseWeightValue"),
                **{key: label(step[key]) for key in
                   ("intensity", "durationType", "targetType", "exerciseCategory", "exerciseName", "weightDisplayUnit")
                   if key in step and label(step[key]) is not None},
            } for step in rows(workout.get("steps") or [])[:30]],
        } for workout in workouts[:3]]
        result["workouts_truncated"] = len(workouts) > 3 or any(len(w.get("steps") or []) > 30 for w in workouts[:3])
    return result


def activity_history(client, start_date, end_date):
    first, last = date_value(start_date), date_value(end_date)
    if not 0 <= (last - first).days < 366:
        raise ActivityQueryError("Choose an ordered range of up to 366 calendar days.")
    if client is None:
        return [summarize_activity(demo_activity(start_date))]
    output, seen = [], set()
    for offset in range(0, 1000, 50):
        query = activity_query(start_date, end_date, 50, offset)
        batch = rows(client.read("/activitylist-service/activities/search/activities", query))
        for record in batch:
            identifier = record.get("activityId")
            if type(identifier) is not int or identifier <= 0:
                raise GarminError("An activity ID was missing, so the summary could not be deduplicated.")
            if identifier not in seen:
                seen.add(identifier)
                output.append(summarize_activity(record))
        if len(batch) < 50:
            return output
    raise GarminError("Activity history reached the page limit. Use a narrower date range.")


def snapshot(client, calendar_date, detail):
    day = date_value(calendar_date)
    if type(detail) is not str or detail not in {"compact", "expanded"}:
        raise ActivityQueryError("Choose compact or expanded detail.")
    if day.toordinal() < 8:
        raise ActivityQueryError("Choose a date with at least seven preceding days.")
    latest = client.activities((day - timedelta(days=6)).isoformat(), calendar_date, 1)["activities"] if client else [
        summarize_activity(demo_activity(calendar_date))]
    kinds = ("sleep", "daily", "hrv") if detail == "compact" else ("sleep", "daily", "hrv", "vo2max")
    result = {"source": SOURCE if client else DEMO, "date": calendar_date, "date_basis": "Garmin calendar date",
              "latest_activity_in_7_day_window": latest[0] if latest else None,
              "unavailable_from_api": ["coach_calendar", "active_coach_plan", "training_readiness",
                                       "training_status", "recovery_time", "acute_load", "training_load_focus"]}
    result["metrics"] = {kind: history(client, kind, calendar_date, calendar_date)["records"] for kind in kinds}
    result["missing_metrics"] = [kind for kind, items in result["metrics"].items() if not items]
    result["units"] = UNITS
    return result
