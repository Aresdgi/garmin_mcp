"""Unit tests for remote access: token auth, scopes and the read/write registry."""

import asyncio
import contextlib
import json
from unittest.mock import Mock

import pytest
from mcp.server.fastmcp import FastMCP
from starlette.testclient import TestClient

from garmin_mcp import (
    activity_management,
    challenges,
    data_management,
    devices,
    gear_management,
    health_wellness,
    nutrition,
    training,
    user_profile,
    weight_management,
    womens_health,
    workout_builders,
    workouts,
)
from garmin_mcp.remote_access import (
    ACCESS_READ,
    ACCESS_WRITE,
    READONLY_TOOL_ERROR,
    READ_TOOL_NAMES,
    SCOPE_FULL,
    SCOPE_READONLY,
    TOOL_ACCESS,
    WRITE_TOOL_NAMES,
    AccessSettings,
    build_remote_app,
    is_tool_allowed,
    load_access_settings,
)

SECRET_PATH = "/s3cret-token/mcp"
AUTH_DOOR = "/mcp"
FULL_TOKEN = "full-access-token"
READONLY_TOKEN = "read-only-token"
BOTH_TOKENS = AccessSettings(token=FULL_TOKEN, readonly_token=READONLY_TOKEN)
ACCEPT = {"Accept": "application/json, text/event-stream"}
TOOL_MODULES = (
    activity_management,
    health_wellness,
    user_profile,
    devices,
    gear_management,
    weight_management,
    challenges,
    training,
    workouts,
    data_management,
    womens_health,
    nutrition,
    workout_builders,
)


def _build_tool_app(path=SECRET_PATH, *, stateless=True, json_response=True):
    """Build a real streamable HTTP app with one read and one write tool."""
    app = FastMCP(
        "Garmin Connect under test",
        host="0.0.0.0",
        port=8000,
        streamable_http_path=path,
        json_response=json_response,
        stateless_http=stateless,
    )
    calls = []

    @app.tool()
    async def get_activities(start: int = 0, limit: int = 20) -> str:
        """Read-only fake tool."""
        calls.append("get_activities")
        return "activities-ok"

    @app.tool()
    async def add_weigh_in(weight: float, date: str = "") -> str:
        """Write fake tool."""
        calls.append("add_weigh_in")
        return "weigh-in-ok"

    return app, calls


@contextlib.contextmanager
def _served(app, settings):
    with TestClient(
        build_remote_app(app, settings), base_url="http://127.0.0.1:8000"
    ) as client:
        yield client


def _post(client, method, params=None, headers=None, path=SECRET_PATH):
    body = {"jsonrpc": "2.0", "id": 7, "method": method}
    if params is not None:
        body["params"] = params
    return client.post(path, json=body, headers={**ACCEPT, **(headers or {})})


def _bearer(token):
    return {"Authorization": f"Bearer {token}"}


def _api_key(token):
    return {"X-API-Key": token}


def _list_tools(client, *, headers=None, path=SECRET_PATH):
    response = _post(client, "tools/list", headers=headers, path=path)
    assert response.status_code == 200, response.text
    return [tool["name"] for tool in response.json()["result"]["tools"]]


def _call_tool(client, name, arguments, *, headers=None, path=SECRET_PATH):
    response = _post(
        client,
        "tools/call",
        {"name": name, "arguments": arguments},
        headers=headers,
        path=path,
    )
    assert response.status_code == 200, response.text
    return response.json()["result"]


def _sse_result(response):
    assert response.status_code == 200, response.text
    assert response.headers["content-type"].startswith("text/event-stream")
    for line in response.text.splitlines():
        if line.startswith("data:"):
            return json.loads(line[len("data:") :].strip())["result"]
    raise AssertionError(f"no SSE data event in {response.text!r}")


