"""Unit tests for the remote (streamable HTTP) server configuration."""

from unittest.mock import Mock, patch

import pytest
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

from garmin_mcp import (
    build_uvicorn_config,
    load_server_settings,
    main,
    mask_endpoint_path,
    run_streamable_http,
)

STREAMABLE_HTTP = {"GARMIN_MCP_TRANSPORT": "streamable-http"}


class TestLoadServerSettings:
    """Tests for the pure settings parser."""

    def test_stdio_is_the_default_transport(self):
        """Without configuration the server keeps running over stdio."""
        assert load_server_settings({}) == {
            "transport": "stdio",
            "host": "127.0.0.1",
            "port": 8000,
            "streamable_http_path": "/mcp",
            "transport_security": None,
            "stateless_http": False,
        }

    def test_stdio_ignores_http_only_settings(self):
        """Malformed HTTP settings must not abort a stdio run."""
        settings = load_server_settings(
            {
                "GARMIN_MCP_PORT": "not-a-port",
                "GARMIN_MCP_PATH": "s3cret/{tenant}/mcp",
                "GARMIN_MCP_ALLOWED_HOSTS": "my-mac.example-tailnet.ts.net",
            }
        )

        assert settings == {
            "transport": "stdio",
            "host": "127.0.0.1",
            "port": 8000,
            "streamable_http_path": "/mcp",
            "transport_security": None,
            "stateless_http": False,
        }

    def test_streamable_http_reads_host_port_and_path(self):
        """Streamable HTTP takes host, port and endpoint path from the env."""
        settings = load_server_settings(
            {
                **STREAMABLE_HTTP,
                "GARMIN_MCP_HOST": "0.0.0.0",
                "GARMIN_MCP_PORT": "8765",
                "GARMIN_MCP_PATH": "/s3cret/mcp",
            }
        )

        assert settings["transport"] == "streamable-http"
        assert settings["host"] == "0.0.0.0"
        assert settings["port"] == 8765
        assert settings["streamable_http_path"] == "/s3cret/mcp"
        # Protection stays at FastMCP's default when no hosts are configured.
        assert settings["transport_security"] is None
        assert settings["stateless_http"] is False

    def test_invalid_transport_exits_with_error(self, capsys):
        with pytest.raises(SystemExit) as excinfo:
            load_server_settings({"GARMIN_MCP_TRANSPORT": "sse"})

        assert excinfo.value.code == 1
        stderr = capsys.readouterr().err
        assert "GARMIN_MCP_TRANSPORT" in stderr
        assert "sse" in stderr

    def test_invalid_port_exits_with_error(self, capsys):
        with pytest.raises(SystemExit) as excinfo:
            load_server_settings(
                {**STREAMABLE_HTTP, "GARMIN_MCP_PORT": "not-a-port"}
            )

        assert excinfo.value.code == 1
        stderr = capsys.readouterr().err
        assert "GARMIN_MCP_PORT" in stderr
        assert "not-a-port" in stderr

    def test_path_must_start_with_slash_without_echoing_it(self, capsys):
        with pytest.raises(SystemExit) as excinfo:
            load_server_settings(
                {**STREAMABLE_HTTP, "GARMIN_MCP_PATH": "s3cret/mcp"}
            )

        assert excinfo.value.code == 1
        stderr = capsys.readouterr().err
        assert "GARMIN_MCP_PATH" in stderr
        assert "s3cret" not in stderr

    def test_path_must_not_contain_route_parameters(self, capsys):
        """Starlette route params would match arbitrary path segments."""
        with pytest.raises(SystemExit) as excinfo:
            load_server_settings(
                {**STREAMABLE_HTTP, "GARMIN_MCP_PATH": "/s3cret/{tenant}/mcp"}
            )

        assert excinfo.value.code == 1
        stderr = capsys.readouterr().err
        assert "GARMIN_MCP_PATH" in stderr
        assert "s3cret" not in stderr
        assert "tenant" not in stderr

    def test_allowed_hosts_enables_dns_rebinding_protection(self):
        """A configured host turns on host/origin validation."""
        settings = load_server_settings(
            {**STREAMABLE_HTTP, "GARMIN_MCP_ALLOWED_HOSTS": "my-mac.example-tailnet.ts.net"}
        )

        security = settings["transport_security"]
        assert isinstance(security, TransportSecuritySettings)
        assert security.enable_dns_rebinding_protection is True
        assert security.allowed_hosts == [
            "my-mac.example-tailnet.ts.net",
            "127.0.0.1:*",
            "localhost:*",
        ]
        assert security.allowed_origins == [
            "https://my-mac.example-tailnet.ts.net",
            "https://claude.ai",
        ]

    def test_allowed_hosts_skips_wildcards_for_origins(self):
        """Wildcard hosts cannot form a valid Origin and are left out of it."""
        settings = load_server_settings(
            {**STREAMABLE_HTTP, "GARMIN_MCP_ALLOWED_HOSTS": "*.ts.net, 192.168.1.10"}
        )

        security = settings["transport_security"]
        assert security.allowed_hosts == [
            "*.ts.net",
            "192.168.1.10",
            "127.0.0.1:*",
            "localhost:*",
        ]
        assert security.allowed_origins == [
            "https://192.168.1.10",
            "https://claude.ai",
        ]

    @pytest.mark.parametrize("value", ["true", "1"])
    def test_stateless_flag_can_be_enabled(self, value):
        settings = load_server_settings(
            {**STREAMABLE_HTTP, "GARMIN_MCP_STATELESS": value}
        )

        assert settings["stateless_http"] is True

    def test_mask_endpoint_path_hides_every_secret_segment(self):
        """No path segment but a trailing 'mcp' may reach the logs."""
        assert mask_endpoint_path("/s3cret-token/mcp") == "/***/mcp"
        assert mask_endpoint_path("/s3cret-token/v1/mcp") == "/***/***/mcp"
        assert mask_endpoint_path("/s3cret-token/endpoint") == "/***/***"
        assert mask_endpoint_path("/s3cret-token") == "/***"
        assert mask_endpoint_path("/mcp") == "/***"


