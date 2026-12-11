"""Local-only, stateless JSON Streamable HTTP adapter for V3 demo functions."""
import json
from datetime import date, timedelta
from metrics import history
from oauth_resource import METADATA, SCOPE, authorized, configuration

from workers import Response, WorkerEntrypoint
from client import ActivityQueryError, activity_page, activity_query
from demo_tools import EXTRA_TOOLS, PROPERTIES, call_extra
from metrics import DEMO, demo_activity

class SyntheticSleepFixture:
    def read(self, _route, params):
        first = date.fromisoformat(params["startDate"])
        last = date.fromisoformat(params["endDate"])
        return [{
            "calendarDate": (first + timedelta(days=i)).isoformat(),
            **{key: 60 for key in (
                "sleepTimeSeconds", "napTimeSeconds", "deepSleepSeconds", "lightSleepSeconds",
                "remSleepSeconds", "awakeSleepSeconds", "awakeCount", "sleepStartTimestampGMT",
                "sleepEndTimestampGMT", "avgHeartRate", "avgSleepStress", "averageSpO2Value",
                "lowestSpO2Value", "averageRespirationValue", "lowestRespirationValue",
                "highestRespirationValue")},
            "sleepScores": {"overall": {"value": 83}},
        } for i in range((last-first).days + 1)]
VERSIONS = ("2025-03-26", "2025-06-18", "2025-11-25")
TOOLS = {**EXTRA_TOOLS, "list_activities": (
    "Read one synthetic activity summary page.", PROPERTIES, ["start_date", "end_date"])}


def reply(identifier, *, result=None, error=None):
    envelope = {"jsonrpc": "2.0", "id": identifier}
    envelope["result" if error is None else "error"] = result if error is None else error
    return Response(json.dumps(envelope, allow_nan=False, separators=(",", ":")),
                    headers={"content-type": "application/json", "cache-control": "no-store"})


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        from urllib.parse import urlsplit

        url = urlsplit(request.url)
        config = configuration(self.env)
        if config is None:
            return Response("", status=503)
        resource, issuer, _, _ = config
        if url.scheme != "https" or url.netloc != urlsplit(resource).netloc:
            return Response("", status=404)
        if url.path == METADATA and request.method == "GET":
            return Response(json.dumps({"resource": resource, "authorization_servers": [issuer],
                                        "scopes_supported": [SCOPE], "bearer_methods_supported": ["header"]}),
                            headers={"content-type": "application/json"})
        if url.path != "/mcp":
            return Response("", status=404)
        origin = request.headers.get("Origin")
        if origin is not None and origin != f"{url.scheme}://{url.netloc}":
            return Response("", status=403)
        auth = request.headers.get("Authorization") or ""
        if not await authorized(auth, config):
            return Response("", status=401, headers={"www-authenticate":
                f'Bearer resource_metadata="{resource.rsplit("/", 1)[0]}{METADATA}", scope="{SCOPE}"'})
        if request.method != "POST":
            return Response("", status=405, headers={"allow": "POST"})
        protocol = request.headers.get("MCP-Protocol-Version")
        if protocol is not None and protocol not in VERSIONS:
            return Response("", status=400)
        accept = request.headers.get("Accept") or ""
        if any(media not in accept for media in ("application/json", "text/event-stream")):
            return Response("", status=406)
        body = await request.text()
        if len(body) > 65536:
            return Response("", status=413)
        try:
            message = json.loads(body)
        except ValueError:
            return reply(None, error={"code": -32700, "message": "Parse error"})
        if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
            return reply(None, error={"code": -32600, "message": "Invalid request"})

        method, identifier = message["method"], message.get("id")
        if "id" not in message:
            return Response(None, status=202)
        params = message.get("params", {})
        if not isinstance(params, dict):
            return reply(identifier, error={"code": -32602, "message": "Invalid params"})
        if method == "initialize":
            requested = params.get("protocolVersion")
            return reply(identifier, result={
                "protocolVersion": requested if requested in VERSIONS else VERSIONS[-1],
                "serverInfo": {"name": "Garmin V3 synthetic Worker", "version": "0.0.1"},
                "capabilities": {"tools": {}},
            })
        if method == "ping":
            return reply(identifier, result={})
        if method == "tools/list":
            return reply(identifier, result={"tools": [
                {"name": name, "description": description,
                 "inputSchema": {"type": "object", "properties": properties,
                                 "required": required, "additionalProperties": False},
                 "annotations": {"readOnlyHint": True, "destructiveHint": False, "openWorldHint": False}}
                for name, (description, properties, required) in TOOLS.items()
            ]})
        if method != "tools/call":
            return reply(identifier, error={"code": -32601, "message": "Method not found"})
        try:
            name = params.get("name")
            arguments = params.get("arguments", {})
            if not isinstance(name, str) or name not in TOOLS or not isinstance(arguments, dict):
                raise ActivityQueryError("Invalid tool or arguments.")
            _, properties, required = TOOLS[name]
            if set(arguments) - properties.keys() or not set(required) <= arguments.keys():
                raise ActivityQueryError("Invalid tool arguments.")
            if name == "list_activities":
                query = activity_query(**arguments)
                rows = [] if query["start"] else [demo_activity(query["startDate"])]
                result = activity_page(rows, query, DEMO)
            elif (name == "get_health_history" and arguments.get("kind") == "sleep"
                  and arguments.get("include_trend", False) is False):
                result = history(SyntheticSleepFixture(), **{key: arguments[key]
                                 for key in ("kind", "start_date", "end_date")})
                result["source"] = DEMO
            else:
                result = call_extra(name, arguments, None)
            return reply(identifier, result={"structuredContent": result,
                                             "content": [{"type": "text", "text": json.dumps(result, allow_nan=False, separators=(",", ":"))}]})
        except ActivityQueryError as error:
            return reply(identifier, result={"isError": True,
                                             "content": [{"type": "text", "text": str(error)}]})