class TestLoadAccessSettings:
    """Tests for the pure token/scope configuration parser."""

    def test_access_is_disabled_without_tokens(self):
        settings = load_access_settings({})

        assert settings == AccessSettings()
        assert settings.enabled is False
        assert settings.path_scope == SCOPE_FULL

    def test_reads_both_tokens_and_path_scope(self):
        settings = load_access_settings(
            {
                "GARMIN_MCP_TOKEN": FULL_TOKEN,
                "GARMIN_MCP_READONLY_TOKEN": READONLY_TOKEN,
                "GARMIN_MCP_PATH_SCOPE": "readonly",
            }
        )

        assert settings.enabled is True
        assert settings.token == FULL_TOKEN
        assert settings.readonly_token == READONLY_TOKEN
        assert settings.path_scope == SCOPE_READONLY

    def test_token_file_variant(self, tmp_path):
        token_file = tmp_path / "token"
        token_file.write_text(f"{FULL_TOKEN}\n", encoding="utf-8")

        settings = load_access_settings({"GARMIN_MCP_TOKEN_FILE": str(token_file)})

        assert settings.token == FULL_TOKEN
        assert settings.readonly_token is None

    def test_readonly_token_file_variant(self, tmp_path):
        token_file = tmp_path / "readonly-token"
        token_file.write_text(f"{READONLY_TOKEN}\n", encoding="utf-8")

        settings = load_access_settings(
            {"GARMIN_MCP_READONLY_TOKEN_FILE": str(token_file)}
        )

        assert settings.token is None
        assert settings.readonly_token == READONLY_TOKEN

    @pytest.mark.parametrize(
        ("direct_name", "file_name"),
        [
            ("GARMIN_MCP_TOKEN", "GARMIN_MCP_TOKEN_FILE"),
            ("GARMIN_MCP_READONLY_TOKEN", "GARMIN_MCP_READONLY_TOKEN_FILE"),
        ],
    )
    def test_token_and_token_file_together_exit_without_echoing_them(
        self, capsys, tmp_path, direct_name, file_name
    ):
        token_file = tmp_path / "token"
        token_file.write_text("from-file", encoding="utf-8")

        with pytest.raises(SystemExit) as excinfo:
            load_access_settings({direct_name: "from-env", file_name: str(token_file)})

        assert excinfo.value.code == 1
        stderr = capsys.readouterr().err
        assert direct_name in stderr
        assert file_name in stderr
        assert "from-env" not in stderr
        assert "from-file" not in stderr
        assert str(token_file) not in stderr

    @pytest.mark.parametrize(
        "name",
        ["GARMIN_MCP_TOKEN", "GARMIN_MCP_READONLY_TOKEN"],
    )
    @pytest.mark.parametrize("value", ["", " ", " \t\r\n"])
    def test_empty_token_value_exits_without_echoing_it(self, capsys, name, value):
        with pytest.raises(SystemExit) as excinfo:
            load_access_settings({name: value})

        assert excinfo.value.code == 1
        stderr = capsys.readouterr().err
        assert name in stderr
        assert "empty" in stderr
        assert repr(value) not in stderr

    @pytest.mark.parametrize(
        "name",
        ["GARMIN_MCP_TOKEN_FILE", "GARMIN_MCP_READONLY_TOKEN_FILE"],
    )
    @pytest.mark.parametrize("value", ["", " ", " \t\r\n"])
    def test_empty_token_file_exits_without_echoing_it(
        self, capsys, tmp_path, name, value
    ):
        token_file = tmp_path / "token"
        token_file.write_text(value, encoding="utf-8")

        with pytest.raises(SystemExit) as excinfo:
            load_access_settings({name: str(token_file)})

        assert excinfo.value.code == 1
        stderr = capsys.readouterr().err
        assert name in stderr
        assert "empty" in stderr
        assert str(token_file) not in stderr
        assert repr(value) not in stderr

    def test_invalid_path_scope_exits_without_echoing_tokens(self, capsys):
        with pytest.raises(SystemExit) as excinfo:
            load_access_settings(
                {
                    "GARMIN_MCP_TOKEN": FULL_TOKEN,
                    "GARMIN_MCP_PATH_SCOPE": "sometimes",
                }
            )

        assert excinfo.value.code == 1
        stderr = capsys.readouterr().err
        assert "GARMIN_MCP_PATH_SCOPE" in stderr
        assert "sometimes" in stderr
        assert FULL_TOKEN not in stderr