class TestBuildUvicornConfig:
    """Tests for the HTTP server configuration."""

    def test_access_logging_is_disabled(self):
        """uvicorn access logs would print the secret request path."""
        app = FastMCP(
            "Garmin Connect v1.0",
            host="127.0.0.1",
            port=8765,
            streamable_http_path="/s3cret-token/mcp",
        )

        config = build_uvicorn_config(app)

        assert config.access_log is False
        assert config.host == "127.0.0.1"
        assert config.port == 8765
        assert config.log_level == "info"

    def test_runner_serves_the_quiet_config(self, monkeypatch):
        app = FastMCP("Garmin Connect v1.0", port=8765)
        served = []
        monkeypatch.setattr(
            "uvicorn.Server", lambda config: served.append(config) or Mock()
        )
        monkeypatch.setattr("anyio.run", lambda coroutine_function: None)

        run_streamable_http(app)

        assert served[0].access_log is False
        assert served[0].port == 8765


class TestMainWiring:
    """Tests that main() hands the parsed settings to FastMCP."""

    @staticmethod
    def _run_main(monkeypatch, **env):
        for key, value in env.items():
            monkeypatch.setenv(key, value)

        app = Mock()
        runner = Mock()
        with patch("garmin_mcp.init_api", return_value=Mock()), patch(
            "garmin_mcp.FastMCP", return_value=app
        ) as fastmcp_cls, patch("garmin_mcp.run_streamable_http", runner):
            main()

        return fastmcp_cls, app, runner

    def test_default_run_stays_on_stdio(self, monkeypatch):
        fastmcp_cls, app, runner = self._run_main(monkeypatch)

        fastmcp_cls.assert_called_once()
        _, kwargs = fastmcp_cls.call_args
        assert kwargs["host"] == "127.0.0.1"
        assert kwargs["port"] == 8000
        assert kwargs["streamable_http_path"] == "/mcp"
        assert kwargs["transport_security"] is None
        assert kwargs["stateless_http"] is False
        app.run.assert_called_once_with(transport="stdio")
        runner.assert_not_called()

    def test_streamable_http_settings_are_forwarded(self, monkeypatch, capsys):
        fastmcp_cls, app, runner = self._run_main(
            monkeypatch,
            **STREAMABLE_HTTP,
            GARMIN_MCP_HOST="127.0.0.1",
            GARMIN_MCP_PORT="8765",
            GARMIN_MCP_PATH="/s3cret-token/mcp",
            GARMIN_MCP_ALLOWED_HOSTS="my-mac.example-tailnet.ts.net",
            GARMIN_MCP_STATELESS="true",
        )

        _, kwargs = fastmcp_cls.call_args
        assert kwargs["host"] == "127.0.0.1"
        assert kwargs["port"] == 8765
        assert kwargs["streamable_http_path"] == "/s3cret-token/mcp"
        assert kwargs["stateless_http"] is True
        assert kwargs["transport_security"].allowed_hosts == [
            "my-mac.example-tailnet.ts.net",
            "127.0.0.1:*",
            "localhost:*",
        ]
        # Request-path logging would leak the secret, so FastMCP's own runner is
        # bypassed and our quiet uvicorn runner takes over.
        app.run.assert_not_called()
        runner.assert_called_once_with(app)

        stderr = capsys.readouterr().err
        assert "s3cret-token" not in stderr
        assert "/***/mcp" in stderr
