"""Read-only, fixed-origin transport for the Garmin Connect Personal API."""
import base64
import json
import math
import re
from datetime import date
from threading import Lock
from time import time
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

from credentials import load_garmin_key

BASE = "https://personal.connectapi.garmin.com"
TOKEN = "/personalapitoken-service/personal-api/personal-api-key/token"
ACTIVITIES = "/activitylist-service/activities/search/activities"
MAX_BODY = 4_000_000
DATE_PATTERN = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
EXPANSION_GET_PATHS = re.compile(
    rf"/(?:sleep-service/sleep/dailySleepSummariesByDate|usersummary-service/v2/dailysummaries"
    rf"|hrv-service/hrv/daily/{DATE_PATTERN}/{DATE_PATTERN}"
    rf"|metrics-service/metrics/maxmet/daily/{DATE_PATTERN}/{DATE_PATTERN}"
    r"|activity-service/activity/[1-9][0-9]{0,18}(?:/workouts)?)"
)
LOCAL_TIME_PATTERN = DATE_PATTERN + r"[ T][0-9]{2}:[0-9]{2}:[0-9]{2}(?:\.[0-9]{1,6})?"
METRICS = (
    "distance", "duration", "averageSpeed", "averageHR", "maxHR",
    "averageRunningCadenceInStepsPerMinute", "elevationGain",
)


class GarminError(RuntimeError):
    """A fixed message safe to return through MCP."""


class ActivityQueryError(ValueError):
    """A fixed validation message safe to return through MCP."""


class GarminHTTPError(GarminError):
    def __init__(self, status):
        self.status = status
        messages = {
            401: "Garmin rejected authentication. Check the local credential or Garmin key expiry.",
            403: "Garmin denied access. Check account eligibility and authorization.",
            429: "Garmin rate limited the request. Wait before trying again.",
        }
        super().__init__(messages.get(status, f"Garmin returned HTTP {status}."))


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def request(method, path, authorization, params=None):
    if (method, path) != ("POST", TOKEN) and not (
        method == "GET" and allowed_get(path)
    ):
        raise GarminError("The requested Garmin operation is unavailable.")
    token_exchange = path == TOKEN
    url = BASE + path + ("?" + urlencode(params) if params else "")
    headers = {"Authorization": authorization, "Accept": "*/*" if token_exchange else "application/json"}
    outbound = Request(url, method=method, headers=headers)
    try:
        # Use the OS TLS trust store and disallow environment proxies and redirects.
        with build_opener(ProxyHandler({}), NoRedirect()).open(outbound, timeout=20) as response:
            body = response.read(MAX_BODY + 1)
        if len(body) > MAX_BODY:
            raise GarminError("Garmin returned a response above the size limit.")
        if token_exchange:
            return body.decode("ascii").strip()
        return json.loads(body) if body else []
    except HTTPError as error:
        error.close()
        raise GarminHTTPError(error.code) from None
    except (OSError, ValueError):
        raise GarminError("Garmin could not be reached or returned invalid data.") from None


def allowed_get(path):
    return path == ACTIVITIES or EXPANSION_GET_PATHS.fullmatch(path) is not None


def expiration(token, now):
    """Use Garmin's JWT expiry as a cache hint. Garmin validates the bearer token."""
    try:
        if not isinstance(token, str) or not re.fullmatch(
            r"[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+", token
        ):
            raise ValueError
        encoded = token.split(".")[1]
        payload = json.loads(base64.urlsafe_b64decode(encoded + "=" * (-len(encoded) % 4)))
        expires = payload["exp"]
        if type(expires) not in (int, float) or not now < expires < math.inf:
            raise ValueError
        return min(expires, now + 86_400)
    except (KeyError, TypeError, ValueError, OverflowError):
        raise GarminError("Garmin returned an invalid or expired access token.") from None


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


class Client:
    def __init__(self, transport=request, key_provider=load_garmin_key, clock=time):
        self.transport = transport
        self.key_provider = key_provider
        self.clock = clock
        self._token = None
        self._expires = 0
        self._lock = Lock()

    def _auth(self, rejected=None):
        with self._lock:
            now = self.clock()
            if rejected is not None and rejected == self._token:
                self._token, self._expires = None, 0
            if self._token is None or now + 30 >= self._expires:
                key = self.key_provider()
                token = self.transport("POST", TOKEN, "ApiKey " + key)
                self._expires = expiration(token, self.clock())
                self._token = token
            return self._token

    def activities(self, start_date, end_date, limit=20, offset=0):
        query = activity_query(start_date, end_date, limit, offset)
        return activity_page(self.read(ACTIVITIES, query), query, "Garmin Connect Personal API")

    def read(self, path, query=None):
        if not allowed_get(path):
            raise GarminError("The requested Garmin operation is unavailable.")
        token = self._auth()
        try:
            return self.transport("GET", path, "Bearer " + token, query)
        except GarminHTTPError as error:
            if error.status != 401:
                raise
            token = self._auth(rejected=token)
            return self.transport("GET", path, "Bearer " + token, query)
