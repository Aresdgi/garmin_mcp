"""Token authentication and read-only scoping for the remote MCP doors.

When a token is configured the streamable HTTP transport exposes two doors:

* ``/mcp`` always requires a bearer token and takes the scope of that token
  (full token or read-only token).
* The configured secret path from ``GARMIN_MCP_PATH`` keeps working without
  headers for clients that cannot send them. ``GARMIN_MCP_PATH_SCOPE`` decides
  whether that door is ``full`` (default), ``readonly`` or ``off``. When the
  configured path is ``/mcp`` itself there is only the authenticated door.

Every registered tool is classified as ``read`` or ``write`` in one explicit
registry, which the read-only scope uses to filter ``tools/list`` and to reject
write calls before they reach Garmin.
"""

from __future__ import annotations

import hmac
import sys
from collections.abc import Mapping
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from mcp.server.fastmcp import FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

if TYPE_CHECKING:
    from garmin_mcp.rest_api import RestApi

SCOPE_FULL = "full"
SCOPE_READONLY = "readonly"
SCOPE_OFF = "off"
VALID_PATH_SCOPES = (SCOPE_FULL, SCOPE_READONLY, SCOPE_OFF)

ACCESS_READ = "read"
ACCESS_WRITE = "write"

READONLY_TOOL_ERROR = "tool not allowed for read-only access"
AUTH_DOOR_PATH = "/mcp"

READ_TOOL_NAMES = frozenset(
    {
        # activity_management
        "get_activities_by_date",
        "get_activities_fordate",
        "get_activity",
        "get_activity_splits",
        "get_activity_typed_splits",
        "get_activity_split_summaries",
        "get_activity_weather",
        "get_activity_hr_in_timezones",
        "get_activity_gear",
        "get_activity_exercise_sets",
        "count_activities",
        "get_activities",
        "get_activity_types",
        # health_wellness
        "get_stats",
        "get_user_summary",
        "get_body_composition",
        "get_stats_and_body",
        "get_steps_data",
        "get_daily_steps",
        "get_training_readiness",
        "get_body_battery",
        "get_body_battery_events",
        "get_blood_pressure",
        "get_floors",
        "get_rhr_day",
        "get_heart_rates",
        "get_heart_rates_summary",
        "get_hydration_data",
        "get_sleep_data",
        "get_sleep_summary",
        "get_stress_data",
        "get_stress_summary",
        "get_respiration_data",
        "get_respiration_summary",
        "get_spo2_data",
        "get_all_day_stress",
        "get_all_day_events",
        "get_lifestyle_logging_data",
        "get_weekly_steps",
        "get_weekly_stress",
        "get_weekly_intensity_minutes",
        "get_morning_training_readiness",
        # user_profile
        "get_full_name",
        "get_unit_system",
        "get_user_profile",
        "get_userprofile_settings",
        # devices
        "get_devices",
        "get_device_last_used",
        "get_device_settings",
        "get_primary_training_device",
        "get_device_solar_data",
        "get_device_alarms",
        # gear_management
        "get_gear",
        # weight_management
        "get_weigh_ins",
        "get_daily_weigh_ins",
        # challenges
        "get_goals",
        "get_personal_record",
        "get_earned_badges",
        "get_adhoc_challenges",
        "get_available_badge_challenges",
        "get_badge_challenges",
        "get_non_completed_badge_challenges",
        "get_race_predictions",
        "get_inprogress_virtual_challenges",
        # training
        "get_progress_summary_between_dates",
        "get_hill_score",
        "get_endurance_score",
        "get_training_effect",
        "get_hrv_data",
        "get_fitnessage_data",
        "get_training_status",
        "get_lactate_threshold",
        # workouts
        "get_workouts",
        "get_workout_by_id",
        "download_workout",
        "get_scheduled_workouts",
        "get_training_plan_workouts",
        # womens_health
        "get_pregnancy_summary",
        "get_menstrual_data_for_date",
        "get_menstrual_calendar_data",
        # nutrition
        "get_nutrition_daily_food_log",
        "get_nutrition_daily_meals",
        "get_nutrition_daily_settings",
        "get_custom_foods",
        "get_custom_food_serving_units",
        # workout_builders
        "search_exercises",
    }
)

WRITE_TOOL_NAMES = frozenset(
    {
        # gear_management
        "add_gear_to_activity",
        "remove_gear_from_activity",
        # weight_management
        "delete_weigh_ins",
        "add_weigh_in",
        "add_weigh_in_with_timestamps",
        # training
        "request_reload",
        # workouts
        "upload_workout",
        "delete_workout",
        "schedule_workout",
        # data_management
        "add_body_composition",
        "set_blood_pressure",
        "add_hydration_data",
        # nutrition
        "create_custom_food",
        "update_custom_food",
        "log_food",
        # workout_builders
        "create_walk_run_workout",
        "create_z2_walk_workout",
        "create_continuous_run_workout",
        "create_strength_workout",
        "update_strength_workout",
        "schedule_week",
    }
)