class TestUnauthorized:
    """S1: every authenticated-door failure is a 401 with the exact contract."""

    def test_missing_token_returns_401_json_and_challenge(self):
        app, _ = _build_tool_app()
        with _served(app, BOTH_TOKENS) as client:
            response = _post(client, "tools/list", path=AUTH_DOOR)

        assert response.status_code == 401
        assert response.text == '{"error":"unauthorized"}'
        assert response.headers["www-authenticate"] == "Bearer"

    @pytest.mark.parametrize(
        "headers",
        [
            _bearer("wrong-token"),
            _api_key("wrong-token"),
            {"Authorization": "Basic d3Jvbmc6dG9rZW4="},
            {"Authorization": "Bearer "},
            {},
        ],
    )
    def test_invalid_token_forms_return_the_same_401(self, headers):
        app, _ = _build_tool_app()
        with _served(app, BOTH_TOKENS) as client:
            response = _post(client, "tools/list", headers=headers, path=AUTH_DOOR)

        assert response.status_code == 401
        assert response.text == '{"error":"unauthorized"}'
        assert response.headers["www-authenticate"] == "Bearer"
        assert "wrong-token" not in response.text

    def test_get_without_token_is_also_rejected(self):
        app, _ = _build_tool_app()
        with _served(app, BOTH_TOKENS) as client:
            response = client.get(
                AUTH_DOOR, headers={"Accept": "text/event-stream"}, timeout=5
            )

        assert response.status_code == 401
        assert response.text == '{"error":"unauthorized"}'
        assert response.headers["www-authenticate"] == "Bearer"

    def test_secret_path_is_not_echoed_in_the_401_body(self):
        app, _ = _build_tool_app()
        with _served(app, BOTH_TOKENS) as client:
            response = _post(client, "tools/list", path=AUTH_DOOR)

        assert "s3cret-token" not in response.text

    def test_path_equal_to_mcp_is_the_authenticated_door(self):
        app, _ = _build_tool_app(path=AUTH_DOOR)
        with _served(app, BOTH_TOKENS) as client:
            assert _post(client, "tools/list", path=AUTH_DOOR).status_code == 401
            names = _list_tools(
                client, headers=_bearer(FULL_TOKEN), path=AUTH_DOOR
            )

        assert names == ["get_activities", "add_weigh_in"]

    def test_path_scope_off_does_not_disable_the_authenticated_door(self):
        app, _ = _build_tool_app(path=AUTH_DOOR)
        settings = AccessSettings(token=FULL_TOKEN, path_scope="off")
        with _served(app, settings) as client:
            names = _list_tools(
                client, headers=_bearer(FULL_TOKEN), path=AUTH_DOOR
            )

        assert names == ["get_activities", "add_weigh_in"]


class TestHeaderForms:
    """S1: both Authorization: Bearer and X-API-Key authenticate."""

    @pytest.mark.parametrize(
        "headers", [_bearer(FULL_TOKEN), _api_key(FULL_TOKEN)]
    )
    def test_full_token_accepts_both_header_forms(self, headers):
        app, _ = _build_tool_app()
        with _served(app, AccessSettings(token=FULL_TOKEN)) as client:
            names = _list_tools(client, headers=headers, path=AUTH_DOOR)

        assert names == ["get_activities", "add_weigh_in"]

    @pytest.mark.parametrize(
        "headers", [_bearer(READONLY_TOKEN), _api_key(READONLY_TOKEN)]
    )
    def test_readonly_token_accepts_both_header_forms(self, headers):
        app, _ = _build_tool_app()
        with _served(app, BOTH_TOKENS) as client:
            names = _list_tools(client, headers=headers, path=AUTH_DOOR)

        assert names == ["get_activities"]

    def test_readonly_token_can_be_configured_alone(self):
        app, _ = _build_tool_app()
        with _served(app, AccessSettings(readonly_token=READONLY_TOKEN)) as client:
            names = _list_tools(
                client, headers=_bearer(READONLY_TOKEN), path=AUTH_DOOR
            )

        assert names == ["get_activities"]

    @pytest.mark.parametrize(
        "headers", [_bearer("wrong-token"), _api_key("wrong-token")]
    )
    def test_wrong_token_in_either_form_is_rejected(self, headers):
        app, _ = _build_tool_app()
        with _served(app, BOTH_TOKENS) as client:
            response = _post(client, "tools/list", headers=headers, path=AUTH_DOOR)

        assert response.status_code == 401


