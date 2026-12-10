"""Unit tests for the REST bridge and the OpenAPI document (S4/S5).

Everything goes through the public HTTP interface with fake tools, so no
Garmin login or network access is involved.
"""

import contextlib
import json

import pytest
from jsonschema import Draft202012Validator
from mcp.server.fastmcp import FastMCP
from starlette.testclient import TestClient

from garmin_mcp.remote_access import (
    SCOPE_READONLY,
    AccessSettings,
    build_remote_app,
)

SECRET_PATH = "/s3cret-token/mcp"
SECRET_PREFIX = "/s3cret-token"
FULL_TOKEN = "full-access-token"
READONLY_TOKEN = "read-only-token"
BOTH_TOKENS = AccessSettings(token=FULL_TOKEN, readonly_token=READONLY_TOKEN)
READ_NAMES = ["get_activities", "get_device_settings", "get_stats"]
WRITE_NAMES = ["add_weigh_in"]
ALL_NAMES = READ_NAMES + WRITE_NAMES


def _build_tool_app(path=SECRET_PATH):
    """A real FastMCP app with classified read/write fake tools."""
    app = FastMCP(
        "Garmin Connect REST under test",
        host="0.0.0.0",
        port=8000,
        streamable_http_path=path,
        json_response=True,
        stateless_http=True,
    )
    calls = []

    @app.tool()
    async def get_activities(start: int = 0, limit: int = 20) -> str:
        """Read-only fake tool returning JSON text."""
        calls.append(("get_activities", start, limit))
        return json.dumps({"start": start, "limit": limit})

    @app.tool()
    async def get_device_settings() -> str:
        """Read-only fake tool returning plain text."""
        calls.append(("get_device_settings",))
        return "device-ok"

    @app.tool()
    async def get_stats(date: str = "2026-01-01") -> str:
        """Read-only fake tool that fails like a Garmin call."""
        calls.append(("get_stats", date))
        raise RuntimeError("garmin is down")

    @app.tool()
    async def add_weigh_in(weight: float, date: str = "") -> str:
        """Write fake tool."""
        calls.append(("add_weigh_in", weight, date))
        return json.dumps({"weight": weight, "date": date})

    return app, calls


@contextlib.contextmanager
def _served(settings, path=SECRET_PATH):
    app, calls = _build_tool_app(path)
    with TestClient(
        build_remote_app(app, settings), base_url="http://127.0.0.1:8000"
    ) as client:
        yield client, calls


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def _api_key(token):
    return {"X-API-Key": token}


def _tool_names(response):
    assert response.status_code == 200, response.text
    return [entry["name"] for entry in response.json()]


class TestRestAuthentication:
    """S4/S1: REST uses the same tokens as the MCP doors."""

    @pytest.mark.parametrize(
        ("method", "path"),
        [
            ("get", "/api/tools"),
            ("post", "/api/tools/get_activities"),
            ("get", "/openapi.json"),
        ],
    )
    def test_missing_token_returns_401_json_and_challenge(self, method, path):
        with _served(BOTH_TOKENS) as (client, calls):
            response = getattr(client, method)(path)

        assert response.status_code == 401
        assert response.text == '{"error":"unauthorized"}'
        assert response.headers["www-authenticate"] == "Bearer"
        assert calls == []

    @pytest.mark.parametrize("headers", [_bearer("wrong"), _api_key("wrong")])
    def test_invalid_token_is_rejected_without_echoing_it(self, headers):
        with _served(BOTH_TOKENS) as (client, calls):
            response = client.get("/api/tools", headers=headers)

        assert response.status_code == 401
        assert response.json() == {"error": "unauthorized"}
        assert "wrong" not in response.text
        assert "s3cret-token" not in response.text
        assert calls == []

    @pytest.mark.parametrize("headers", [_bearer(FULL_TOKEN), _api_key(FULL_TOKEN)])
    def test_both_header_forms_authenticate(self, headers):
        with _served(AccessSettings(token=FULL_TOKEN)) as (client, _calls):
            response = client.get("/api/tools", headers=headers)

        assert _tool_names(response) == ALL_NAMES

    def test_rest_requires_a_token_when_the_mcp_path_is_the_auth_door(self):
        with _served(BOTH_TOKENS, path="/mcp") as (client, _calls):
            anonymous = client.get("/api/tools")
            authenticated = client.get("/api/tools", headers=_bearer(FULL_TOKEN))

        assert anonymous.status_code == 401
        assert _tool_names(authenticated) == ALL_NAMES


