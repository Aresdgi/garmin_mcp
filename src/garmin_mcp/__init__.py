"""
Modular MCP Server for Garmin Connect Data
"""

import os
import sys
from collections.abc import Mapping

import requests
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from garth.exc import GarthHTTPError
from garminconnect import Garmin, GarminConnectAuthenticationError

# Import all modules
from garmin_mcp import activity_management
from garmin_mcp import health_wellness
from garmin_mcp import user_profile
from garmin_mcp import devices
from garmin_mcp import gear_management
from garmin_mcp import weight_management
from garmin_mcp import challenges
from garmin_mcp import training
from garmin_mcp import workouts
from garmin_mcp import workout_templates
from garmin_mcp import data_management
from garmin_mcp import womens_health
from garmin_mcp import nutrition
from garmin_mcp import workout_builders
from garmin_mcp.remote_access import (
    AccessSettings,
    build_remote_app,
    exit_with_config_error as _exit_with_config_error,
    load_access_settings,
)


def is_interactive_terminal() -> bool:
    """Detect if running in interactive terminal vs MCP subprocess.

    Returns:
        bool: True if running in an interactive terminal, False otherwise
    """
    return sys.stdin.isatty() and sys.stdout.isatty()


def get_mfa() -> str:
    """Get MFA code from user input.

    Raises:
        RuntimeError: If running in non-interactive environment
    """
    if not is_interactive_terminal():
        print(
            "\nERROR: MFA code required but no interactive terminal available.\n"
            "Please run 'garmin-mcp-auth' in your terminal first.\n"
            "See: https://github.com/Taxuspt/garmin_mcp#mfa-setup\n",
            file=sys.stderr,
        )
        raise RuntimeError("MFA required but non-interactive environment")

    print(
        "\nGarmin Connect MFA required. Please check your email/phone for the code.",
        file=sys.stderr,
    )
    return input("Enter MFA code: ")


# Get credentials from environment
email = os.environ.get("GARMIN_EMAIL")
email_file = os.environ.get("GARMIN_EMAIL_FILE")
if email and email_file:
    raise ValueError(
        "Must only provide one of GARMIN_EMAIL and GARMIN_EMAIL_FILE, got both"
    )
elif email_file:
    with open(email_file, "r") as email_file:
        email = email_file.read().rstrip()

password = os.environ.get("GARMIN_PASSWORD")
password_file = os.environ.get("GARMIN_PASSWORD_FILE")
if password and password_file:
    raise ValueError(
        "Must only provide one of GARMIN_PASSWORD and GARMIN_PASSWORD_FILE, got both"
    )
elif password_file:
    with open(password_file, "r") as password_file:
        password = password_file.read().rstrip()

tokenstore = os.getenv("GARMINTOKENS") or "~/.garminconnect"
tokenstore_base64 = os.getenv("GARMINTOKENS_BASE64") or "~/.garminconnect_base64"
is_cn = os.getenv("GARMIN_IS_CN", "false").lower() in ("true", "1", "yes")


