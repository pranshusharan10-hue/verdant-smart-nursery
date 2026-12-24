# Smart Nursery API (v2)

Base URL: `http://127.0.0.1:${API_PORT:-8000}` (`.env` sets `API_PORT=18000` locally). All data and actuators are explicitly simulated (`source: "simulated"`). All timestamps are UTC ISO-8601.

## REST Endpoints

### `GET /health`
Returns `200` when DB, MQTT, and writer are healthy (`503` when degraded). Includes:
- `ws_clients`, `queue_depth`, `queue_maxsize`, `batch_size`, `batch_max_wait_ms`, `stale_after_seconds` (`6.0`)
- `counters`: `received`, `inserted`, `duplicates`, `rejected`, `dropped_full`, `dropped_full_bench`, `dropped_full_normal`, `db_errors`, `batches_committed`, `acks_received`, `alerts_recorded`, `commands_published`, `commands_expired`
- `commit_latency_ms`: bounded percentile summary (`samples`, `p50`, `p95`, `p99`, `max`) over the last `2,000` committed rows measured after `conn.commit()`
- `retention`: `{ enabled, dry_run, max_age_days, batch_size, max_batches_per_run, interval_seconds, last_run }` (`enabled=false` and `dry_run=true` by default)
- `total_rows`, `device_count`

### `GET /api/zones`
Latest reading per device/zone with `last_seen_at`, `age_seconds`, `stale` (`true` after `6s`), `active_alerts`, and `latest` (original Telemetry v1 fields plus additive fields below).

### `GET /api/zones/{zone}/history`
Bounded per-zone UTC history, newest first (`recorded_at DESC, id DESC`).
- Query params: `limit` (`1..500`, default `100`), optional UTC `since`, optional UTC `until`.
```json
{ "source": "simulated", "zone": "tomato", "count": 2, "limit": 100, "has_more": false, "items": [ { "id": 12, "seq": 5, "soil_percent": 39.1, "pump_on": false, "reason": "idle" } ] }
```

### `GET /api/alerts`
Persisted alert transitions (`timeout_lock`, `invalid_soil`, `stuck_soil`, `high_temp`, `mq135_trend`, `stale`, `motion`, `recovery_summary`).
- Optional filters include `zone`, `alert_type`, `active_only` (default false), `q` (case-insensitive literal text within messages, up to 100 characters) and `limit` (1–500, default 100).
- The response orders events by descending database ID. To fetch the next page, keep the filters and pass `next_before_id` as `before_id`. The cursor is exclusive. A null cursor and `has_more=false` indicate the last page. `count` describes the current page.
- Active-only mode resolves the latest active or cleared transition for each zone and event type first. Paging or searching cannot bring back an older warning after it has cleared.

### `POST /api/zones/{zone}/commands`
Publishes a non-retained QoS 1 MQTT command (`nursery/v1/{device_id}/command`) with UUID `command_id` and expiry (`ttl_seconds`, `1..60`, default `10`). Returns `202` (`pending`), `200` (`duplicate: true` for matching target, action and normalized params with the same ID, retaining original expiry), `409` (ID reused for different target, action or params), `422` (validation error), `404` (unknown zone), or `503` (MQTT/DB unavailable).

| `action` | `params` | Notes |
| --- | --- | --- |
| `auto` | `{}` | Resume auto hysteresis control (respects lockouts) |
| `off` | `{}` | Force pump off (keeps lockout if engaged) |
| `manual_water` | `{"duration_seconds": 1..16}` | Bounded; never bypasses `invalid_soil`, `timeout_lock`, 8-tick limit, or 16s monotonic deadline |
| `set_thresholds` | `{"low": 0..100, "high": 0..100}` | Both raw and two-decimal values must satisfy `0 <= low < high <= 100` |
| `set_rain` | `{"enabled": bool}` | Toggle simulated rain |
| `set_fault` | `{"fault":"motion","enabled":true}` or `{"fault":"none"}` | Toggle `invalid_soil`, `stuck_soil`, `no_flow`, `motion`, `high_temp` or `mq135_trend`. Use `none` to clear all. |
| `blackout` | `{"duration_seconds": 1..60}` | Suppress telemetry and commands for that zone only; sends `recovery_summary` on return |
| `set_soil` | `{"soil_percent": 0..100}` | Simulation-only deterministic soil level reset (never bypasses lockouts/invalid fault) |
| `reset` | `{}` or `{"clear_faults": bool}` | Clears timeout latch (default leaves active faults intact) |

Example:
```json
POST /api/zones/tomato/commands
{ "action": "set_thresholds", "params": { "low": 30, "high": 58 }, "ttl_seconds": 10 }
```