TOOL_ACCESS = {
    **{name: ACCESS_READ for name in READ_TOOL_NAMES},
    **{name: ACCESS_WRITE for name in WRITE_TOOL_NAMES},
}


@dataclass(frozen=True)
class AccessSettings:
    """Token and scope configuration for the remote transport."""

    token: str | None = None
    readonly_token: str | None = None
    path_scope: str = SCOPE_FULL

    @property
    def enabled(self) -> bool:
        return self.token is not None or self.readonly_token is not None


def exit_with_config_error(message: str) -> None:
    """Report an invalid configuration and stop with a non-zero exit."""
    print(f"ERROR: {message}", file=sys.stderr)
    raise SystemExit(1)


def _load_token(
    env: Mapping[str, str], direct_name: str, file_name: str
) -> str | None:
    if direct_name in env and file_name in env:
        exit_with_config_error(
            f"Must only provide one of {direct_name} and {file_name}, got both"
        )
    if file_name in env:
        source = file_name
        try:
            with open(env[file_name], "r", encoding="utf-8") as handle:
                value = handle.read()
        except OSError:
            exit_with_config_error(
                f"Could not read the file configured by {file_name}"
            )
    elif direct_name in env:
        source = direct_name
        value = env[direct_name]
    else:
        return None

    token = value.strip()
    if not token:
        exit_with_config_error(f"{source} must not be empty or whitespace")
    return token


def load_access_settings(env: Mapping[str, str]) -> AccessSettings:
    """Read token and secret-path scope settings, failing on invalid input."""
    token = _load_token(env, "GARMIN_MCP_TOKEN", "GARMIN_MCP_TOKEN_FILE")
    readonly_token = _load_token(
        env, "GARMIN_MCP_READONLY_TOKEN", "GARMIN_MCP_READONLY_TOKEN_FILE"
    )

    path_scope = env.get("GARMIN_MCP_PATH_SCOPE", SCOPE_FULL).strip().lower()
    if not path_scope:
        path_scope = SCOPE_FULL
    if path_scope not in VALID_PATH_SCOPES:
        exit_with_config_error(
            "GARMIN_MCP_PATH_SCOPE must be one of "
            f"{', '.join(VALID_PATH_SCOPES)}, got {path_scope!r}"
        )

    return AccessSettings(
        token=token, readonly_token=readonly_token, path_scope=path_scope
    )


def is_tool_allowed(name: str, scope: str) -> bool:
    """Return whether a tool may run under the given access scope."""
    if scope == SCOPE_READONLY:
        return TOOL_ACCESS.get(name) == ACCESS_READ
    return True


def _header_token(scope: Scope) -> str | None:
    """Extract the token from Authorization: Bearer or X-API-Key."""
    authorization = None
    api_key = None
    for key, value in scope.get("headers", []):
        if key == b"authorization":
            authorization = value.decode("latin-1")
        elif key == b"x-api-key":
            api_key = value.decode("latin-1")

    if authorization is not None:
        scheme, _, credentials = authorization.partition(" ")
        if scheme.lower() == "bearer":
            token = credentials.strip()
            if token:
                return token

    if api_key is not None:
        token = api_key.strip()
        if token:
            return token
    return None


def _token_scope(token: str | None, settings: AccessSettings) -> str | None:
    """Map a presented token to its scope, comparing in constant time."""
    if token is None:
        return None

    full_match = settings.token is not None and hmac.compare_digest(
        token.encode("utf-8"), settings.token.encode("utf-8")
    )
    readonly_match = settings.readonly_token is not None and hmac.compare_digest(
        token.encode("utf-8"), settings.readonly_token.encode("utf-8")
    )

    if full_match:
        return SCOPE_FULL
    if readonly_match:
        return SCOPE_READONLY
    return None


def _unauthorized() -> JSONResponse:
    return JSONResponse(
        {"error": "unauthorized"},
        status_code=401,
        headers={"WWW-Authenticate": "Bearer"},
    )


def _not_found() -> JSONResponse:
    return JSONResponse({"error": "not found"}, status_code=404)