def init_api(email, password):
    """Initialize Garmin API with your credentials."""
    import io

    try:
        # Using Oauth1 and OAuth2 token files from directory
        print(
            f"Trying to login to Garmin Connect using token data from directory '{tokenstore}'...\n",
            file=sys.stderr,
        )

        # Using Oauth1 and Oauth2 tokens from base64 encoded string
        # print(
        #     f"Trying to login to Garmin Connect using token data from file '{tokenstore_base64}'...\n"
        # )
        # dir_path = os.path.expanduser(tokenstore_base64)
        # with open(dir_path, "r") as token_file:
        #     tokenstore = token_file.read()

        # Suppress stderr for token validation to avoid confusing library errors
        old_stderr = sys.stderr
        sys.stderr = io.StringIO()

        try:
            garmin = Garmin(is_cn=is_cn)
            garmin.login(tokenstore)
        finally:
            sys.stderr = old_stderr

    except (FileNotFoundError, GarthHTTPError, GarminConnectAuthenticationError):
        # Session is expired. You'll need to log in again

        # Check if we're in a non-interactive environment without credentials
        if not is_interactive_terminal() and (not email or not password):
            print(
                "ERROR: OAuth tokens not found and no interactive terminal available.\n"
                "Please authenticate first:\n"
                "  1. Run: garmin-mcp-auth\n"
                "  2. Enter your credentials and MFA code\n"
                "  3. Restart your MCP client\n"
                f"Tokens will be saved to: {tokenstore}\n",
                file=sys.stderr,
            )
            return None

        print(
            "Login tokens not present, login with your Garmin Connect credentials to generate them.\n"
            f"They will be stored in '{tokenstore}' for future use.\n",
            file=sys.stderr,
        )
        try:
            garmin = Garmin(
                email=email, password=password, is_cn=is_cn, prompt_mfa=get_mfa
            )
            garmin.login()
            # Save Oauth1 and Oauth2 token files to directory for next login
            garmin.garth.dump(tokenstore)
            print(
                f"Oauth tokens stored in '{tokenstore}' directory for future use. (first method)\n",
                file=sys.stderr,
            )
            # Encode Oauth1 and Oauth2 tokens to base64 string and safe to file for next login (alternative way)
            token_base64 = garmin.garth.dumps()
            dir_path = os.path.expanduser(tokenstore_base64)
            with open(dir_path, "w") as token_file:
                token_file.write(token_base64)
            print(
                f"Oauth tokens encoded as base64 string and saved to '{dir_path}' file for future use. (second method)\n",
                file=sys.stderr,
            )
        except (
            FileNotFoundError,
            GarthHTTPError,
            GarminConnectAuthenticationError,
            requests.exceptions.HTTPError,
        ) as err:
            error_msg = str(err)

            # Provide clean, actionable error messages
            print("\nAuthentication failed.", file=sys.stderr)

            if isinstance(err, GarminConnectAuthenticationError):
                if "MFA" in error_msg or "code" in error_msg.lower():
                    print("MFA code may be incorrect or expired.", file=sys.stderr)
                else:
                    print("Invalid email or password.", file=sys.stderr)
            elif isinstance(err, GarthHTTPError):
                if "401" in error_msg or "Unauthorized" in error_msg:
                    print(
                        "Invalid credentials. Please check your email and password.",
                        file=sys.stderr,
                    )
                elif "429" in error_msg:
                    print(
                        "Too many requests. Please wait and try again.", file=sys.stderr
                    )
                elif "500" in error_msg or "503" in error_msg:
                    print(
                        "Garmin Connect service issue. Please try again later.",
                        file=sys.stderr,
                    )
                else:
                    print(f"Error: {error_msg.split(':')[0]}", file=sys.stderr)
            elif isinstance(err, requests.exceptions.HTTPError):
                print("Network error. Please check your connection.", file=sys.stderr)
            else:
                print(f"Error: {error_msg.split(':')[0]}", file=sys.stderr)

            print(
                f"\nTip: Run 'garmin-mcp-auth' to authenticate interactively.",
                file=sys.stderr,
            )
            return None

    return garmin


VALID_TRANSPORTS = ("stdio", "streamable-http")


def load_server_settings(env: Mapping[str, str]) -> dict:
    """Read the HTTP transport configuration from environment variables.

    Returns the FastMCP constructor keyword arguments plus the transport name
    to pass to ``FastMCP.run()``. HTTP-only settings are validated only for the
    streamable-http transport, so they can never break a stdio setup.
    """
    transport = env.get("GARMIN_MCP_TRANSPORT", "stdio")
    if transport not in VALID_TRANSPORTS:
        _exit_with_config_error(
            "GARMIN_MCP_TRANSPORT must be one of "
            f"{', '.join(VALID_TRANSPORTS)}, got {transport!r}"
        )

    host = env.get("GARMIN_MCP_HOST", "127.0.0.1")
    port = 8000
    path = "/mcp"
    transport_security = None

    if transport == "streamable-http":
        port_raw = env.get("GARMIN_MCP_PORT", "8000")
        try:
            port = int(port_raw)
        except ValueError:
            _exit_with_config_error(
                f"GARMIN_MCP_PORT must be an integer, got {port_raw!r}"
            )

        path = env.get("GARMIN_MCP_PATH", "/mcp")
        # Never echo the path back: it is the only access secret.
        if not path.startswith("/"):
            _exit_with_config_error("GARMIN_MCP_PATH must start with '/'")
        if "{" in path or "}" in path:
            _exit_with_config_error(
                "GARMIN_MCP_PATH must not contain '{' or '}' route parameters"
            )

        allowed_hosts = [
            entry.strip()
            for entry in env.get("GARMIN_MCP_ALLOWED_HOSTS", "").split(",")
            if entry.strip()
        ]
        if allowed_hosts:
            transport_security = TransportSecuritySettings(
                enable_dns_rebinding_protection=True,
                allowed_hosts=allowed_hosts + ["127.0.0.1:*", "localhost:*"],
                allowed_origins=[
                    f"https://{entry}"
                    for entry in allowed_hosts
                    if "*" not in entry
                ]
                + ["https://claude.ai"],
            )

    return {
        "transport": transport,
        "host": host,
        "port": port,
        "streamable_http_path": path,
        "transport_security": transport_security,
        "stateless_http": env.get("GARMIN_MCP_STATELESS", "").strip().lower()
        in ("true", "1"),
    }


