# Status
Phase: steps/2.md complete and live-verified on `http://127.0.0.1:18000` (`.env`: `API_PORT=18000`).
Services: `broker` (mosquitto:2, internal 1883), `db` (postgres:16-alpine, internal 5432, volume `nursery_data`), `simulator`, `api` (single uvicorn worker, `127.0.0.1:${API_PORT:-8000}:8000`).
MQTT v1 (QoS 1, non-retained): `telemetry` (additive fields preserved), `command`, `ack`. `source=simulated`.
Endpoints (details in `API.md`):
- `GET /health` -> 200 ok / 503 degraded (DB, MQTT, writer, monitor, WS clients, queue, counters)
- `GET /api/zones` -> latest reading, `last_seen_at`, `age_seconds`, `stale` (>6s), `active_alerts`
- `GET /api/zones/{zone}/history` -> bounded (`1..500`), UTC `since`/`until`, newest first
- `GET /api/alerts` -> persisted alert transitions (`timeout_lock`, `invalid_soil`, `stuck_soil`, `high_temp`, `mq135_trend`, `stale`, `motion`, `recovery_summary`)
- `POST /api/zones/{zone}/commands` -> `auto`, `off`, `manual_water`, `set_thresholds`, `set_rain`, `set_fault`, `blackout`, `reset`
- `GET /api/zones/{zone}/commands` & `/{command_id}` -> command status, expiry, `duplicate_count`, ack
- `WS /ws` -> `snapshot`, optional `since_telemetry_id`/`since_alert_id` replay, live committed events
Tests:
- `docker compose run --rm --no-deps simulator python -m unittest -v` (11/11 pass)
- `docker compose run --rm --no-deps api python -m unittest -v` (12/12 pass)
- `docker compose config --quiet` and `docker compose up -d --wait` (pass)
Verified live: history + limit 422, WS live/replay, command round trip (`aloe` thresholds), bad threshold 422, HTTP+MQTT duplicate commands, `tomato` no-flow lockout surviving 20s blackout while `aloe`/`mint`/`orchid` stayed live, recovery summary + persisted alert transitions, reset cleanup.
Notes: Local `.env` sets `API_PORT=18000` (gitignored) because host port `8000` is occupied by unrelated PID `30004` (`uvicorn backend.app.main:app`). No UI yet.
Next action: Start `steps/3.md` when requested.