### `GET /api/zones/{zone}/commands` & `GET /api/zones/{zone}/commands/{command_id}`
Inspect persisted command status (`pending`, `applied`, `rejected`, `expired`, `failed`), `duplicate_count`, and ack payload.

### `GET /api/analytics/irrigation`
Deterministic same-weather comparison of threshold-based vs fixed-schedule irrigation plus persisted DB simulated usage (per zone).
- Query params: `ticks` (`24..2880`, default `288`), `flow_l_per_tick` (`0..10`, default `0.25`), `rain_probability` (`0..0.5`, default `0.0`), `schedule_period_ticks` (`2..144`, default `12`), `schedule_run_ticks` (`1..24`, `< period`, default `2`).
- Explicitly labeled `source: "simulated"` with disclaimer (assumed model only; not physical water savings).

### `GET /api/demo/status`, `POST /api/demo/start`, `POST /api/demo/restore`
Server-side deterministic failure demo on `tomato` (dry soil `29%`, `no_flow`, pump ON, `20s` blackout `>16s` timeout, stale check, unaffected zones check, recovery + `local_cutoff_at` evidence, lockout check). `POST /api/demo/start` and `/restore` return `202` when started, `409` if already running/restoring, or `503` if MQTT is down. Progress streams via WS `type: "demo"`.

## WebSocket `WS /ws`
Optional query params: `zone`, `since_telemetry_id`, `since_alert_id`.
On connect sends `snapshot` (zones, `latest_telemetry_id`, `latest_alert_id`, status), optionally replays committed rows after `since_*`, then streams:
- `telemetry` (committed readings only)
- `alert` (persisted alert transitions/events)
- `command` (publish, ack, duplicate, expiry updates)
- `demo` (guided failure demo state/timeline updates)
- `status` (MQTT connect/disconnect, stale transitions)
- `heartbeat` (every `10s` when idle)

## Additive Telemetry v1 Fields (MQTT `nursery/v1/{device_id}/telemetry`)
Original 15 fields remain unchanged. Optional additive fields: `mode`, `locked`, `rain`, `grow_light_on`, `grow_light_reason`, `faults`, `soil_stuck`, `high_temp_warning`, `mq135_trend_warning`, `mq135_baseline`, `low_threshold`, `high_threshold`, `manual_remaining_seconds`, `recovery_summary` (includes `local_cutoff_at`, `local_cutoff_reason`, `local_cutoff_elapsed_seconds`).

## Environment Configuration & Retention CLI

| Variable | Default | Description |
| --- | --- | --- |
| `INGEST_QUEUE_MAXSIZE` | `1024` | Bounded handoff queue between MQTT callback and DB writer |
| `INGEST_BATCH_SIZE` | `50` | Max telemetry/ack items per DB transaction (`1..500`) |
| `INGEST_BATCH_MAX_WAIT_MS` | `20` | Max wait before flushing a partial batch (`0..500`) |
| `DB_POOL_MAX_SIZE` | `8` | `psycopg_pool` max read connections (`>= 2`) |
| `STALE_AFTER_SECONDS` | `6.0` | Threshold before marking a zone stale |
| `RETENTION_ENABLED` | `false` | Enables periodic monitor-loop retention check when `true` |
| `RETENTION_DRY_RUN` | `true` | Defense-in-depth flag; keeps scheduled retention read-only unless `false` |
| `RETENTION_MAX_AGE_DAYS` | `30` | Rows with `recorded_at < NOW() - N days` are eligible (`1..3650`) |
| `RETENTION_BATCH_SIZE` | `1000` | Max rows deleted per committed transaction (`1..50000`) |
| `RETENTION_MAX_BATCHES_PER_RUN` | `10` | Upper bound on batches per retention invocation (`1..1000`) |
| `RETENTION_INTERVAL_SECONDS` | `3600` | Wait between scheduled retention passes (`>= 60`) |

Manual bounded retention CLI (defaults to `--dry-run`; never deletes without `--execute`):
```powershell
docker compose exec api python -m retention --dry-run
docker compose exec api python -m retention --execute --max-age-days 30 --batch-size 1000 --max-batches 10
```

### Simulation details for 1.1

Sensor overrides persist until disabled or explicitly cleared. PIR produces a motion event on the rising edge. Temperature uses a 38°C simulated reading. The raw air sensor uses 650 after baseline warm-up and follows the configured trend persistence rules. Removing overrides returns to normal readings, so a genuine simulated warning may stay active. Update both the API and the simulator together. MQTT topics and schema version remain v1.

`POST /api/demo/restore` returns 409 if no unrestored snapshot is available or a restore is already running. Restore verifies fresh telemetry, thresholds, mode, faults and rain. Temporary manual watering is never restarted. It returns to auto unless the saved mode was off.