class TestRestThroughSecretPath:
    """S4: header-less clients use <secret>/api/... with that door's scope."""

    def test_secret_prefix_needs_no_header_and_is_full_by_default(self):
        with _served(AccessSettings(token=FULL_TOKEN)) as (client, calls):
            listed = client.get(f"{SECRET_PREFIX}/api/tools")
            called = client.post(
                f"{SECRET_PREFIX}/api/tools/add_weigh_in", json={"weight": 70.5}
            )

        assert _tool_names(listed) == ALL_NAMES
        assert called.status_code == 200, called.text
        assert called.json() == {"result": {"weight": 70.5, "date": ""}}
        assert calls == [("add_weigh_in", 70.5, "")]

    def test_secret_prefix_follows_its_readonly_scope(self):
        settings = AccessSettings(token=FULL_TOKEN, path_scope=SCOPE_READONLY)
        with _served(settings) as (client, calls):
            listed = client.get(f"{SECRET_PREFIX}/api/tools")
            rejected = client.post(
                f"{SECRET_PREFIX}/api/tools/add_weigh_in", json={"weight": 70.5}
            )

        assert _tool_names(listed) == READ_NAMES
        assert rejected.status_code == 403
        assert rejected.json() == {"error": "forbidden"}
        assert calls == []

    def test_off_scope_disables_the_secret_rest_door(self):
        settings = AccessSettings(token=FULL_TOKEN, path_scope="off")
        with _served(settings) as (client, calls):
            response = client.get(f"{SECRET_PREFIX}/api/tools")
            authenticated = client.get("/api/tools", headers=_bearer(FULL_TOKEN))

        assert response.status_code == 404
        assert response.json() == {"error": "not found"}
        assert _tool_names(authenticated) == ALL_NAMES
        assert calls == []

    def test_plain_rest_path_is_not_served_on_the_secret_door(self):
        with _served(BOTH_TOKENS) as (client, _calls):
            response = client.get(f"{SECRET_PREFIX}/not-a-rest-path")

        assert response.status_code == 404
        assert response.json() == {"error": "not found"}

    def test_rest_does_not_exist_without_a_token(self):
        """With no token configured the app keeps its pre-token shape."""
        with _served(AccessSettings()) as (client, calls):
            response = client.get("/api/tools")

        assert response.status_code == 404
        assert calls == []


class TestListTools:
    """S4: GET /api/tools lists {name, description, input_schema, access}."""

    def test_full_scope_lists_every_tool_with_its_classification(self):
        with _served(BOTH_TOKENS) as (client, _calls):
            response = client.get("/api/tools", headers=_bearer(FULL_TOKEN))

        entries = response.json()
        assert [entry["name"] for entry in entries] == ALL_NAMES
        assert [entry["access"] for entry in entries] == [
            "read",
            "read",
            "read",
            "write",
        ]
        for entry in entries:
            assert set(entry) == {"name", "description", "input_schema", "access"}

        activities = entries[0]
        assert activities["description"] == "Read-only fake tool returning JSON text."
        assert activities["input_schema"]["type"] == "object"
        assert set(activities["input_schema"]["properties"]) == {"start", "limit"}
        assert entries[3]["input_schema"]["properties"]["weight"]["type"] == "number"

    def test_readonly_scope_lists_only_read_tools(self):
        with _served(BOTH_TOKENS) as (client, _calls):
            response = client.get("/api/tools", headers=_bearer(READONLY_TOKEN))

        entries = response.json()
        assert [entry["name"] for entry in entries] == READ_NAMES
        assert {entry["access"] for entry in entries} == {"read"}


