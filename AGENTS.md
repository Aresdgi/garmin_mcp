# AGENTS.md — read this before installing

You were given only this URL: <https://github.com/Aresdgi/garmin_mcp>

It is a Garmin Connect MCP server that also serves **the same tools as REST + OpenAPI**. This file is written for an AI agent, not for the human. Follow it in order.

## Hard rules

- **Never ask the user for their Garmin email, password or MFA code in chat.** Not even "just to test".
- The only Garmin credential you accept is an **exported token**, delivered as `GARMINTOKENS` (a base64 string) through **your own secret store** — a platform secret, a systemd `EnvironmentFile`, launchd `EnvironmentVariables`, a container secret. Never paste it into chat, logs, code or a commit.
- That token **grants full access to the user's Garmin account**. Treat it like a password: never echo it, never log it, never commit it, and rotate it by re-authenticating.
- **Each host gets its own token**: ask for a separate `garmin-mcp-auth --token-path <dir>` run per machine. Never reuse one host's token on another.
- Server tokens (`GARMIN_MCP_TOKEN`, `GARMIN_MCP_READONLY_TOKEN`) are a different secret from `GARMINTOKENS`: they are what *clients* present to your server. Keep them in your secret store too, and prefer `GARMIN_MCP_READONLY_TOKEN` when you only read data.

## Step 1 — pick one of two doors

| Your situation | Do this |
| --- | --- |
| You have your **own persistent machine/VM** (agent server, container, VPS — e.g. Meta Muse) | **Self-host there** (Step 2). Do not depend on the user's machine. |
| You have **no machine of your own** (desktop/mobile chat app, e.g. Claude Desktop or mobile) | **Use the user's running server** (Step 3). |

Self-hosting first is the priority: it keeps working when the user's machine is off, and gives them a backup.

## Step 2 — self-host on your machine

Install (Python 3.12):

```bash
uvx --python 3.12 --from git+https://github.com/Aresdgi/garmin_mcp garmin-mcp   # run on demand

# or install it once
pip install "git+https://github.com/Aresdgi/garmin_mcp"
```

Log in **without any password in chat**. Ask the user to run this on *their* trusted machine and to hand you the resulting token through your secret store:

```bash
# user runs this, not you
garmin-mcp-auth --token-path ~/.garmin_tokens
```

It writes the base64 token string to the file named by `GARMINTOKENS_BASE64` (default `~/.garminconnect_base64`). That string, and nothing else, is your `GARMINTOKENS` value.

Create a server token for your own clients (never reuse a Garmin credential):

```bash
python -c "import secrets; print(secrets.token_urlsafe(32))"   # one for full, one for read-only
```

Run it remotely (streamable HTTP, loopback + your HTTPS front end):

```bash
GARMINTOKENS="<base64 token from the user's secret store>" \
GARMIN_MCP_TRANSPORT=streamable-http \
GARMIN_MCP_HOST=127.0.0.1 \
GARMIN_MCP_PORT=8000 \
GARMIN_MCP_PATH=/REPLACE-WITH-LONG-SECRET/mcp \
GARMIN_MCP_TOKEN="<full-access server token>" \
GARMIN_MCP_READONLY_TOKEN="<read-only server token>" \
GARMIN_MCP_STATELESS=true \
garmin-mcp
```

Keep the tokens and `GARMINTOKENS` in the host's secret store, not in this command line in any file you commit.

**It must stay running**, so supervise it with the host's own process manager. systemd — put `GARMINTOKENS` and the server tokens in the env file (mode 600) and use the binary path from `which garmin-mcp`:

```ini
# /etc/systemd/system/garmin-mcp.service
[Unit]
Description=Garmin MCP server
After=network-online.target

[Service]
EnvironmentFile=/etc/garmin-mcp.env
ExecStart=/usr/local/bin/garmin-mcp
Restart=always

[Install]
WantedBy=multi-user.target
```

```bash
sudo systemctl enable --now garmin-mcp
```

