# Changelog

All notable changes to this enhanced fork will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

### Added

- **Remote access over streamable HTTP** — Set `GARMIN_MCP_TRANSPORT=streamable-http` to serve the MCP endpoint on `GARMIN_MCP_HOST:GARMIN_MCP_PORT` at `GARMIN_MCP_PATH`, so one always-running instance is reachable from Claude Desktop, claude.ai, and the Claude mobile app as a custom connector (for example through Tailscale Funnel). stdio remains the default. Optional `GARMIN_MCP_ALLOWED_HOSTS` enables DNS-rebinding protection for the public host, and `GARMIN_MCP_STATELESS=true` runs without per-session state.
- **Server tokens and read-only scope** — `GARMIN_MCP_TOKEN` (full access) and `GARMIN_MCP_READONLY_TOKEN` (read-only), plus `*_FILE` variants, authenticate the HTTP doors with `Authorization: Bearer` or `X-API-Key`, so agents never need your Garmin credentials. A plain `/mcp` endpoint takes the presented token's scope, while `GARMIN_MCP_PATH` keeps working without headers for clients that cannot send them, scoped by the new `GARMIN_MCP_PATH_SCOPE=full|readonly|off`. With a read-only token or scope, `tools/list` shows only read tools and write calls fail before reaching Garmin.
- **REST API and OpenAPI document** — `GET /api/tools` lists `{name, description, input_schema, access}` for the caller's scope, `POST /api/tools/{name}` calls a tool and returns `{"result": ...}` with JSON-text results parsed, and `GET /openapi.json` returns a valid OpenAPI 3.1 document with one operation per visible tool. REST uses the same tokens, and header-less clients can use the same paths under the secret-path prefix (`/<secret>/api/tools`).
- **Agent access docs** — the README "Remote access" section documents tokens, scopes, both doors, REST/OpenAPI with curl examples, a compatibility table (Claude, Grok Bot, Meta Muse, ChatGPT dots), and how to run a second host from an exported `GARMINTOKENS` base64 token instead of sharing your Garmin password.

### Fixed

- **`mcp<2` upper bound** — `pyproject.toml` declared `mcp>=1.23.0` with no upper bound, so a fresh install without a lockfile (for example `uvx --from git+https://github.com/Aresdgi/garmin_mcp garmin-mcp`) resolved `mcp` 2.x, whose API this code does not use: `mcp.server.fastmcp`, `FastMCP.streamable_http_app()` and `app._mcp_server` are 1.x-only, so the server failed at import/startup. The requirement is now `mcp>=1.23.0,<2`.

### Security

- Tokens are compared in constant time and never logged or echoed; a missing or invalid token is a `401` with `{"error": "unauthorized"}` and `WWW-Authenticate: Bearer`, and REST errors never include the token or the secret path.
- Every registered tool is classified read or write in one explicit registry (`TOOL_ACCESS`), and a unit test fails if any registered tool is unclassified, so the read-only scope cannot silently let a write through.
- The streamable HTTP server disables uvicorn access logging and logs the endpoint with every path segment masked except a trailing `mcp` (`/***/mcp`, `/***` for single-segment paths), so the secret path never reaches the logs.
- `GARMIN_MCP_PATH` must start with `/` and must not contain `{`/`}` route parameters; errors never echo the supplied value.
- `GARMIN_MCP_HOST`/`PORT`/`PATH`/`ALLOWED_HOSTS` are validated only for the streamable-http transport, so malformed HTTP settings cannot abort a stdio run.

## [0.3.0] - 2026-05-07

### Added

- **183 Spanish exercise aliases** — Comprehensive mapping of common gym exercise names in Spanish to Garmin's internal codes. Covers all major movement patterns:
  - Sentadillas/Squats (18 aliases including variations)
  - Press banca/Bench press (8 aliases)
  - Peso muerto/Deadlift (8 aliases)
  - Dominadas/Pull-ups (8 aliases)
  - Flexiones/Push-ups (10 aliases)
  - Curl bíceps/Bicep curls (9 aliases)
  - Zancadas/Lunges (7 aliases)
  - Plancha/Planks (9 aliases)
  - Abdominales/Crunches (8 aliases)
  - Press militar/Shoulder press (6 aliases)
  - Remo/Rows (10 aliases)
  - Hip thrust/Glute bridges (6 aliases)
  - Plus: Cardio, Olympic lifts, stretches, and more
- Your AI assistant can now recommend exercises in **natural Spanish gym language** and they will automatically map to Garmin's official codes.
- **Fuzzy matching** — If an exact Spanish alias is not found, the system now performs intelligent keyword matching against the English catalog, translating common Spanish gym terms to English. For example:
  - "curl de bíceps inclinado" → matches an incline curl exercise
  - "peso muerto rumano" → matches a Romanian deadlift
  - "sentadilla con barra" → matches a barbell squat

### Enhanced

- **`EXERCISE_CATALOG_ES`** — Expanded from 9 to 183 entries, covering the vast majority of exercises used in typical strength training programs.

## [0.2.0] - 2026-05-07

### Added

- **Full Garmin Exercise Catalog** — Downloaded and integrated the official Garmin Connect exercise catalog (1500+ exercises across 47 categories). Exercises are automatically mapped to Garmin's internal `category` + `exerciseName` codes so workouts display real names and icons on Garmin watches.
- **`search_exercises` MCP tool** — Search the exercise catalog by partial name. Returns exact English names and Garmin codes, making it easy for AI assistants to find the right exercise.
- **Time-based exercise support** — Exercises can now use `duration_seconds` instead of `reps` for isometric holds (plank, wall sit, etc.). Garmin uses `conditionTypeKey: "time"` with the value in seconds.
- **Bilingual exercise lookup** — Supports both Spanish aliases ("Sentadillas" → SQUAT/SQUAT) and English catalog names ("Barbell Bench Press" → BENCH_PRESS/BARBELL_BENCH_PRESS).
- **Data directory** — Added `src/garmin_mcp/data/garmin_exercises.json` with the complete catalog.

### Enhanced

- **`create_strength_workout`** — Now automatically looks up exercises in the catalog before falling back to generic text. If the exercise name is found, Garmin displays the official name and icon.
- **`build_strength_json`** — Supports optional `duration_seconds` field per exercise for time-based training.

### Technical

- Discovered Garmin's public exercise catalog endpoint: `https://connect.garmin.com/web-data/exercises/Exercises.json`
- Discovered translation endpoint: `https://connect.garmin.com/web-translations/exercise_types/exercise_types.properties`
- Validated exercise codes by creating live workouts via API and verifying Garmin preserves the mappings.

## [0.1.0] - 2026-05-07 (Base from upstream)

### Added

- **High-level workout builders** — 4 MCP tools that construct Garmin Connect JSON internally:
  - `create_walk_run_workout` — Walk/run intervals with HR zone targeting
  - `create_z2_walk_workout` — Steady Z2 walking with absolute HR range
  - `create_strength_workout` — Strength circuit from exercise list
  - `schedule_week` — Bulk-schedule multiple workouts
- Fixed `sportTypeId` mappings via live API probing (strength_training = 5, walking = 12)
- Unit tests with POC snapshot validated against Garmin Connect live API

---

## About This Fork

This is an **enhanced fork** of [Taxuspt/garmin_mcp](https://github.com/Taxuspt/garmin_mcp), originally licensed under MIT. The original project provides excellent base MCP tools for Garmin Connect. This fork adds workout automation features specifically designed for AI assistants and structured training.
