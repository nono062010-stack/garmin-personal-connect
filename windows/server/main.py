"""Private stdio entry point for the Garmin Personal Connect MCP tool."""
import argparse
import asyncio
import logging
import os

from mcp import types
from mcp.server import Server
from mcp.server.stdio import stdio_server

from client import ActivityQueryError, Client, GarminError, activity_page, activity_query
from credentials import CredentialError
from aggregation import summarize_activities
from metrics import DEMO, SOURCE, activity_details, activity_history, history, snapshot

TOOL_NAME = "list_activities"
PROPERTIES = {
    "start_date": {"type": "string", "format": "date", "description": "First Garmin calendar date."},
    "end_date": {"type": "string", "format": "date", "description": "Last Garmin calendar date."},
    "limit": {"type": "integer", "minimum": 1, "maximum": 50, "default": 20},
    "offset": {"type": "integer", "minimum": 0, "maximum": 10_000, "default": 0},
}
DATES = {key: PROPERTIES[key] for key in ("start_date", "end_date")}
EXTRA_TOOLS = {
    "get_health_history": (
        "Read dated sleep, HRV, daily wellness, or VO2 max records.",
        {**DATES, "kind": {"type": "string", "enum": ["sleep", "hrv", "daily", "vo2max"]}},
        ["kind", *DATES],
    ),
    "get_activity_details": (
        "Read location-free detail for a recorded activity. Demo ID is 1.",
        {"activity_id": {"type": "string", "pattern": "^[1-9][0-9]{0,18}$"},
         "include_workout": {"type": "boolean", "default": False}},
        ["activity_id"],
    ),
    "get_training_summary": (
        "Calculate weekly, monthly, or yearly totals; pace uses paired running duration and distance.",
        {**DATES, "grouping": {"type": "string", "enum": ["week", "month", "year"]}},
        [*DATES, "grouping"],
    ),
    "get_daily_snapshot": (
        "Read a compact daily summary of sleep, HRV, wellness and recent activity.",
        {"calendar_date": {"type": "string", "format": "date"},
         "detail": {"type": "string", "enum": ["compact", "expanded"], "default": "compact"}},
        ["calendar_date"],
    ),
}


def call_extra(name, arguments, provider):
    if name == "get_health_history":
        return history(provider, **arguments)
    if name == "get_activity_details":
        return activity_details(provider, **arguments)
    if name == "get_daily_snapshot":
        return snapshot(provider, detail=arguments.get("detail", "compact"),
                        calendar_date=arguments["calendar_date"])
    grouping = arguments["grouping"]
    if type(grouping) is not str or grouping not in ("week", "month", "year"):
        raise ActivityQueryError("Choose week, month, or year grouping.")
    records = activity_history(provider, arguments["start_date"], arguments["end_date"])
    return {"source": SOURCE if provider is not None else DEMO,
            **summarize_activities(records, grouping)}


def create_server(mode, client=None):
    server = Server("Garmin Personal Connect", version="0.4.0")
    expanded = mode in {"demo", "authorized-live"}
    live = mode in {"live", "authorized-live"}
    if live and client is None:
        client = Client()

    @server.list_tools()
    async def list_tools():
        tools = [types.Tool(
            name=TOOL_NAME,
            description="Read one page of Garmin activity summaries by ISO calendar date. "
                        "Use the returned next_offset for another page.",
            inputSchema={
                "type": "object", "properties": PROPERTIES,
                "required": ["start_date", "end_date"], "additionalProperties": False,
            },
            annotations=types.ToolAnnotations(
                readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True,
            ),
        )]
        if expanded:
            tools.extend(types.Tool(
                name=name,
                description=description + (" Synthetic demo data only." if not live else ""),
                inputSchema={"type": "object", "properties": properties,
                             "required": required, "additionalProperties": False},
                annotations=types.ToolAnnotations(readOnlyHint=True, destructiveHint=False,
                                                  idempotentHint=True, openWorldHint=live),
            ) for name, (description, properties, required) in EXTRA_TOOLS.items())
        return tools

    # Validate explicitly so errors cannot echo input values into the MCP response.
    @server.call_tool(validate_input=False)
    async def call_tool(name, arguments):
        try:
            if expanded and name in EXTRA_TOOLS:
                _, properties, required = EXTRA_TOOLS[name]
                if set(arguments) - properties.keys() or not set(required) <= arguments.keys():
                    raise ActivityQueryError("Provide the parameters listed in this tool's schema.")
                return await asyncio.to_thread(call_extra, name, arguments, client if live else None)
            if name != TOOL_NAME:
                raise ActivityQueryError("Unknown tool.")
            if set(arguments) - PROPERTIES.keys() or not {"start_date", "end_date"} <= arguments.keys():
                raise ActivityQueryError("Provide only start_date, end_date, and optional limit and offset.")
            if live:
                result = await asyncio.to_thread(client.activities, **arguments)
            else:
                query = activity_query(**arguments)
                if mode != "demo":
                    raise GarminError("Live Garmin access is disabled. Demo mode uses synthetic data.")
                rows = [] if query["start"] else [{
                    "startTimeLocal": query["startDate"] + " 09:00:00",
                    "activityType": {"typeKey": "walking"}, "distance": 2500, "duration": 1800,
                }]
                result = activity_page(rows, query, "Synthetic demo data")
            return result
        except (ActivityQueryError, GarminError, CredentialError) as error:
            message = str(error)
        except Exception:
            message = "The activity request failed."
        return types.CallToolResult(isError=True, content=[types.TextContent(type="text", text=message)])

    return server


async def serve(mode):
    server = create_server(mode)
    async with stdio_server() as (read_stream, write_stream):
        await server.run(read_stream, write_stream, server.create_initialization_options())


if __name__ == "__main__":
    os.environ.pop("CONTROL_PLANE_API_KEY", None)
    # The SDK can include untrusted input in protocol parsing diagnostics.
    logging.disable(logging.CRITICAL)
    parser = argparse.ArgumentParser(description=__doc__)
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--demo", dest="mode", action="store_const", const="demo")
    modes.add_argument("--live", dest="mode", action="store_const", const="live")
    modes.add_argument("--authorized-live", dest="mode", action="store_const", const="authorized-live")
    parser.add_argument("--confirm-live-permissions", action="store_true",
                        help="Attest account eligibility, required guardian permission, and terms permitting data sharing.")
    args = parser.parse_args()
    if args.mode == "authorized-live" and not args.confirm_live_permissions:
        parser.error("Complete the live eligibility and permissions checks before enabling V3 live access.")
    if args.confirm_live_permissions and args.mode != "authorized-live":
        parser.error("The permission confirmation applies only to V3 authorized live mode.")
    asyncio.run(serve(args.mode))