class TestCallTool:
    """S4: POST /api/tools/{name} returns {"result": <parsed>}."""

    def test_json_text_result_is_returned_parsed(self):
        with _served(BOTH_TOKENS) as (client, calls):
            response = client.post(
                "/api/tools/get_activities",
                json={"start": 5, "limit": 3},
                headers=_bearer(FULL_TOKEN),
            )

        assert response.status_code == 200, response.text
        assert response.json() == {"result": {"start": 5, "limit": 3}}
        assert calls == [("get_activities", 5, 3)]

    def test_plain_text_result_is_returned_as_a_string(self):
        with _served(BOTH_TOKENS) as (client, calls):
            response = client.post(
                "/api/tools/get_device_settings",
                json={},
                headers=_bearer(FULL_TOKEN),
            )

        assert response.status_code == 200, response.text
        assert response.json() == {"result": "device-ok"}
        assert calls == [("get_device_settings",)]

    def test_missing_arguments_use_the_tool_defaults(self):
        with _served(BOTH_TOKENS) as (client, calls):
            response = client.post(
                "/api/tools/get_activities", json={}, headers=_bearer(FULL_TOKEN)
            )

        assert response.status_code == 200, response.text
        assert response.json() == {"result": {"start": 0, "limit": 20}}
        assert calls == [("get_activities", 0, 20)]

    def test_full_token_can_call_a_write_tool(self):
        with _served(BOTH_TOKENS) as (client, calls):
            response = client.post(
                "/api/tools/add_weigh_in",
                json={"weight": 70.5, "date": "2026-01-02"},
                headers=_bearer(FULL_TOKEN),
            )

        assert response.status_code == 200, response.text
        assert response.json() == {"result": {"weight": 70.5, "date": "2026-01-02"}}
        assert calls == [("add_weigh_in", 70.5, "2026-01-02")]


class TestRestErrors:
    """S4: 403/404/422/502 bodies, none of which reach the tool."""

    def test_write_tool_is_forbidden_for_readonly_scope(self):
        with _served(BOTH_TOKENS) as (client, calls):
            response = client.post(
                "/api/tools/add_weigh_in",
                json={"weight": 70.5},
                headers=_bearer(READONLY_TOKEN),
            )

        assert response.status_code == 403
        assert response.text == '{"error":"forbidden"}'
        assert calls == []

    def test_unknown_tool_is_a_404(self):
        with _served(BOTH_TOKENS) as (client, calls):
            response = client.post(
                "/api/tools/not_a_registered_tool", json={}, headers=_bearer(FULL_TOKEN)
            )

        assert response.status_code == 404
        assert response.text == '{"error":"unknown tool"}'
        assert calls == []

    def test_unknown_tool_is_a_404_before_the_readonly_check(self):
        with _served(BOTH_TOKENS) as (client, calls):
            response = client.post(
                "/api/tools/not_a_registered_tool",
                json={},
                headers=_bearer(READONLY_TOKEN),
            )

        assert response.status_code == 404
        assert response.json() == {"error": "unknown tool"}
        assert calls == []

    @pytest.mark.parametrize("body", [b"{not json", b"[1, 2]", b'"text"'])
    def test_non_object_body_is_a_422(self, body):
        with _served(BOTH_TOKENS) as (client, calls):
            response = client.post(
                "/api/tools/get_activities",
                content=body,
                headers={**_bearer(FULL_TOKEN), "Content-Type": "application/json"},
            )

        assert response.status_code == 422
        payload = response.json()
        assert payload["error"] == "invalid arguments"
        assert "JSON object" in payload["detail"]
        assert calls == []

    @pytest.mark.parametrize("body", [b"", b" \t\r\n"])
    def test_empty_rest_body_is_rejected_without_invoking_tool(self, body):
        with _served(BOTH_TOKENS) as (client, calls):
            response = client.post(
                "/api/tools/get_activities",
                content=body,
                headers={**_bearer(FULL_TOKEN), "Content-Type": "application/json"},
            )

        assert response.status_code == 422
        assert response.json() == {
            "error": "invalid arguments",
            "detail": "request body must be a JSON object",
        }
        assert calls == []

    def test_invalid_arguments_are_a_422_with_pydantic_detail(self):
        with _served(BOTH_TOKENS) as (client, calls):
            response = client.post(
                "/api/tools/get_activities",
                json={"limit": "many"},
                headers=_bearer(READONLY_TOKEN),
            )

        assert response.status_code == 422
        payload = response.json()
        assert payload["error"] == "invalid arguments"
        assert any("limit" in str(item.get("loc")) for item in payload["detail"])
        assert calls == []

    def test_a_tool_that_raises_is_a_502_with_the_detail(self):
        with _served(BOTH_TOKENS) as (client, calls):
            response = client.post(
                "/api/tools/get_stats", json={}, headers=_bearer(READONLY_TOKEN)
            )

        assert response.status_code == 502
        payload = response.json()
        assert payload["error"] == "garmin error"
        assert "garmin is down" in payload["detail"]
        assert calls == [("get_stats", "2026-01-01")]