class TestReadOnlyScope:
    """S3: tools/list filtering and write rejection without a Garmin call."""

    def test_tools_list_is_filtered_for_readonly_token(self):
        app, _ = _build_tool_app()
        with _served(app, BOTH_TOKENS) as client:
            readonly_names = _list_tools(
                client, headers=_bearer(READONLY_TOKEN), path=AUTH_DOOR
            )
            full_names = _list_tools(
                client, headers=_bearer(FULL_TOKEN), path=AUTH_DOOR
            )

        assert readonly_names == ["get_activities"]
        assert full_names == ["get_activities", "add_weigh_in"]

    def test_write_tool_is_rejected_without_an_underlying_call(self):
        app, calls = _build_tool_app()
        with _served(app, BOTH_TOKENS) as client:
            result = _call_tool(
                client,
                "add_weigh_in",
                {"weight": 70},
                headers=_bearer(READONLY_TOKEN),
                path=AUTH_DOOR,
            )

        assert result["isError"] is True
        assert result["content"][0]["text"] == READONLY_TOOL_ERROR
        assert calls == []

    def test_read_tool_is_allowed_with_readonly_token(self):
        app, calls = _build_tool_app()
        with _served(app, BOTH_TOKENS) as client:
            result = _call_tool(
                client,
                "get_activities",
                {},
                headers=_bearer(READONLY_TOKEN),
                path=AUTH_DOOR,
            )

        assert result.get("isError") is not True
        assert result["content"][0]["text"] == "activities-ok"
        assert calls == ["get_activities"]

    def test_full_token_can_call_the_write_tool(self):
        app, calls = _build_tool_app()
        with _served(app, BOTH_TOKENS) as client:
            result = _call_tool(
                client,
                "add_weigh_in",
                {"weight": 70},
                headers=_bearer(FULL_TOKEN),
                path=AUTH_DOOR,
            )

        assert result.get("isError") is not True
        assert result["content"][0]["text"] == "weigh-in-ok"
        assert calls == ["add_weigh_in"]

    def test_unknown_tool_is_not_allowed_read_only(self):
        assert is_tool_allowed("get_activities", SCOPE_READONLY) is True
        assert is_tool_allowed("add_weigh_in", SCOPE_READONLY) is False
        assert is_tool_allowed("not_a_registered_tool", SCOPE_READONLY) is False
        assert is_tool_allowed("not_a_registered_tool", SCOPE_FULL) is True


