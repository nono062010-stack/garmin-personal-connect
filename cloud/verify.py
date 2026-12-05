"""Exercise the local Worker, printing only synthetic test status."""
import asyncio
import json
import sys
from time import perf_counter

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

URL = "http://127.0.0.1:8787/mcp"
TOKEN = "Bearer synthetic-loopback-test-marker"
DAY = "2026-11-03"
DATES = {"start_date": DAY, "end_date": DAY}
CALLS = {
    "list_activities": {**DATES, "limit": 1},
    "get_activity_details": {"activity_id": "1"},
    "get_health_history": {**DATES, "kind": "daily"},
    "get_training_summary": {**DATES, "grouping": "week"},
    "get_daily_snapshot": {"calendar_date": DAY, "detail": "compact"},
}


async def verify_analysis(session):
    async def call(name, args):
        started = perf_counter()
        response = await session.call_tool(name, args)
        assert not response.isError, response.content
        data = response.structuredContent
        assert data["source"] == "Synthetic demo data"
        print(f"{name} analysis: {len(json.dumps(data).encode())} bytes, "
              f"{(perf_counter() - started) * 1000:.1f} ms HTTP wall time")
        return data

    data = await call("get_activity_details", {
        "activity_id": "1", "include_analysis": True, "compare_activity_id": "2",
        "sample_limit": 121})
    analysis = data["analysis"]
    assert analysis["provenance"]["input_source"] == "Synthetic FIT projection"
    assert len(analysis["heart_rate_samples"]) == 121
    assert analysis["heart_rate_analysis"]["seconds_by_zone"] == [0, 600, 600, 0]
    assert abs(analysis["heart_rate_analysis"]["heart_rate_drift_pct"] - 100 * (1 - 140 / 154)) < 1e-6
    assert abs(analysis["lap_analysis"]["laps"][0]["pace_seconds_per_km"] - 1000 / 3) < 1e-6
    assert analysis["comparison"]["lap_totals"]["total_distance"]["first_minus_second"] == 300
    first = (await call("get_activity_details", {
        "activity_id": "1", "include_analysis": True}))["analysis"]
    assert len(first["heart_rate_samples"]) == 30
    assert first["sample_page"]["next_offset"] == 30
    last = (await call("get_activity_details", {
        "activity_id": "1", "include_analysis": True, "sample_offset": 120}))["analysis"]
    assert last["heart_rate_samples"] == analysis["heart_rate_samples"][-1:]
    assert last["sample_page"]["next_offset"] is None
    compact = (await call("get_activity_details", {
        "activity_id": "1", "include_analysis": True, "sample_limit": 0}))["analysis"]
    assert compact["heart_rate_samples"] == []
    assert compact["heart_rate_analysis"] == analysis["heart_rate_analysis"]
    for kind, expected in {
        "vo2max": {"vo2max"}, "hrv": {"hrv"},
        "daily": {"stress", "body_battery"},
        "sleep": {"sleep_score", "sleep_duration", "deep_sleep", "rem_sleep", "light_sleep"},
    }.items():
        data = await call("get_health_history", {
            "start_date": "2026-11-01", "end_date": DAY, "kind": kind, "include_trend": True})
        assert set(data["trends"]) == expected
        assert all(v["observations"] == 3 and v["change"] > 0 and v["first"]["synthetic"]
                   for v in data["trends"].values())
    data = await call("get_daily_snapshot", {"calendar_date": DAY, "include_provider_comparison": True})
    distance, sleep = data["provider_comparison"]
    assert distance["conflict"] and len(distance["observations"]) == 2
    assert distance["preferred"]["value"] == 3600 and distance["preferred"]["unit"] == "m"
    assert sleep["preferred"]["source"] == "Fitness AI fixture"
    data = await call("get_training_summary", {**CALLS["get_training_summary"],
        "include_estimated_load": True,
        "compare_to": {"start_date": "2026-10-27", "end_date": "2026-10-27"}})
    assert data["comparison"]["provenance"]["output_kind"] == "calculated"
    load = data["estimated_session_load"]
    assert load["measurement_kind"] == "estimated" and load["days"][0]["load_au"] == 120
    rejected = await session.call_tool("get_activity_details", {
        "activity_id": "1", "compare_activity_id": "2"})
    assert rejected.isError
    single = await call("get_health_history", {
        "start_date": DAY, "end_date": DAY, "kind": "hrv", "include_trend": True})
    assert single["trends"]["hrv"]["change"] is None


async def main():
    async with httpx.AsyncClient(headers={"Authorization": TOKEN}, timeout=15) as client:
        repeats = int(sys.argv[1]) if len(sys.argv) == 2 else 1
        for headers in ({}, {"Authorization": "Bearer incorrect-test-marker"}) if repeats == 1 else ():
            async with httpx.AsyncClient() as unauthorized:
                response = await unauthorized.post(URL, headers=headers, json={
                    "jsonrpc": "2.0", "id": 1, "method": "tools/list",
                })
                assert response.status_code == 401, response.status_code
                assert response.headers["www-authenticate"] == "Bearer"
        async with streamable_http_client(URL, http_client=client) as (reader, writer, _):
            async with ClientSession(reader, writer) as session:
                await session.initialize()
                names = {tool.name for tool in (await session.list_tools()).tools}
                assert names == CALLS.keys(), names
                for name, args in CALLS.items():
                    for _ in range(repeats):
                        value = await session.call_tool(name, args)
                        assert not value.isError, (name, value.content)
                        assert value.structuredContent["source"] == "Synthetic demo data"
                    print(f"{name}: PASS ({repeats} calls)")
                if repeats == 1:
                    args = {**CALLS["get_training_summary"], "compare_to": {
                        "start_date": "2026-10-27", "end_date": "2026-10-27"}}
                    value = await session.call_tool("get_training_summary", args)
                    assert not value.isError, value.content
                    assert value.structuredContent["source"] == "Synthetic demo data"
                    comparison = value.structuredContent["comparison"]
                    assert comparison["current"]["period_start"] == DAY
                    assert comparison["reference"]["period_start"] == "2026-10-27"
                    assert comparison["current_minus_reference"] == {
                        "activity_count": 0, "distance_metres": 0.0,
                        "duration_seconds": 0.0, "running_pace_seconds_per_km": None}
                    assert comparison["percentage_change"]["distance_metres"] == 0.0
                    assert comparison["availability"]["running_pace_seconds_per_km"] == "missing_inputs"
                    assert comparison["provenance"]["input_kind"] == "synthetic_fixture"
                    assert comparison["provenance"]["output_kind"] == "calculated"
                    print("Optional training period comparison: PASS")
                    await verify_analysis(session)


if __name__ == "__main__":
    asyncio.run(main())