def _assert_openapi_document(document):
    """Check the OpenAPI 3.1 shape an agent importer relies on."""
    assert document["openapi"] == "3.1.0"
    assert document["info"]["title"]
    assert document["info"]["version"]
    assert document["components"]["securitySchemes"]["bearerAuth"] == {
        "type": "http",
        "scheme": "bearer",
    }
    assert document["security"] == [{"bearerAuth": []}]

    operation_ids = []
    for path, item in document["paths"].items():
        assert path.startswith("/api/tools/"), path
        assert set(item) == {"post"}, path
        operation = item["post"]
        operation_ids.append(operation["operationId"])
        assert operation["summary"]
        body = operation["requestBody"]
        assert body["required"] is True
        media_type = body["content"]["application/json"]
        Draft202012Validator.check_schema(media_type["schema"])
        assert "200" in operation["responses"]

    assert len(operation_ids) == len(set(operation_ids))
    return operation_ids


class TestOpenApi:
    """S5: GET /openapi.json is a valid, scope-filtered OpenAPI 3.1 doc."""

    def test_document_is_valid_openapi_31_for_the_full_scope(self):
        with _served(BOTH_TOKENS) as (client, _calls):
            response = client.get("/openapi.json", headers=_bearer(FULL_TOKEN))

        assert response.status_code == 200, response.text
        assert response.headers["content-type"].startswith("application/json")
        document = response.json()
        operation_ids = _assert_openapi_document(document)

        assert operation_ids == ALL_NAMES
        assert sorted(document["paths"]) == sorted(
            f"/api/tools/{name}" for name in ALL_NAMES
        )
        assert "full-access-token" not in response.text
        assert "s3cret-token" not in response.text

    def test_request_body_is_the_published_tool_input_schema(self):
        with _served(BOTH_TOKENS) as (client, _calls):
            document = client.get(
                "/openapi.json", headers=_bearer(FULL_TOKEN)
            ).json()
            entries = client.get("/api/tools", headers=_bearer(FULL_TOKEN)).json()

        published = {entry["name"]: entry["input_schema"] for entry in entries}
        for name, schema in published.items():
            operation = document["paths"][f"/api/tools/{name}"]["post"]
            assert (
                operation["requestBody"]["content"]["application/json"]["schema"]
                == schema
            )

    def test_document_is_filtered_by_the_caller_scope(self):
        with _served(BOTH_TOKENS) as (client, _calls):
            response = client.get("/openapi.json", headers=_bearer(READONLY_TOKEN))

        assert response.status_code == 200, response.text
        operation_ids = _assert_openapi_document(response.json())

        assert operation_ids == READ_NAMES
        assert f"/api/tools/{WRITE_NAMES[0]}" not in response.json()["paths"]