class TestSecretPathDoor:
    """S2: the configured path keeps working without headers, scoped."""

    def test_default_path_scope_is_full_and_needs_no_headers(self):
        app, calls = _build_tool_app()
        with _served(app, AccessSettings(token=FULL_TOKEN)) as client:
            names = _list_tools(client)
            result = _call_tool(client, "add_weigh_in", {"weight": 70})

        assert names == ["get_activities", "add_weigh_in"]
        assert result.get("isError") is not True
        assert calls == ["add_weigh_in"]

    def test_readonly_path_scope_filters_and_rejects_writes(self):
        app, calls = _build_tool_app()
        settings = AccessSettings(token=FULL_TOKEN, path_scope=SCOPE_READONLY)
        with _served(app, settings) as client:
            names = _list_tools(client)
            result = _call_tool(client, "add_weigh_in", {"weight": 70})

        assert names == ["get_activities"]
        assert result["isError"] is True
        assert result["content"][0]["text"] == READONLY_TOOL_ERROR
        assert calls == []

    def test_off_scope_disables_the_secret_path_door(self):
        app, calls = _build_tool_app()
        settings = AccessSettings(token=FULL_TOKEN, path_scope="off")
        with _served(app, settings) as client:
            response = _post(client, "tools/list")
            authenticated = _post(
                client, "tools/list", headers=_bearer(FULL_TOKEN), path=AUTH_DOOR
            )

        assert response.status_code == 404
        assert response.json() == {"error": "not found"}
        assert authenticated.status_code == 200
        assert calls == []

    def test_path_scope_does_not_limit_the_authenticated_door(self):
        app, calls = _build_tool_app()
        settings = AccessSettings(token=FULL_TOKEN, path_scope=SCOPE_READONLY)
        with _served(app, settings) as client:
            result = _call_tool(
                client,
                "add_weigh_in",
                {"weight": 70},
                headers=_bearer(FULL_TOKEN),
                path=AUTH_DOOR,
            )

        assert result.get("isError") is not True
        assert calls == ["add_weigh_in"]

    def test_unknown_paths_are_not_served(self):
        app, _ = _build_tool_app()
        with _served(app, BOTH_TOKENS) as client:
            response = _post(client, "tools/list", path="/not-a-door/mcp")

        assert response.status_code == 404


class TestStatefulSseTransport:
    """The default production shape: stateful sessions with SSE responses."""

    def test_readonly_scope_survives_stateful_sessions(self):
        app, calls = _build_tool_app(stateless=False, json_response=False)
        headers = {**ACCEPT, **_bearer(READONLY_TOKEN)}

        with _served(app, BOTH_TOKENS) as client:
            initialized = client.post(
                AUTH_DOOR,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2025-06-18",
                        "capabilities": {},
                        "clientInfo": {"name": "test", "version": "1"},
                    },
                },
                headers=headers,
            )
            assert initialized.status_code == 200
            session_headers = {
                **headers,
                "mcp-session-id": initialized.headers["mcp-session-id"],
                "mcp-protocol-version": "2025-06-18",
            }
            assert (
                client.post(
                    AUTH_DOOR,
                    json={"jsonrpc": "2.0", "method": "notifications/initialized"},
                    headers=session_headers,
                ).status_code
                == 202
            )

            listed = _sse_result(
                client.post(
                    AUTH_DOOR,
                    json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
                    headers=session_headers,
                )
            )
            rejected = _sse_result(
                client.post(
                    AUTH_DOOR,
                    json={
                        "jsonrpc": "2.0",
                        "id": 3,
                        "method": "tools/call",
                        "params": {
                            "name": "add_weigh_in",
                            "arguments": {"weight": 70},
                        },
                    },
                    headers=session_headers,
                )
            )

        assert [tool["name"] for tool in listed["tools"]] == ["get_activities"]
        assert rejected["isError"] is True
        assert rejected["content"][0]["text"] == READONLY_TOOL_ERROR
        assert calls == []


class TestToolRegistry:
    """S3: one explicit registry classifies every registered tool."""

    def test_every_registered_tool_is_classified(self):
        app = FastMCP("Garmin Connect registry")
        for module in TOOL_MODULES:
            module.configure(Mock())
            module.register_tools(app)

        names = {tool.name for tool in asyncio.run(app.list_tools())}

        assert names, "no tools were registered"
        assert sorted(names - set(TOOL_ACCESS)) == []
        assert set(TOOL_ACCESS) == names
        assert READ_TOOL_NAMES.isdisjoint(WRITE_TOOL_NAMES)
        assert set(TOOL_ACCESS.values()) == {ACCESS_READ, ACCESS_WRITE}
