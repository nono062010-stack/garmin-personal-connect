"""Exercise the local Worker, printing only synthetic test status."""
import asyncio
import sys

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


if __name__ == "__main__":
    asyncio.run(main())