class RemoteAccessMiddleware:
    """ASGI layer that authenticates doors and records their access scope."""

    def __init__(
        self,
        app: ASGIApp,
        settings: AccessSettings,
        inner_path: str,
        rest_api: RestApi | None = None,
    ):
        self.app = app
        self.settings = settings
        self.inner_path = inner_path
        self.rest_api = rest_api
        self.rest_prefix = rest_prefix_for(inner_path)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        path = scope.get("path", "")

        if path == AUTH_DOOR_PATH:
            access_scope = _token_scope(_header_token(scope), self.settings)
            if access_scope is None:
                await _unauthorized()(scope, receive, send)
                return
            if path != self.inner_path:
                # The FastMCP route still lives at the configured path.
                scope["path"] = self.inner_path
                scope["raw_path"] = self.inner_path.encode()
            await self._forward(self.app, scope, receive, send, access_scope)
            return

        if path == self.inner_path:
            if self.settings.path_scope == SCOPE_OFF:
                await _not_found()(scope, receive, send)
                return
            await self._forward(
                self.app, scope, receive, send, self.settings.path_scope
            )
            return

        if await self._serve_rest(scope, receive, send):
            return

        await _not_found()(scope, receive, send)

    async def _serve_rest(
        self, scope: Scope, receive: Receive, send: Send
    ) -> bool:
        """Serve a REST path and report whether it was handled."""
        rest_api = self.rest_api
        if rest_api is None:
            return False

        path = scope.get("path", "")

        # Header-less clients use the secret prefix with that door's scope.
        if self.rest_prefix and path.startswith(f"{self.rest_prefix}/"):
            sub_path = path[len(self.rest_prefix) :]
            if rest_api.handles(sub_path):
                if self.settings.path_scope == SCOPE_OFF:
                    return False
                await self._forward_rest(
                    rest_api,
                    scope,
                    receive,
                    send,
                    self.settings.path_scope,
                    sub_path,
                )
                return True

        if not rest_api.handles(path):
            return False

        access_scope = _token_scope(_header_token(scope), self.settings)
        if access_scope is None:
            await _unauthorized()(scope, receive, send)
            return True
        await self._forward_rest(rest_api, scope, receive, send, access_scope, path)
        return True

    async def _forward_rest(
        self,
        rest_api: RestApi,
        scope: Scope,
        receive: Receive,
        send: Send,
        access_scope: str,
        path: str,
    ) -> None:
        scope["path"] = path
        scope["raw_path"] = path.encode()
        await self._forward(rest_api, scope, receive, send, access_scope)

    async def _forward(
        self,
        app: ASGIApp,
        scope: Scope,
        receive: Receive,
        send: Send,
        access_scope: str,
    ) -> None:
        state = scope.setdefault("state", {})
        state["garmin_access"] = access_scope
        await app(scope, receive, send)


def _request_scope(app: FastMCP) -> str:
    """Read the access scope recorded on the current MCP request."""
    try:
        request = app.get_context().request_context.request
    except (LookupError, ValueError):
        return SCOPE_FULL
    if request is None:
        return SCOPE_FULL
    return getattr(request.state, "garmin_access", SCOPE_FULL)


def install_scope_guard(app: FastMCP) -> None:
    """Filter tools/list and reject write calls under a read-only scope.

    FastMCP binds the protocol handlers in its constructor, so the scoped
    handlers are registered on the low-level server after the tools exist.
    """
    list_tools = app.list_tools
    call_tool = app.call_tool

    async def scoped_list_tools():
        tools = await list_tools()
        if _request_scope(app) == SCOPE_READONLY:
            return [
                tool
                for tool in tools
                if is_tool_allowed(tool.name, SCOPE_READONLY)
            ]
        return tools

    async def scoped_call_tool(name: str, arguments: dict[str, Any]):
        if not is_tool_allowed(name, _request_scope(app)):
            raise ToolError(READONLY_TOOL_ERROR)
        return await call_tool(name, arguments)

    app._mcp_server.list_tools()(scoped_list_tools)
    app._mcp_server.call_tool(validate_input=False)(scoped_call_tool)


def rest_prefix_for(inner_path: str) -> str:
    """Return the secret prefix the REST bridge lives under.

    The configured MCP path minus a trailing ``/mcp``; e.g. ``/<secret>/mcp``
    serves REST at ``/<secret>/api/...`` and ``/mcp`` leaves only the
    authenticated ``/api/...`` paths.
    """
    stripped = inner_path.rstrip("/")
    if stripped.endswith(AUTH_DOOR_PATH):
        stripped = stripped[: -len(AUTH_DOOR_PATH)]
    return stripped.rstrip("/")


def build_remote_app(app: FastMCP, settings: AccessSettings) -> ASGIApp:
    """Wrap the FastMCP streamable HTTP app with the token/scope doors.

    The REST bridge and its OpenAPI document belong to that access layer, so
    they only exist when a token is configured: without one the app behaves
    exactly as it did before tokens were introduced.
    """
    if not settings.enabled:
        return app.streamable_http_app()
    install_scope_guard(app)
    # Imported here because rest_api builds on this module's registry,
    # so a module-level import would be circular.
    from garmin_mcp.rest_api import build_rest_app

    return RemoteAccessMiddleware(
        app.streamable_http_app(),
        settings,
        inner_path=app.settings.streamable_http_path,
        rest_api=build_rest_app(app),
    )