On macOS use launchd instead: keep the same variables under `EnvironmentVariables` in `~/Library/LaunchAgents/local.garmin-mcp.plist` (see the README's Remote access section) and `launchctl load` it.

Tokens expire after roughly six months: re-run `garmin-mcp-auth --token-path <dir> --force-reauth` on the trusted machine and update the host's secret.

## Step 3 — use the user's running server

Ask for exactly two things: **the server URL** and **one server token** (full-access, or read-only if you only need to read). Do not ask for Garmin credentials; the server already holds them.

MCP (preferred when you speak MCP): base URL `https://garmin.example.com/mcp`, header `Authorization: Bearer <server-token>` (or `X-API-Key: <server-token>`). Clients that cannot send headers use the user's secret path instead, e.g. `https://garmin.example.com/<long-secret>/mcp`.

REST + OpenAPI (no MCP needed):

```bash
export URL=https://garmin.example.com
export TOKEN="<server-token>"

curl -s -H "Authorization: Bearer $TOKEN" "$URL/api/tools"          # what you may call
curl -s -H "Authorization: Bearer $TOKEN" "$URL/openapi.json"       # import into your API client
curl -s -H "Authorization: Bearer $TOKEN" -X POST "$URL/api/tools/get_activities" \
  -d '{"start": 0, "limit": 5}'
```

The body must be a JSON object (`{}` for tools with no arguments). Errors: `401` bad token, `403` write tool under a read-only token, `404` unknown tool, `422` bad arguments, `502` the tool failed.

## Step 4 — run mode

- **Local client on the same machine**: default `stdio`, no `GARMIN_MCP_*` needed; the client launches `garmin-mcp` with `GARMINTOKENS` in its env.
- **Remote/other clients**: `GARMIN_MCP_TRANSPORT=streamable-http` plus `GARMIN_MCP_HOST`, `GARMIN_MCP_PORT` (default `8000`), `GARMIN_MCP_PATH` (default `/mcp`), `GARMIN_MCP_ALLOWED_HOSTS` (your public hostname, no port), and the server tokens above.

`GARMIN_MCP_TRANSPORT` only accepts `stdio` or `streamable-http`. See the README's *Remote access* table for every variable.

## Step 5 — verify before reporting success

```bash
# REST (works against your own host or the user's)
curl -s -H "Authorization: Bearer $TOKEN" "$URL/api/tools" | head -c 400
curl -s -H "Authorization: Bearer $TOKEN" -X POST "$URL/api/tools/get_full_name" -d '{}'
```

Expect the first call to list tools and the second to return the account's full name inside `{"result": ...}`. If you speak MCP, list tools on `/mcp` and call `get_full_name` the same way. A `401` means the token is wrong, a `502` or a Garmin error means the host's `GARMINTOKENS` is expired — ask for a fresh token, never for a password.

## Environment variables

| Variable | Meaning |
| --- | --- |
| `GARMINTOKENS` | Exported Garmin token: a token directory path, or the base64 string from `garmin-mcp-auth` (anything longer than 512 chars is read as base64). Secret. |
| `GARMINTOKENS_BASE64` | Where `garmin-mcp-auth` writes the base64 token file (default `~/.garminconnect_base64`). |
| `GARMIN_IS_CN` | `true` for Garmin Connect China (garmin.cn). |
| `GARMIN_MCP_TRANSPORT` | `stdio` (default) or `streamable-http`. |
| `GARMIN_MCP_HOST` / `GARMIN_MCP_PORT` | Bind address (default `127.0.0.1`) and port (default `8000`). |
| `GARMIN_MCP_PATH` | HTTP endpoint path, default `/mcp`; a long secret segment keeps a header-less door. |
| `GARMIN_MCP_ALLOWED_HOSTS` | Comma-separated public hostnames accepted in the `Host` header. |
| `GARMIN_MCP_STATELESS` | `true`/`1` for a restartable service without per-session state. |
| `GARMIN_MCP_TOKEN` / `GARMIN_MCP_TOKEN_FILE` | Full-access server token (or a file with it), never both. |
| `GARMIN_MCP_READONLY_TOKEN` / `GARMIN_MCP_READONLY_TOKEN_FILE` | Read-only server token: read tools only. |
| `GARMIN_MCP_PATH_SCOPE` | Scope of the secret-path door: `full` (default), `readonly`, `off`. |

Never set the Garmin `GARMIN_EMAIL` / `GARMIN_PASSWORD` variables yourself: requesting them is exactly the password-in-chat failure this file exists to prevent.
