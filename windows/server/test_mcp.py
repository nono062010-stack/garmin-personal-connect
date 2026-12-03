import sys
import subprocess
import unittest
from pathlib import Path

from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.shared.memory import create_connected_server_and_client_session

from client import ACTIVITIES, TOKEN, Client
from main import create_server
from test_client import NOW, jwt, sample

ENTRY = Path(__file__).with_name("main.py").resolve()
DATES = {"start_date": "2026-11-01", "end_date": "2026-11-03"}


class MCPTests(unittest.IsolatedAsyncioTestCase):
    async def test_authorized_live_wires_all_five_tools_without_external_data(self):
        day = DATES["end_date"]
        paths = []

        def transport(method, path, auth, params=None):
            paths.append((method, path))
            if path == TOKEN:
                return jwt(NOW + 3600)
            if path == ACTIVITIES:
                return [{"activityId": 12, **sample()}]
            if path == "/activity-service/activity/12":
                return {"summaryDTO": {"distance": 1200, "startLatitude": 44}}
            if path.endswith("dailySleepSummariesByDate"):
                return [{"calendarDate": day, "sleepTimeSeconds": 24000}]
            if path.endswith("v2/dailysummaries"):
                return {"data": [{"calendarDate": day, "heartRate": {"restingValue": 61}}]}
            if path.startswith("/hrv-service/hrv/daily/"):
                return {"hrvSummaries": [{"calendarDate": day, "lastNightAvg": 52}]}
            raise AssertionError("Unexpected fixture route")

        client = Client(transport, lambda: "synthetic-local-key", lambda: NOW)
        async with create_connected_server_and_client_session(
            create_server("authorized-live", client)
        ) as session:
            tools = (await session.list_tools()).tools
            self.assertEqual(len(tools), 5)
            self.assertTrue(all(tool.annotations.readOnlyHint for tool in tools))
            for name, args in (
                ("list_activities", DATES),
                ("get_health_history", {**DATES, "kind": "sleep"}),
                ("get_activity_details", {"activity_id": "12"}),
                ("get_training_summary", {"start_date": "2026-11-01",
                                          "end_date": "2026-11-20", "grouping": "month"}),
                ("get_daily_snapshot", {"calendar_date": day}),
            ):
                response = await session.call_tool(name, args)
                self.assertFalse(response.isError, response.content)
                self.assertEqual(response.structuredContent["source"], "Garmin Connect Personal API")
                self.assertNotIn("startLatitude", response.model_dump_json())
        self.assertEqual(paths.count(("POST", TOKEN)), 1)
        self.assertTrue(all(method == "GET" or path == TOKEN for method, path in paths))

    def test_expanded_live_requires_permission_attestation(self):
        result = subprocess.run([sys.executable, str(ENTRY), "--authorized-live"],
                                capture_output=True, text=True, timeout=15)
        self.assertEqual(result.returncode, 2)
        self.assertIn("Complete the live eligibility", result.stderr)

    async def test_live_wiring_with_mock_garmin_and_sanitized_errors(self):
        token = jwt(NOW + 3600)
        calls = []

        def transport(method, path, auth, params=None):
            calls.append((method, path, auth))
            if path == TOKEN:
                return token
            if params["start"] == 1:
                raise ValueError("synthetic-sensitive-provider-error")
            return [sample()]

        client = Client(transport, lambda: "synthetic-local-key", lambda: NOW)
        async with create_connected_server_and_client_session(create_server("live", client)) as session:
            page = await session.call_tool("list_activities", DATES)
            self.assertFalse(page.isError)
            self.assertEqual(page.structuredContent["activities"][0]["activityType"], "trail_running")
            self.assertNotIn("activityId", page.model_dump_json())
            self.assertNotIn(token, page.model_dump_json())
            error = await session.call_tool("list_activities", {**DATES, "offset": 1})
            self.assertTrue(error.isError)
            self.assertNotIn("synthetic-sensitive-provider-error", error.model_dump_json())
        self.assertEqual(calls, [
            ("POST", TOKEN, "ApiKey synthetic-local-key"),
            ("GET", ACTIVITIES, "Bearer " + token),
            ("GET", ACTIVITIES, "Bearer " + token),
        ])

    async def test_real_stdio_initialization_discovery_and_demo_call(self):
        async with stdio_client(StdioServerParameters(command=sys.executable, args=[str(ENTRY), "--demo"])) as streams:
            async with ClientSession(*streams) as session:
                initialization = await session.initialize()
                self.assertEqual(initialization.serverInfo.name, "Garmin Personal Connect")
                tools = (await session.list_tools()).tools
                self.assertEqual([tool.name for tool in tools], [
                    "list_activities", "get_health_history", "get_activity_details",
                    "get_training_summary", "get_daily_snapshot",
                ])
                self.assertTrue(all(tool.annotations.readOnlyHint for tool in tools))
                self.assertTrue(tools[0].annotations.readOnlyHint)
                self.assertFalse(tools[0].annotations.destructiveHint)
                self.assertFalse(tools[0].inputSchema["additionalProperties"])
                result = await session.call_tool("list_activities", DATES)
                self.assertFalse(result.isError)
                self.assertEqual(result.structuredContent["source"], "Synthetic demo data")
                self.assertEqual(result.structuredContent["activities"][0]["distance"], 2500)
                for name, args in (
                    ("get_health_history", {**DATES, "kind": "hrv"}),
                    ("get_activity_details", {"activity_id": "1", "include_workout": True}),
                    ("get_training_summary", {**DATES, "grouping": "year"}),
                    ("get_daily_snapshot", {"calendar_date": DATES["end_date"], "detail": "expanded"}),
                ):
                    response = await session.call_tool(name, args)
                    self.assertFalse(response.isError, response.content)
                    self.assertEqual(response.structuredContent["source"], "Synthetic demo data")
                empty = await session.call_tool("list_activities", {**DATES, "offset": 1})
                self.assertEqual(empty.structuredContent["activities"], [])
                for args in ({**DATES, "key": "synthetic-hidden-input"},
                             {**DATES, "start_date": "synthetic-hidden-input"}, {}):
                    error = await session.call_tool("list_activities", args)
                    self.assertTrue(error.isError)
                    self.assertNotIn("synthetic-hidden-input", error.model_dump_json())

    async def test_default_is_disabled(self):
        async with stdio_client(StdioServerParameters(command=sys.executable, args=[str(ENTRY)])) as streams:
            async with ClientSession(*streams) as session:
                await session.initialize()
                result = await session.call_tool("list_activities", DATES)
                self.assertTrue(result.isError)
                self.assertIn("disabled", result.content[0].text)
