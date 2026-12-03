import base64
import io
import json
import unittest
from concurrent.futures import ThreadPoolExecutor
from unittest.mock import MagicMock, Mock, patch
from urllib.error import HTTPError, URLError

from client import ACTIVITIES, BASE, MAX_BODY, TOKEN, Client, GarminError, GarminHTTPError, request
from credentials import CredentialError

START, END = "2026-11-01", "2026-11-20"
NOW = 1_700_000_000
DUMMY_KEY = "synthetic-test-value"


def jwt(exp):
    body = base64.urlsafe_b64encode(json.dumps({"exp": exp}).encode()).decode().rstrip("=")
    return f"e30.{body}.test"


def sample():
    return {
        "activityType": {"typeKey": "trail_running", "typeId": 99},
        "startTimeLocal": "2026-11-10 12:34:56",
        "distance": 5000.2, "duration": 1800, "averageSpeed": 2.78,
        "averageHR": 132, "maxHR": 145, "averageRunningCadenceInStepsPerMinute": 160,
        "elevationGain": 40,
        "activityName": "private name", "activityId": 123, "startLatitude": 45,
        "startLongitude": 67, "description": "private description", "ownerId": 99,
    }


class ClientTests(unittest.TestCase):
    def setUp(self):
        self.now = NOW
        self.read = Mock(return_value=[sample()])
        self.exchange = Mock(return_value=jwt(NOW + 120))
        self.provider = Mock(return_value=DUMMY_KEY)

        def transport(method, path, authorization, params=None):
            if (method, path) == ("POST", TOKEN):
                return self.exchange(authorization)
            self.assertEqual((method, path), ("GET", ACTIVITIES))
            return self.read(authorization, params)

        self.client = Client(transport, self.provider, lambda: self.now)

    def test_confirmed_contract_and_data_minimization(self):
        page = self.client.activities(START, END, 1, 4)
        self.exchange.assert_called_once_with("ApiKey " + DUMMY_KEY)
        self.read.assert_called_once_with(
            "Bearer " + self.exchange.return_value,
            {"startDate": START, "endDate": END, "limit": 1, "start": 4},
        )
        self.assertEqual(page["activities"], [{
            "activityType": "trail_running", "startTimeLocal": "2026-11-10 12:34:56",
            "distance": 5000.2, "duration": 1800, "averageSpeed": 2.78, "averageHR": 132,
            "maxHR": 145, "averageRunningCadenceInStepsPerMinute": 160, "elevationGain": 40,
        }])
        self.assertEqual(page["next_offset"], 5)

    def test_empty_and_bounded_pages(self):
        self.read.return_value = []
        self.assertEqual(self.client.activities(START, START)["activities"], [])
        self.read.return_value = [sample()] * 4
        page = self.client.activities(START, END, 2, 10_000)
        self.assertEqual(len(page["activities"]), 2)
        self.assertIsNone(page["next_offset"])

    def test_reject_invalid_inputs_before_auth(self):
        for args in [
            ("20261101", END), ("2026-W45-1", END), (None, END), ("2026-11-31", END),
            (END, START), ("2020-01-01", END), (START, END, 0), (START, END, 51),
            (START, END, True), (START, END, 1.0), (START, END, 1, -1), (START, END, 1, 10001),
        ]:
            with self.subTest(args=args), self.assertRaises(ValueError):
                self.client.activities(*args)
        self.provider.assert_not_called()
        self.read.assert_not_called()

    def test_missing_credential_prevents_network(self):
        self.provider.side_effect = CredentialError("The required key is missing.")
        with self.assertRaises(CredentialError):
            self.client.activities(START, END)
        self.exchange.assert_not_called()
        self.read.assert_not_called()

    def test_concurrent_reads_use_one_exchange(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            pages = list(pool.map(lambda _: self.client.activities(START, END), range(16)))
        self.assertEqual(len(pages), 16)
        self.exchange.assert_called_once()
        self.assertEqual(self.read.call_count, 16)

    def test_token_reused_and_renewed_from_jwt_exp(self):
        self.exchange.side_effect = [jwt(NOW + 100), jwt(NOW + 1000)]
        self.client.activities(START, END)
        self.now += 60
        self.client.activities(START, END)
        self.exchange.assert_called_once()
        self.now += 15
        self.client.activities(START, END)
        self.assertEqual(self.exchange.call_count, 2)

    def test_jwt_cache_is_capped_at_24_hours(self):
        self.exchange.return_value = jwt(NOW + 300_000)
        self.client.activities(START, END)
        self.now += 86_400
        self.client.activities(START, END)
        self.assertEqual(self.exchange.call_count, 2)

    def test_invalid_expiry_and_token_are_sanitized(self):
        for token in (DUMMY_KEY, {}, "x.7.x", jwt(NOW), jwt(True), jwt(float("inf"))):
            self.exchange.return_value = token
            with self.subTest(kind=type(token)), self.assertRaisesRegex(GarminError, "invalid or expired"):
                self.client.activities(START, END)
        self.read.assert_not_called()

    def test_401_refreshes_once(self):
        self.read.side_effect = [GarminHTTPError(401), GarminHTTPError(401)]
        with self.assertRaisesRegex(GarminError, "rejected authentication"):
            self.client.activities(START, END)
        self.assertEqual(self.exchange.call_count, 2)
        self.assertEqual(self.read.call_count, 2)

    def test_401_refresh_can_recover(self):
        self.exchange.side_effect = [jwt(NOW + 60), jwt(NOW + 120)]
        self.read.side_effect = [GarminHTTPError(401), [sample()]]
        self.assertTrue(self.client.activities(START, END)["activities"])
        bearers = [call.args[0] for call in self.read.call_args_list]
        self.assertEqual(bearers, ["Bearer " + jwt(NOW + 60), "Bearer " + jwt(NOW + 120)])

    def test_forbidden_or_throttled_without_retry(self):
        for status in (403, 429, 500):
            with self.subTest(status=status):
                self.read.reset_mock(side_effect=True)
                self.read.side_effect = GarminHTTPError(status)
                with self.assertRaises(GarminHTTPError):
                    self.client.activities(START, END)
                self.read.assert_called_once()
        self.exchange.assert_called_once()

    def test_bad_schema_and_untrusted_fields(self):
        for result in (None, {"message": DUMMY_KEY}, [DUMMY_KEY]):
            self.read.return_value = result
            with self.assertRaisesRegex(GarminError, "unexpected activity response"):
                self.client.activities(START, END)
        self.read.return_value = [{
            "distance": False, "duration": float("nan"), "averageSpeed": float("inf"),
            "averageHR": DUMMY_KEY, "startTimeLocal": DUMMY_KEY, "activityType": "arbitrary text",
        }]
        self.assertEqual(self.client.activities(START, END)["activities"], [{}])


class TransportTests(unittest.TestCase):
    def setUp(self):
        opener = patch("client.build_opener").start()
        self.addCleanup(patch.stopall)
        self.open = opener.return_value.open
        self.response = MagicMock()
        self.open.return_value.__enter__.return_value = self.response
        self.opener = opener

    def test_token_is_ascii_text_with_correct_headers(self):
        self.response.read.return_value = (" " + jwt(NOW + 120) + "\n").encode()
        token = request("POST", TOKEN, "ApiKey " + DUMMY_KEY)
        self.assertEqual(token, jwt(NOW + 120))
        req = self.open.call_args.args[0]
        self.assertEqual((req.method, req.full_url), ("POST", BASE + TOKEN))
        self.assertEqual(req.get_header("Accept"), "*/*")
        self.assertIsNone(req.data)
        self.assertEqual(req.get_header("Authorization"), "ApiKey " + DUMMY_KEY)
        self.assertEqual(self.opener.call_args.args[0].proxies, {})
        self.assertIsNone(self.opener.call_args.args[1].redirect_request())

    def test_documented_activity_query_and_accept(self):
        self.response.read.return_value = b"[]"
        self.assertEqual(request("GET", ACTIVITIES, "Bearer test", {"start": 2}), [])
        req = self.open.call_args.args[0]
        self.assertEqual((req.method, req.full_url), ("GET", BASE + ACTIVITIES + "?start=2"))
        self.assertEqual(req.get_header("Accept"), "application/json")

    def test_disallow_other_operations_before_network(self):
        for method, path in (("PUT", ACTIVITIES), ("GET", TOKEN), ("POST", ACTIVITIES), ("GET", "/other")):
            with self.assertRaises(GarminError):
                request(method, path, DUMMY_KEY)
        self.open.assert_not_called()

    def test_error_and_redirect_bodies_are_never_disclosed(self):
        for status in (302, 401, 429):
            body = io.BytesIO(DUMMY_KEY.encode())
            self.open.side_effect = HTTPError(BASE, status, DUMMY_KEY, {}, body)
            with self.assertRaises(GarminHTTPError) as raised:
                request("GET", ACTIVITIES, DUMMY_KEY)
            self.assertEqual(raised.exception.status, status)
            self.assertNotIn(DUMMY_KEY, str(raised.exception))
            self.assertTrue(body.closed)
        self.open.side_effect = URLError(DUMMY_KEY)
        with self.assertRaisesRegex(GarminError, "could not be reached"):
            request("GET", ACTIVITIES, DUMMY_KEY)

    def test_size_and_malformed_json(self):
        self.response.read.return_value = b"x" * (MAX_BODY + 1)
        with self.assertRaisesRegex(GarminError, "above the size limit"):
            request("GET", ACTIVITIES, DUMMY_KEY)
        self.response.read.assert_called_once_with(MAX_BODY + 1)
        self.response.read.return_value = b"invalid"
        with self.assertRaisesRegex(GarminError, "invalid data"):
            request("GET", ACTIVITIES, DUMMY_KEY)