def mask_endpoint_path(path: str) -> str:
    """Hide endpoint path segments, keeping only a trailing 'mcp' segment.

    Only the last segment of a multi-segment path may stay readable, and only
    when it is literally 'mcp': '/<secret>/mcp' logs as '/***/mcp',
    '/<secret>/endpoint' as '/***/***', and '/<secret>' as '/***'.
    """
    segments = [segment for segment in path.split("/") if segment]
    if len(segments) >= 2 and segments[-1].lower() == "mcp":
        return "/" + "/".join(["***"] * (len(segments) - 1) + ["mcp"])
    return "/" + "/".join(["***"] * len(segments))


def build_uvicorn_config(app, access: AccessSettings | None = None):
    """Build the uvicorn config for the streamable HTTP app.

    When tokens are configured the app is wrapped in the access layer so both
    doors require the right authentication and scope. Access logging is
    disabled on purpose: uvicorn logs the full request path, which carries the
    secret endpoint segment.
    """
    import uvicorn

    if access is not None and access.enabled:
        asgi_app = build_remote_app(app, access)
    else:
        asgi_app = app.streamable_http_app()

    return uvicorn.Config(
        asgi_app,
        host=app.settings.host,
        port=app.settings.port,
        log_level=app.settings.log_level.lower(),
        access_log=False,
    )


def run_streamable_http(app, access: AccessSettings | None = None) -> None:
    """Serve the streamable HTTP app without logging request paths."""
    import anyio
    import uvicorn

    config = build_uvicorn_config(app, access)
    server = uvicorn.Server(config)

    async def serve() -> None:
        await server.serve()

    anyio.run(serve)


def main():
    """Initialize the MCP server and register all tools"""

    # Read transport configuration first so invalid settings fail fast
    server_settings = load_server_settings(os.environ)
    access_settings = None
    if server_settings["transport"] == "streamable-http":
        access_settings = load_access_settings(os.environ)

    # Initialize Garmin client
    garmin_client = init_api(email, password)
    if not garmin_client:
        print("Failed to initialize Garmin Connect client. Exiting.", file=sys.stderr)
        return

    print("Garmin Connect client initialized successfully.", file=sys.stderr)

    # Configure all modules with the Garmin client
    activity_management.configure(garmin_client)
    health_wellness.configure(garmin_client)
    user_profile.configure(garmin_client)
    devices.configure(garmin_client)
    gear_management.configure(garmin_client)
    weight_management.configure(garmin_client)
    challenges.configure(garmin_client)
    training.configure(garmin_client)
    workouts.configure(garmin_client)
    data_management.configure(garmin_client)
    womens_health.configure(garmin_client)
    nutrition.configure(garmin_client)
    workout_builders.configure(garmin_client)

    # Create the MCP app
    app = FastMCP(
        "Garmin Connect v1.0",
        host=server_settings["host"],
        port=server_settings["port"],
        streamable_http_path=server_settings["streamable_http_path"],
        transport_security=server_settings["transport_security"],
        stateless_http=server_settings["stateless_http"],
    )

    # Register tools from all modules
    app = activity_management.register_tools(app)
    app = health_wellness.register_tools(app)
    app = user_profile.register_tools(app)
    app = devices.register_tools(app)
    app = gear_management.register_tools(app)
    app = weight_management.register_tools(app)
    app = challenges.register_tools(app)
    app = training.register_tools(app)
    app = workouts.register_tools(app)
    app = data_management.register_tools(app)
    app = womens_health.register_tools(app)
    app = nutrition.register_tools(app)
    app = workout_builders.register_tools(app)

    # Register resources (workout templates)
    app = workout_templates.register_resources(app)

    if server_settings["transport"] == "streamable-http":
        # The path may carry a secret segment, so mask it in the logs
        print(
            "Garmin MCP streamable HTTP endpoint: "
            f"http://{server_settings['host']}:{server_settings['port']}"
            f"{mask_endpoint_path(server_settings['streamable_http_path'])}",
            file=sys.stderr,
        )
        # FastMCP's own HTTP runner logs every request path through uvicorn's
        # access log, which would leak the secret, so serve it ourselves
        if access_settings is not None and access_settings.enabled:
            run_streamable_http(app, access_settings)
        else:
            run_streamable_http(app)
    else:
        app.run(transport="stdio")


if __name__ == "__main__":
    main()
