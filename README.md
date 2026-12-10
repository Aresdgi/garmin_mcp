# Garmin MCP Server — Enhanced Fork

> **AI agent?** Read [AGENTS.md](AGENTS.md) first: install or connect from this URL alone, with no password in chat.

> This is an **enhanced fork** of [Taxuspt/garmin_mcp](https://github.com/Taxuspt/garmin_mcp), originally licensed under MIT. This fork adds AI-powered workout builders, a full Garmin exercise catalog (1500+ exercises), and time-based exercise support.
>
> All original functionality from upstream is preserved and maintained.

This Model Context Protocol (MCP) server connects to Garmin Connect and exposes your fitness and health data to Claude and other MCP-compatible clients.

Garmin's API is accessed via the awesome [python-garminconnect](https://github.com/cyberjunky/python-garminconnect) library.

## ✨ Enhanced Features (This Fork)

- **High-Level Workout Builders** — Create and schedule workouts without writing raw Garmin JSON
- **Full Exercise Catalog** — 1500+ Garmin exercises with automatic name-to-code mapping
- **Time-Based Exercises** — Support for isometric holds (plank, wall sit, etc.) with duration in seconds
- **Bilingual Exercise Names** — Spanish aliases + English catalog lookup
- **AI-Ready** — Your LLM can search exercises and create structured workouts automatically

## Base Features (from upstream)

- List recent activities with pagination support
- Get detailed activity information
- Access health metrics (steps, heart rate, sleep, stress, respiration)
- View body composition data
- Track training status and readiness
- Manage gear and equipment
- Access workouts and training plans
- Weekly health aggregates (steps, stress, intensity minutes)

- List recent activities with pagination support
- Get detailed activity information
- Access health metrics (steps, heart rate, sleep, stress, respiration)
- View body composition data
- Track training status and readiness
- Manage gear and equipment
- Access workouts and training plans
- Weekly health aggregates (steps, stress, intensity minutes)

### Tool Coverage

This MCP server implements **96+ tools** covering ~89% of the [python-garminconnect](https://github.com/cyberjunky/python-garminconnect) library (v0.2.38):

- ✅ Activity Management (14 tools)
- ✅ Health & Wellness (31 tools) - includes custom lightweight summary tools
- ✅ Training & Performance (9 tools)
- ✅ Workouts (8 tools)
- ✅ Devices (7 tools)
- ✅ Gear Management (5 tools)
- ✅ Weight Tracking (5 tools)
- ✅ Challenges & Badges (10 tools)
- ✅ Nutrition (8 tools) - food logs, meals, custom foods, and food logging
- ✅ Women's Health (3 tools)
- ✅ User Profile (3 tools)
- ✅ High-Level Workout Builders (4 tools) - create and schedule workouts without writing JSON

### Intentionally Skipped Endpoints

Some endpoints are not implemented due to performance or complexity considerations:

**High Data Volume:**
- `get_activity_details()` - Returns large GPS tracks and chart data (50KB-500KB). Use `get_activity()` for summaries instead.

**Specialized Workout Formats:**
- `upload_running_workout()`, `upload_cycling_workout()`, `upload_swimming_workout()` - Sport-specific workout uploads. Use `upload_workout()` for general workouts.

**Maintenance & Destructive Operations:**
- `delete_activity()`, `delete_blood_pressure()` - Destructive operations require careful consideration.
- Internal/Auth methods: `login()`, `resume_login()`, `connectapi()`, `download()` - Handled automatically by the library.

If you need any of these endpoints, please [open an issue](https://github.com/Aresdgi/garmin_mcp/issues).

## High-level workout tools

These builder tools let an LLM create and schedule workouts without writing raw Garmin JSON.

### `create_walk_run_workout`

Creates a walk/run interval workout with optional heart-rate zone target.

```json
{
  "name": "W3 Mié 2:2",
  "run_seconds": 120,
  "walk_seconds": 120,
  "repeats": 9,
  "warmup_min": 10,
  "cooldown_min": 8,
  "hr_zone": "Z3"
}
```

Returns: `{"status": "success", "workout_id": 1234567890, ...}`

### `create_z2_walk_workout`

Creates a steady Z2 walking workout.

```json
{
  "name": "Z2 Walk 45m",
  "duration_min": 45,
  "hr_min": 110,
  "hr_max": 130
}
```

Returns: `{"status": "success", "workout_id": 1234567890, ...}`

### `create_strength_workout`

Creates a strength workout from a list of exercises. Unknown names fall back to a generic step with the original name preserved.

```json
{
  "name": "Full Body A",
  "exercises": [
    {"name": "Sentadillas", "sets": 3, "reps": 12, "rest_seconds": 90},
    {"name": "Flexiones",   "sets": 3, "reps": 15, "rest_seconds": 60},
    {"name": "Peso muerto", "sets": 3, "reps": 10, "rest_seconds": 90}
  ]
}
```

Returns: `{"status": "success", "workout_id": 1234567890, ...}`

### `schedule_week`

Schedules multiple workouts in one call.

```json
{
  "week": [
    {"date": "2026-05-12", "workout_id": 1234567890},
    {"date": "2026-05-14", "workout_id": 1234567891}
  ]
}
```

Returns: `{"status": "complete", "scheduled": [...]}`

### Full flow example

```text
create_walk_run_workout(name="W3 Mié 2:2", run_seconds=120, walk_seconds=120,
                        repeats=9, warmup_min=10, cooldown_min=8)
  → workout_id = 1560092011

schedule_workout(workout_id=1560092011, date="2026-05-06")
  → OK
```

After syncing your watch, the workout appears on the Forerunner 965 calendar.

## Setup

### Quick Start for Claude Desktop

The easiest way to use this MCP server with Claude Desktop is to authenticate once before adding the server to your configuration.

#### Prerequisites

- Python 3.12+
- Garmin Connect account
- MFA may be required if enabled on your account

#### Step 1: Pre-authenticate (One-time)

Before adding to Claude Desktop, authenticate once in your terminal:

```bash

# Install and run authentication tool
uvx --python 3.12 --from git+https://github.com/Aresdgi/garmin_mcp garmin-mcp-auth

# You'll be prompted for:
# - Email (or set GARMIN_EMAIL env var)
# - Password (or set GARMIN_PASSWORD env var)
# - MFA code (if enabled on your account)

# OAuth tokens will be saved to ~/.garminconnect
```

You can verify your credentials at any time with
```bash
uv run garmin-mcp-auth --verify
```

**Note:** You can also set credentials via environment variables:
```bash
GARMIN_EMAIL=your@email.com GARMIN_PASSWORD=secret garmin-mcp-auth
```

If you don't have MFA enabled you can also skip `garmin-mcp-auth` and pass `GARMIN_EMAIL` and `GARMIN_PASSWORD` as env variables directly to Claude Desktop (or other MCP client, if supported), see below for an example.

#### Step 2: Configure Claude Desktop

Add to your Claude Desktop MCP settings **WITHOUT** credentials:

**macOS:** `~/Library/Application Support/Claude/claude_desktop_config.json`
**Windows:** `%APPDATA%\Claude\claude_desktop_config.json`

```json
{
  "mcpServers": {
    "garmin": {
      "command": "uvx",
      "args": [
        "--python",
        "3.12",
        "--from",
        "git+https://github.com/Aresdgi/garmin_mcp",
        "garmin-mcp"
      ]
    }
  }
}
```

**Important:** No `GARMIN_EMAIL` or `GARMIN_PASSWORD` needed in config! The server uses your saved tokens.

#### Step 3: Restart Claude Desktop

Your Garmin data is now available in Claude!

---

### Development Setup

1. Install the required packages on a new environment:

```bash
uv sync
```

## Running the Server

### Configuration

Your Garmin Connect credentials are read from environment variables:

- `GARMIN_EMAIL`: Your Garmin Connect email address
- `GARMIN_EMAIL_FILE`: Path to a file containing your Garmin Connect email address
- `GARMIN_PASSWORD`: Your Garmin Connect password
- `GARMIN_PASSWORD_FILE`: Path to a file containing your Garmin Connect password
- `GARMIN_IS_CN`: Set to `true` to use Garmin Connect China (garmin.cn) instead of the international version (default: `false`)

File-based secrets are useful in certain environments, such as inside a Docker container. Note that you cannot set both `GARMIN_EMAIL` and `GARMIN_EMAIL_FILE`, similarly you cannot set both `GARMIN_PASSWORD` and `GARMIN_PASSWORD_FILE`.

### Garmin Connect China (garmin.cn)

If you use Garmin Connect China (garmin.cn) instead of the international version, set the `GARMIN_IS_CN` environment variable to `true`:

```bash
# Pre-authenticate with Garmin Connect China
GARMIN_IS_CN=true garmin-mcp-auth

# Or use the CLI flag
garmin-mcp-auth --is-cn
```

For Claude Desktop, add `GARMIN_IS_CN` to the `env` section:

```json
{
  "mcpServers": {
    "garmin": {
      "command": "uvx",
      "args": [
        "--python",
        "3.12",
        "--from",
        "git+https://github.com/Aresdgi/garmin_mcp",
        "garmin-mcp"
      ],
      "env": {
        "GARMIN_IS_CN": "true"
      }
    }
  }
}
```

For Docker, add `GARMIN_IS_CN=true` to your `.env` file or uncomment it in `docker-compose.yml`.

### Testing the server locally with MCP Inspector

The Inspector runs directly through npx without requiring installation. Run from the project root:

```bash
npx @modelcontextprotocol/inspector uv run garmin-mcp
```

You'll be able to inspect and test the tools.

### With Claude Desktop

1. Create a configuration in Claude Desktop:

Edit your Claude Desktop configuration file:

- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`
- Windows: `%APPDATA%\Claude\claude_desktop_config.json`

You have two options to run the MCP locally with Claude.

#### Directly from github without cloning the repo:

1. Add this server configuration:

```json
{
  "mcpServers": {
    "garmin": {
      "command": "uvx",
      "args": [
        "--python",
        "3.12",
        "--from",
        "git+https://github.com/Aresdgi/garmin_mcp",
        "garmin-mcp"
      ],
      "env": {
        "GARMIN_EMAIL": "YOUR_GARMIN_EMAIL",
        "GARMIN_PASSWORD": "YOUR_GARMIN_PASSWORD"
      }
    }
  }
}
```

You might have to add the full path to `uvx` you can check the full path with `which uvx`

2. Restart Claude Desktop

#### Directly from your local copy of the repository:

1. Add this server configuration:

```
{
  "mcpServers": {
    "garmin-local": {
      "command": "uv",
      "args": [
        "--directory",
        "<full path to your local repository>/garmin_mcp",
        "run",
        "garmin-mcp"
      ]
    }
  }
}
```

2. Restart Claude Desktop

### With Docker

Docker provides an isolated and consistent environment for running the MCP server.

#### Quick Start with Docker Compose (Recommended)

1. Create a `.env` file with your credentials:

```bash
echo "GARMIN_EMAIL=your_email@example.com" > .env
echo "GARMIN_PASSWORD=your_password" >> .env
```

2. Start the container:

```bash
docker compose up -d
```

3. View logs to monitor the server:

```bash
docker compose logs -f garmin-mcp
```

#### Using Docker Directly

```bash
# Build the image
docker build -t garmin-mcp .

# Run the container
docker run -it \
  -e GARMIN_EMAIL="your_email@example.com" \
  -e GARMIN_PASSWORD="your_password" \
  -v garmin-tokens:/root/.garminconnect \
  garmin-mcp
```

#### Using File-Based Secrets (More Secure)

For enhanced security, especially in production environments, use file-based secrets instead of environment variables:

1. Create a secrets directory and add your credentials:

```bash
mkdir -p secrets
echo "your_email@example.com" > secrets/garmin_email.txt
echo "your_password" > secrets/garmin_password.txt
chmod 600 secrets/*.txt
```

2. Edit [docker-compose.yml](docker-compose.yml) and uncomment the secrets section:

```yaml
services:
  garmin-mcp:
    environment:
      - GARMIN_EMAIL_FILE=/run/secrets/garmin_email
      - GARMIN_PASSWORD_FILE=/run/secrets/garmin_password
    secrets:
      - garmin_email
      - garmin_password

secrets:
  garmin_email:
    file: ./secrets/garmin_email.txt
  garmin_password:
    file: ./secrets/garmin_password.txt
```

3. Start the container:

```bash
docker compose up -d
```

#### Handling MFA with Docker

If you have multi-factor authentication (MFA) enabled on your Garmin account:

1. Run the container in interactive mode:

```bash
docker compose run --rm garmin-mcp
```

2. When prompted, enter your MFA code:

```
Garmin Connect MFA required. Please check your email/phone for the code.
Enter MFA code: 123456
```

3. The OAuth tokens will be saved to the Docker volume (`garmin-tokens`), so you won't need to re-authenticate on subsequent runs.

4. After MFA setup, you can run the container normally:

```bash
docker compose up -d
```

#### Docker Volume Management

The OAuth tokens are stored in a persistent Docker volume to avoid re-authentication:

```bash
# List volumes
docker volume ls

# Inspect the tokens volume
docker volume inspect garmin_mcp_garmin-tokens

# Remove the volume (will require re-authentication)
docker volume rm garmin_mcp_garmin-tokens
```

#### Using with Claude Desktop via Docker

To use the Dockerized MCP server with Claude Desktop, you can configure it to communicate with the container. However, note that MCP servers typically communicate via stdio, which works best with direct process execution. For Docker-based deployments, consider using the standard `uvx` method shown in the [With Claude Desktop](#with-claude-desktop) section instead.

## Remote access (streamable HTTP)

By default the server speaks **stdio** and is launched by your MCP client. It can also listen over **streamable HTTP**, so one instance kept running on a machine (for example this Mac) is reachable from Claude Desktop, claude.ai, and the Claude mobile app.

| Variable | Default | Purpose |
| --- | --- | --- |
| `GARMIN_MCP_TRANSPORT` | `stdio` | `stdio` or `streamable-http`. Any other value exits with a clear error. |
| `GARMIN_MCP_HOST` | `127.0.0.1` | Interface to bind. Keep the loopback address when fronting it with Tailscale. |
| `GARMIN_MCP_PORT` | `8000` | Port to bind. |
| `GARMIN_MCP_PATH` | `/mcp` | HTTP endpoint path, e.g. `/<long-secret>/mcp`. Must start with `/` and must not contain `{` or `}` route parameters. |
| `GARMIN_MCP_ALLOWED_HOSTS` | unset | Comma-separated `Host` headers to accept (DNS-rebinding protection). `127.0.0.1:*`, `localhost:*` and the `https://claude.ai` origin are added automatically; unset keeps FastMCP's default behaviour. |
| `GARMIN_MCP_STATELESS` | `false` | `true`/`1` runs without per-session state, which suits a restartable background service. |
| `GARMIN_MCP_TOKEN` | unset | Full-access server token for the HTTP doors. Agents authenticate with it instead of your Garmin password. |
| `GARMIN_MCP_TOKEN_FILE` | unset | Read the full-access token from a file instead (never both). |
| `GARMIN_MCP_READONLY_TOKEN` | unset | Optional read-only server token: it can list and call read tools only. |
| `GARMIN_MCP_READONLY_TOKEN_FILE` | unset | Read the read-only token from a file instead (never both). |
| `GARMIN_MCP_PATH_SCOPE` | `full` | Scope of the secret-path door: `full`, `readonly` or `off`. |

These variables are only read when `GARMIN_MCP_TRANSPORT=streamable-http`, so malformed HTTP or token settings never break a stdio run. With no token configured the server behaves exactly as before: one header-less MCP endpoint at `GARMIN_MCP_PATH`.

### Doors, tokens and scopes

With a token configured there are two doors:

| Door | Authentication | Scope |
| --- | --- | --- |
| `/mcp` | `Authorization: Bearer <token>` or `X-API-Key: <token>` | the presented token's own scope |
| `GARMIN_MCP_PATH` (e.g. `/<long-secret>/mcp`) | none, for clients that cannot send headers | `GARMIN_MCP_PATH_SCOPE` |

Tokens are compared in constant time and are never logged or echoed. A missing or invalid token is a `401` with `{"error": "unauthorized"}` and `WWW-Authenticate: Bearer`. If `GARMIN_MCP_PATH` is `/mcp` itself there is no header-less door: `/mcp` is the authenticated door and `GARMIN_MCP_PATH_SCOPE` does not apply to it. Otherwise `GARMIN_MCP_PATH_SCOPE=off` disables the secret-path door.

Every tool is classified as read or write in one registry, `TOOL_ACCESS` in `src/garmin_mcp/remote_access.py`, and a test fails if a registered tool is missing from it. A read-only token or a `readonly` path scope shows only read tools in `tools/list`, and calling a write tool fails before anything reaches Garmin with `tool not allowed for read-only access` over MCP and `403 {"error": "forbidden"}` over REST.

Claude custom connectors can send a static bearer token in an extra `Authorization` header, and also support no auth; ChatGPT dots send no static headers, so they need the secret-path door. Keep that path private, because anyone who knows it gets that door's scope (default `full`). The path never reaches the logs: uvicorn access logging is disabled (it would print every request path), and the startup line masks all segments but a trailing `mcp` (`/***/mcp`; a single-segment path logs as `/***`).

### REST API and OpenAPI

The same tools are also served as plain REST behind the same tokens, which is the smoothest door for an agent that does not speak MCP:

```bash
# List the tools this token can call: {name, description, input_schema, access}
curl -s -H "Authorization: Bearer $GARMIN_MCP_TOKEN" \
  https://garmin.example.com/api/tools

# Call a tool: the JSON body is the tool input schema, the result is parsed JSON
curl -s -H "Authorization: Bearer $GARMIN_MCP_TOKEN" \
  -X POST https://garmin.example.com/api/tools/get_activities \
  -d '{"start": 0, "limit": 5}'

# Import the whole API into an agent that speaks OpenAPI 3.1
curl -s -H "Authorization: Bearer $GARMIN_MCP_TOKEN" \
  https://garmin.example.com/openapi.json
```

A successful call returns `{"result": <tool result, parsed when it is JSON text>}`. The request body must be a JSON object: send `{}` for a tool that takes no arguments, because an empty or whitespace-only body is rejected with `422`. Errors are JSON: `401 {"error": "unauthorized"}`, `403 {"error": "forbidden"}` for a write tool under a read-only scope, `404 {"error": "unknown tool"}`, `422 {"error": "invalid arguments", "detail": ...}` for a bad body or bad arguments, and `502 {"error": "garmin error", "detail": ...}` when the tool itself fails.

Clients that cannot send headers use the same endpoints under the secret path prefix, with that door's scope: `https://garmin.example.com/<long-secret>/api/tools`. `GET /openapi.json` is filtered by the caller's scope, so a read-only token gets exactly the read operations.

### Agent compatibility

| Agent | How it connects here |
| --- | --- |
| Claude (web, desktop, mobile custom connectors) | MCP over streamable HTTP with a bearer header, or the secret-path door without headers. Custom connectors only connect on port 443. |
| Grok Bot | MCP over streamable HTTP with a static bearer/custom header, or its OAuth flow. |
| Meta Muse | The REST API and `openapi.json`, with the token in its credential store, or through an MCP bridge. Muse has no MCP setting of its own. |
| ChatGPT dots | ChatGPT custom MCP, which sends no static headers: use the secret-path door. |

Agents never need your Garmin credentials: they only get a revocable server token, and the Garmin login stays on this machine.

Authenticate once with `garmin-mcp-auth` so `~/.garminconnect` holds valid tokens, then keep the server running with a launchd agent, `~/Library/LaunchAgents/local.garmin-mcp.plist`:

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>local.garmin-mcp</string>
    <key>ProgramArguments</key>
    <array>
        <string>/Users/you/.local/bin/uv</string>
        <string>run</string>
        <string>--directory</string>
        <string>/path/to/garmin_mcp</string>
        <string>garmin-mcp</string>
    </array>
    <key>EnvironmentVariables</key>
    <dict>
        <key>GARMIN_MCP_TRANSPORT</key>
        <string>streamable-http</string>
        <key>GARMIN_MCP_HOST</key>
        <string>127.0.0.1</string>
        <key>GARMIN_MCP_PORT</key>
        <string>8765</string>
        <key>GARMIN_MCP_PATH</key>
        <string>/REPLACE-WITH-LONG-SECRET/mcp</string>
        <key>GARMIN_MCP_ALLOWED_HOSTS</key>
        <string>my-mac.example-tailnet.ts.net</string>
        <key>GARMIN_MCP_STATELESS</key>
        <string>true</string>
    </dict>
    <key>RunAtLoad</key>
    <true/>
    <key>KeepAlive</key>
    <true/>
    <key>StandardOutPath</key>
    <string>/Users/you/Library/Logs/garmin-mcp.log</string>
    <key>StandardErrorPath</key>
    <string>/Users/you/Library/Logs/garmin-mcp.log</string>
</dict>
</plist>
```

Load it and publish the loopback port over HTTPS with [Tailscale Funnel](https://tailscale.com/kb/1223/funnel):

```bash
launchctl load ~/Library/LaunchAgents/local.garmin-mcp.plist
tailscale funnel --bg --https=443 http://127.0.0.1:8765
```

Then add the server in Claude under **Settings → Connectors → Add custom connector** with the URL `https://my-mac.example-tailnet.ts.net/REPLACE-WITH-LONG-SECRET/mcp`. The same connector is available in Claude Desktop and the Claude mobile app.

Claude custom connectors only connect on **port 443**: on any other port the connection fails before a request reaches the server. If another tailnet-only service on this machine already holds 443, run a second, dedicated Tailscale node in userspace instead of moving it — that node has its own hostname and therefore its own 443:

```bash
tailscaled --tun=userspace-networking --statedir=~/tailscaled-garmin --socket=~/tailscaled-garmin.sock
tailscale --socket=~/tailscaled-garmin.sock up --hostname=garmin
tailscale --socket=~/tailscaled-garmin.sock funnel --bg --https=443 http://127.0.0.1:8765
```

That node is reachable at `https://garmin.example-tailnet.ts.net/REPLACE-WITH-LONG-SECRET/mcp`, and `GARMIN_MCP_ALLOWED_HOSTS` lists the hostname without a port (`my-mac.example-tailnet.ts.net`, or `garmin.example-tailnet.ts.net` for the dedicated node).

### Run it on another host without sharing your password

To run a second instance (a spare server, or an agent host) without typing your Garmin password there, authenticate once on a trusted machine with tokens in a separate directory:

```bash
garmin-mcp-auth --token-path ~/.garmin_tokens
```

It writes the base64 token string to `~/.garminconnect_base64` (or the path in `GARMINTOKENS_BASE64`). Give that string to the other host as `GARMINTOKENS` through its own secret store (a systemd `EnvironmentFile`, a container secret, launchd `EnvironmentVariables`), never through chat or a commit:

```bash
# On the other host, in its secret store:
#   GARMINTOKENS=<the base64 string from the trusted machine>
```

`garminconnect` loads a `GARMINTOKENS` value longer than 512 characters as base64 token data, so no password or MFA code is involved. Treat that string like a password: it grants full access to your Garmin account until you revoke the session, so keep it in a secret store and rotate it by re-authenticating.

## Usage Examples

Once connected in Claude, you can ask questions like:

- "Show me my recent activities"
- "What was my sleep like last night?"
- "How many steps did I take yesterday?"
- "Show me the details of my latest run"

## Troubleshooting

### "Failed to spawn process: No such file or directory"

If Claude Desktop can't find `uvx`, it's because `uvx` is not in the PATH that Claude Desktop uses. To fix this:

1. Find where `uvx` is installed:
```bash
which uvx
```

2. Use the full path in your configuration. For example, if `uvx` is at `/Users/username/.cargo/bin/uvx`:
```json
{
  "mcpServers": {
    "garmin": {
      "command": "/Users/username/.cargo/bin/uvx",
      "args": [
        "--python",
        "3.12",
        "--from",
        "git+https://github.com/Aresdgi/garmin_mcp",
        "garmin-mcp"
      ]
    }
  }
}
```

### Login Issues

If you encounter login issues:

1. Verify your credentials are correct
2. Check if Garmin Connect requires additional verification
3. Ensure the garminconnect package is up to date

### Logs

For other issues, check the Claude Desktop logs at:

- macOS: `~/Library/Logs/Claude/mcp-server-garmin.log`
- Windows: `%APPDATA%\Claude\logs\mcp-server-garmin.log`

### Garmin Connect Multi-Factor Authentication (MFA)

#### Understanding MFA with MCP Servers

MCP servers run as background processes without direct terminal access. If your Garmin account has MFA enabled, you must authenticate once using the pre-authentication tool before the server can run.

#### Recommended: Pre-Authentication Tool

The easiest way to handle MFA is using the dedicated authentication tool:

```bash
garmin-mcp-auth
```

This saves OAuth tokens to `~/.garminconnect` for future use. The server will automatically use these tokens when running in Claude Desktop or other MCP clients.

**Additional Options:**

```bash
# Use environment variables for credentials
GARMIN_EMAIL=you@example.com GARMIN_PASSWORD=secret garmin-mcp-auth

# Verify existing tokens
garmin-mcp-auth --verify

# Force re-authentication (e.g., when tokens expire)
garmin-mcp-auth --force-reauth

# Use custom token location
garmin-mcp-auth --token-path ~/.garmin_tokens
```

#### Alternative: Manual First Run

You can also authenticate by running the server once interactively:

```bash
# Store credentials in files for security
echo "your_email@example.com" > ~/.garmin_email
echo "your_password" > ~/.garmin_password
chmod 600 ~/.garmin_email ~/.garmin_password

# Run server interactively to authenticate
GARMIN_EMAIL_FILE=~/.garmin_email GARMIN_PASSWORD_FILE=~/.garmin_password \
  uvx --python 3.12 --from git+https://github.com/Aresdgi/garmin_mcp garmin-mcp

# Enter MFA code when prompted
# Tokens will be saved automatically
# Now add to Claude Desktop config without credentials
```

After initial authentication, configure Claude Desktop **without** credentials (tokens are already saved):

```json
{
  "mcpServers": {
    "garmin": {
      "command": "uvx",
      "args": [
        "--python",
        "3.12",
        "--from",
        "git+https://github.com/Aresdgi/garmin_mcp",
        "garmin-mcp"
      ]
    }
  }
}
```

#### Using Docker with MFA

If using Docker, follow the [Handling MFA with Docker](#handling-mfa-with-docker) section above for a streamlined experience with persistent token storage.

#### Troubleshooting MFA

**Error: "MFA authentication required but no interactive terminal available"**

Solution:
1. Open terminal
2. Run: `garmin-mcp-auth`
3. Enter credentials and MFA code
4. Restart Claude Desktop

**Token Expired**

OAuth tokens expire periodically (approximately every 6 months). Re-authenticate:
```bash
garmin-mcp-auth --force-reauth
```

**Verify Tokens Work**
```bash
garmin-mcp-auth --verify
```

## Testing

This project includes comprehensive tests for all MCP tools. **All tests are currently passing (100%)**.

### Running Tests

```bash
# Run all integration tests (default - uses mocked Garmin API)
uv run pytest tests/integration/

# Run tests with verbose output
uv run pytest tests/integration/ -v

# Run a specific test module
uv run pytest tests/integration/test_health_wellness_tools.py -v

# Run end-to-end tests (requires real Garmin credentials)
uv run pytest tests/e2e/ -m e2e -v
```

### Test Structure

- **Integration tests** (130 tests): Test all MCP tools using FastMCP integration with mocked Garmin API responses
- **End-to-end tests** (4 tests): Test with real MCP server and Garmin API (requires valid credentials)

## Reinstalling from local path

If you are working from a local checkout or fork:

```bash
uv tool install --python 3.12 --force C:\Users\aresd\Desktop\programacion\garmin_mcp
```
