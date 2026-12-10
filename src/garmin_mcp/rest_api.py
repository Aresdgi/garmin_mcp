"""Generic REST bridge and OpenAPI document over the registered MCP tools.

The REST endpoints reuse the same tools and the same token/scope layer as the
MCP doors: the middleware authenticates the request, records the door's access
scope on the ASGI scope and forwards REST requests here. Tool results that are
JSON text are returned parsed, so a REST client never has to unwrap the MCP
content envelope.
"""

from __future__ import annotations

import json
from collections.abc import Sequence
from typing import Any

from mcp.server.fastmcp import FastMCP
from mcp.types import TextContent, Tool as MCPTool
from pydantic import ValidationError
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.types import Receive, Scope, Send

from garmin_mcp.remote_access import (
    ACCESS_WRITE,
    TOOL_ACCESS,
    is_tool_allowed,
)

REST_TOOLS_PATH = "/api/tools"
OPENAPI_PATH = "/openapi.json"
OPENAPI_VERSION = "3.1.0"
BEARER_SCHEME = "bearerAuth"


def _error(error: str, status_code: int) -> JSONResponse:
    return JSONResponse({"error": error}, status_code=status_code)


def _parse_json_text(text: str) -> Any:
    """Return the parsed JSON value, or the text itself when it is not JSON."""
    try:
        return json.loads(text)
    except ValueError:
        return text


def parse_result(result: Any) -> Any:
    """Unwrap the MCP content blocks and parse JSON-text tool results.

    FastMCP returns ``(content_blocks, structured_content)`` for a tool whose
    return annotation gives it an output schema, and the bare content blocks
    otherwise, so both shapes are unwrapped here.
    """
    if isinstance(result, tuple):
        result = result[0]
    if isinstance(result, str):
        return _parse_json_text(result)
    if isinstance(result, dict):
        return result
    texts = [block.text for block in result if isinstance(block, TextContent)]
    if len(texts) == 1:
        return _parse_json_text(texts[0])
    return texts


def _tool_entry(tool: MCPTool) -> dict[str, Any]:
    return {
        "name": tool.name,
        "description": tool.description or "",
        "input_schema": tool.inputSchema,
        "access": TOOL_ACCESS.get(tool.name, ACCESS_WRITE),
    }


def openapi_document(tools: Sequence[MCPTool]) -> dict[str, Any]:
    """Build the OpenAPI 3.1 document for the tools in the caller's scope."""
    paths = {}
    for tool in tools:
        schema = tool.inputSchema
        paths[f"{REST_TOOLS_PATH}/{tool.name}"] = {
            "post": {
                "operationId": tool.name,
                "summary": tool.description or tool.name,
                "requestBody": {
                    "required": True,
                    "content": {"application/json": {"schema": schema}},
                },
                "responses": {
                    "200": {
                        "description": "Tool result",
                        "content": {
                            "application/json": {
                                "schema": {
                                    "type": "object",
                                    "properties": {"result": {}},
                                }
                            }
                        },
                    },
                    "401": {"description": "Missing or invalid token"},
                    "403": {"description": "Not allowed for the read-only scope"},
                    "404": {"description": "Unknown tool"},
                    "422": {"description": "Invalid body or arguments"},
                    "502": {"description": "The tool raised an error"},
                },
            }
        }

    return {
        "openapi": OPENAPI_VERSION,
        "info": {"title": "Garmin Connect REST API", "version": "1.0.0"},
        "components": {
            "securitySchemes": {
                BEARER_SCHEME: {"type": "http", "scheme": "bearer"},
            }
        },
        "security": [{BEARER_SCHEME: []}],
        "paths": paths,
    }


class RestApi:
    """ASGI app serving ``/api/tools``, ``/api/tools/{name}`` and ``/openapi.json``."""

    def __init__(self, app: FastMCP):
        self.app = app
        self._starlette = Starlette(
            routes=[
                Route(REST_TOOLS_PATH, self._list_tools, methods=["GET"]),
                Route(f"{REST_TOOLS_PATH}/{{name}}", self._call_tool, methods=["POST"]),
                Route(OPENAPI_PATH, self._openapi, methods=["GET"]),
            ]
        )

    def handles(self, path: str) -> bool:
        """Report whether the path belongs to the REST bridge."""
        return (
            path == OPENAPI_PATH
            or path == REST_TOOLS_PATH
            or path.startswith(f"{REST_TOOLS_PATH}/")
        )

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        await self._starlette(scope, receive, send)

    def _scope_of(self, request: Request) -> str:
        """Read the access scope the authenticating middleware recorded."""
        return request.state.garmin_access

    async def _visible_tools(self, scope: str) -> list[MCPTool]:
        return [
            tool
            for tool in await self.app.list_tools()
            if is_tool_allowed(tool.name, scope)
        ]

    async def _list_tools(self, request: Request) -> JSONResponse:
        tools = await self._visible_tools(self._scope_of(request))
        return JSONResponse([_tool_entry(tool) for tool in tools])

    async def _call_tool(self, request: Request) -> JSONResponse:
        name = request.path_params["name"]
        scope = self._scope_of(request)

        # FastMCP wraps argument-validation and execution failures in the same
        # ToolError, so the tool is looked up and its arguments validated
        # through its own argument model first: exactly the check the MCP door
        # performs, which keeps 422 and 502 apart.
        tool = self.app._tool_manager.get_tool(name)
        if tool is None:
            return _error("unknown tool", 404)
        if not is_tool_allowed(name, scope):
            return _error("forbidden", 403)

        body = await _json_object(request)
        if body is None:
            return JSONResponse(
                {
                    "error": "invalid arguments",
                    "detail": "request body must be a JSON object",
                },
                status_code=422,
            )
        try:
            tool.fn_metadata.arg_model.model_validate(
                tool.fn_metadata.pre_parse_json(body)
            )
        except ValidationError as exc:
            return JSONResponse(
                {
                    "error": "invalid arguments",
                    "detail": exc.errors(
                        include_url=False,
                        include_context=False,
                        include_input=False,
                    ),
                },
                status_code=422,
            )

        try:
            result = await self.app.call_tool(name, body)
        except Exception as exc:
            return JSONResponse(
                {"error": "garmin error", "detail": str(exc)}, status_code=502
            )
        return JSONResponse({"result": parse_result(result)})

    async def _openapi(self, request: Request) -> JSONResponse:
        tools = await self._visible_tools(self._scope_of(request))
        return JSONResponse(openapi_document(tools))


async def _json_object(request: Request) -> dict[str, Any] | None:
    """Read the JSON object body, or None when it is not one."""
    raw = await request.body()
    if not raw.strip():
        return None
    try:
        body = json.loads(raw)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return None
    return body if isinstance(body, dict) else None


def build_rest_app(app: FastMCP) -> RestApi:
    """Build the REST bridge for the tools registered on ``app``."""
    return RestApi(app)
