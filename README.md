# Verdant — Smart Nursery

Local-first IoT telemetry, control, and fault-tolerance platform simulating four plant nursery zones (**Tomato**, **Aloe**, **Mint**, **Orchid**) over MQTT, FastAPI, PostgreSQL 16, and a real-time React/TypeScript console.

> **Simulation Disclosure:** All sensors, actuators, rain events, and water-volume comparisons in this repository are **software-simulated** (`source: "simulated"`). No physical hardware validation or real-world water-saving claims are made.

---

## Problem Statement

Remote dashboards often fail quietly when IoT networks drop: stale readings masquerade as live data, backend timers leave pumps running without a cutoff, MQTT QoS 1 retries duplicate database rows, and single-row database commits choke under burst traffic.

Verdant demonstrates how to build a **fail-safe, idempotent, observable telemetry pipeline** locally — reproducible in one Docker Compose command with zero cloud accounts, paid APIs, or physical hardware required.

## Background: Academic Hardware → Software Extension

- **Original ESP32-C6 academic project:** Environmental monitoring (temperature, humidity, LDR light, MQ-135 relative air-quality response, PIR motion) using a microcontroller node.
- **Software simulation extension (`simulator/`):** Adds soil moisture dynamics, hysteresis irrigation control, simulated rain, grow-light scheduling, fault injection (`no_flow`, `invalid_soil`, `stuck_soil`), timed per-zone network blackouts, and a deterministic `8`-tick / `16 s` local safety cutoff with explicit lockout latch (`timeout_lock`).

## Key Engineering Achievements

- **1,000-device lossless ingestion (simulated, pooled):** Replacing single-row `COMMIT`s with bounded transactional micro-batching (`50` items / `20 ms`) eliminated `44.62%` packet loss at `1,000` logical devices (`500 msg/s` offered over `10` pooled MQTT connections) — committing **`300,000/300,000`** messages across a `600 s` soak with `0` loss, `0` duplicates, `39.40 ms` `e2e p95`, and `36.95 ms` `post_commit p95`.
- **Fail-safe offline recovery:** One-click guided demo (`Simulation Lab`) blacks out Tomato for `20 s` while a `no_flow` fault keeps the pump running; Tomato marks `Stale` (`>6 s`) with zero fabricated readings while the other three zones stay `Fresh`, proves its local cutoff fired at `16 s` (`local_cutoff_at`), and rejects remote `manual_water` until explicitly reset.
- **Alert noise reduction (`QA-A-002`):** Added hysteresis, `3`-tick persistence, a wider `12`-tick baseline window, and baseline freezing on MQ-135 trend alerts — reducing false opens by **`97.4%`** (`700 → 18` over `2` deterministic simulated hours; `0` single-tick flaps).
- **End-to-end correctness:** Eliminated an analytics delayed-response race condition (`QA-A-001`), resolved WebSocket disconnect cleanup lag (`QA-A-005`: `50`-session storm cleared at `+0s`), added configurable bounded telemetry retention (OFF and dry-run by default), and verified schema migrations across fresh, pre-Phase-5, and minimal v1 disposable databases.

---

## Dashboard Screenshots

Captured directly from the live isolated Verdant dashboard (real MQTT, PostgreSQL, WebSocket, and simulated readings):

### Overview (Desktop `1440×900`)
![Verdant Overview Dashboard](docs/screenshots/overview-desktop.png)

### Analytics & Simulated Irrigation Comparison
![Verdant Analytics Dashboard](docs/screenshots/analytics-desktop.png)

### Simulation Lab — Guided Failure Demo
![Verdant Simulation Lab](docs/screenshots/simulation-lab-desktop.png)

### Alerts & Event History
![Verdant Alerts Page](docs/screenshots/alerts-desktop.png)

### Mobile Responsive Layout (`390×844`)
<img src="docs/screenshots/overview-mobile.png" alt="Verdant Mobile Overview" width="320" />

---

## Architecture & Data Flow

```mermaid
flowchart LR
    SIM["Python Simulator (4 zones: sim-tomato..orchid)"]
    BENCH["Load Generator (bench/load_gen.py, optional)"]
    BROKER["Mosquitto MQTT Broker (internal :1883)"]
    API["FastAPI + Paho v2 (single worker, :8000)"]
    QUEUE["Bounded Queue (1,024 slots)"]
    WRITER["Micro-Batch DB Writer (50 items / 20 ms)"]
    DB["PostgreSQL 16 (internal :5432, nursery_data)"]
    HUB["Post-Commit WebSocket Hub (/ws)"]
    WEB["React + TypeScript + Vite (:5173, localhost only)"]

    SIM -->|"QoS 1 telemetry & acks (no retain)"| BROKER
    BENCH -.->|"isolated bench-0001..1000"| BROKER
    BROKER -->|"subscribe telemetry/ack"| API
    API -->|"command publish (QoS 1)"| BROKER
    BROKER -->|"command topic"| SIM
    API --> QUEUE --> WRITER
    WRITER -->|"1 tx: INSERT ON CONFLICT + alerts + acks"| DB
    WRITER -->|"after conn.commit()"| HUB
    API <-->|"REST (psycopg_pool max 8)"| DB
    HUB <-->|"snapshot + replay + live stream"| WEB
    WEB <-->|"proxy /api, /health, /ws"| API
```

### Bounded Micro-Batch Ingestion

Originally, the writer committed **1 row per PostgreSQL transaction**, saturating around `~250 commits/s` (causing `44.62%` queue drops at `1,000` devices). Phase 5B introduced transactional micro-batching in [api/ingest.py](api/ingest.py) and [api/db.py](api/db.py):

1. MQTT callbacks validate payloads strictly against Telemetry v1 ([CONTRACT.md](CONTRACT.md)) and enqueue into a bounded `1,024`-slot queue (shedding load deterministically via `dropped_full_bench` / `dropped_full_normal` if saturated).
2. The writer drains up to `INGEST_BATCH_SIZE=50` items or waits up to `INGEST_BATCH_MAX_WAIT_MS=20` ms to coalesce low-load ticks.
3. Duplicate `(device_id, boot_id, seq)` keys inside a batch are deduplicated in FIFO order before running one multi-row `INSERT ... ON CONFLICT DO NOTHING RETURNING id`.
4. Alert state transitions and command acks execute in the same transaction. On `DataError`/`IntegrityError`, the transaction rolls back, restores the in-memory alert-state snapshot, and replays items individually so one bad row never drops valid siblings.
5. WebSocket fan-out happens **only after `conn.commit()`**, preventing ghost events on rollback.

### Offline Fault-Recovery Sequence

```mermaid
sequenceDiagram
    participant UI as "Dashboard (Simulation Lab)"
    participant API as "FastAPI + DemoRunner"
    participant MQTT as "Mosquitto (:1883)"
    participant SIM as "Simulator (sim-tomato)"
    participant DB as "PostgreSQL 16"

    UI->>API: POST /api/demo/start
    API->>MQTT: set_soil(29), no_flow=true, auto
    SIM-->>API: Telemetry (soil<=35%, pump_on=true)
    API->>MQTT: blackout(20s)
    Note over SIM: Suppresses telemetry & remote cmds for 20s
    Note over API: Marks Tomato stale (>6s); Aloe/Mint/Orchid stay Fresh
    Note over SIM: At 16s local monotonic cap: pump OFF, locked=true
    SIM-->>API: Reconnect + recovery_summary (local_cutoff_at)
    API->>DB: Commit recovery_summary & timeout_lock alert
    API->>MQTT: manual_water(4s) probe
    SIM-->>API: ack rejected (reason=timeout_lock)
    API-->>UI: WS demo update -> Result: PASS
```

---

## Technology Stack & Design Decisions

| Layer | Choice | Why |
| --- | --- | --- |
| Messaging | Eclipse Mosquitto 2 (MQTT v1, QoS 1, `retain=false`) | Lightweight pub/sub decoupling; non-retained messages prevent stale replay traps. |
| Simulation | Python 3.12 + Paho MQTT v2 | Explicit deterministic physics (`Random(f"{zone}/{seq}")`) and local safety latch. |
| API / Ingest | FastAPI + Uvicorn (1 worker) + `psycopg` v3 pool | Single process keeps MQTT, bounded queue, alert state, and WS hub consistent without Redis. |
| Database | PostgreSQL 16 (`alpine`) | Strong uniqueness `(device_id, boot_id, seq)`, JSONB metadata, `clock_timestamp()`, partial indexes. |
| Frontend | React 18, TypeScript, Vite 6, Tailwind v4, Recharts | Responsive desktop/tablet/mobile UI, `AbortController` race safety, bounded buffers. |
| Isolation & QA | Docker Compose, `unittest`, Playwright, `axe-core` | Reproducible local stacks with throwaway volumes and loopback-only bindings. |

---

## Verified Benchmark Highlights

Full methodology, baseline/optimized comparisons, reconciliation, and proxy rechecks live in [BENCHMARK.md](BENCHMARK.md).

> **Important distinctions:**
> - **Logical devices vs connections:** Benchmarks multiplexed up to `1,000` logical devices across **`10` pooled Paho v2 MQTT connections** on a single WSL2 host (`16` CPUs, `7.46 GiB` RAM) — not `1,000` independent TCP/TLS sockets.
> - **Offered vs achieved throughput:** Offered rate assumes `1 msg / 2 s / device`; achieved rate measures unique committed rows divided by publish + drain time.
> - **Insertion (`e2e`) vs `post_commit` latency:** `e2e` uses PostgreSQL `clock_timestamp()` inside the transaction before fsync across all rows; `post_commit` measures wall-clock time after `conn.commit()` completes (bounded to the last `2,000` committed rows on `/health`).
> - **Simulated vs physical savings:** Irrigation comparison percentages reflect an illustrative software model (`0.25 L/tick` assumed), **not** real-world water savings.

### Device Scalability (`60 s` per tier, `1 msg / 2 s / device`)

| Logical Devices (Conns) | Offered / Achieved mps (Opt) | Committed / Expected (Base → Opt) | Loss % (Base → Opt) | E2E p95 ms (Base → Opt) | Post-Commit p95 ms (Opt) | Max Q (Base → Opt) |
| --- | --- | --- | --- | --- | --- | --- |
| `10` (`10`) | `5` / `4.86` | `300 → 300 / 300` | `0% → 0%` | `2.69 → 23.85` | `34.75` | `0 → 0` |
| `100` (`10`) | `50` / `48.43` | `3,000 → 3,000 / 3,000` | `0% → 0%` | `2.75 → 24.65` | `33.01` | `0 → 0` |
| `250` (`10`) | `125` / `119.61` | `7,500 → 7,500 / 7,500` | `0% → 0%` | `2.87 → 44.25` | `34.51` | `0 → 1` |
| `500` (`10`) | `250` / `240.28` | `15,000 → 15,000 / 15,000` | `0% → 0%` | `98.11 → 40.45` | `76.89` | `13 → 1` |
| `1,000` (`10`) | `500` / `473.20` | `16,614 → 30,000 / 30,000` | `44.62% → 0%` | `4,486.2 → 112.4` | `89.33` | `1,024 → 10` |

*Low-load trade-off:* Waiting up to `20 ms` to coalesce batches increases `10–250`-device `e2e p95` from `~2.7 ms` to `~24–44 ms` (still `>5×` under the `250 ms` target). Set `INGEST_BATCH_MAX_WAIT_MS=0` or `INGEST_BATCH_SIZE=1` if sub-`5 ms` single-device latency is preferred.

### 10-Minute Steady Soak (`1,000` logical devices, `10` MQTT conns, `600 s`)

| Metric | Phase 5 Baseline (`100` dev) | Phase 5B Optimized (`1,000` dev — 10× load) |
| --- | --- | --- |
| Offered / Achieved (msg/s) | `50` / `49.84` | `500` / `498.32` |
| Committed / Unique / Missing | `30,000 / 30,000 / 0` | `300,000 / 300,000 / 0` (`0` drops/dupes/errors) |
| E2E p50 / p95 / p99 (ms) | `2.10 / 3.04 / 11.91` | `20.68 / 39.40 / 81.76` |
| Post-Commit p50 / p95 / p99 (ms) | n/a | `23.70 / 36.95 / 39.05` (last `2,000`) |
| DB Connections (early → late) | `7.12 → 7.00` | `11.00 → 11.00` (flat) |
| DB Size (start → end MiB) | `35.96 → 63.69` | `46.38 → 308.12` (`+261.74 MiB / 10 min`) |

### Web Proxy Recheck (`c=20`, 3 Alternating Runs, Fresh Small DB)
- `api_direct`: p95 `331.84 / 452.31 / 385.06 ms` (median `385.06 ms`, RPS median `71.25`, `0` errors)
- `web_proxy`: p95 `713.09 / 408.63 / 316.40 ms` (median `408.63 ms`, RPS median `61.42`, `0` errors)
- Phase 5B's single `680.4 ms` observation reflects transient cold-connection/WSL2 jitter rather than a reproducible proxy defect.

---

## What changed in 1.1

- **Analytics** shows the selected number of readings. The 60 and 120 point views follow live telemetry. Larger windows are snapshots. Choose a local start and end time to query recorded UTC history, then use **Back to live** to restore the 120 point window. The irrigation comparison uses its own simulation settings.
- **Alerts** searches persisted message text and pages through 25 events at a time. The active filter resolves the latest transition per zone and type before filtering. Select the connection badge in the header to reconnect.
- **Simulation Lab** can hold PIR motion high, simulate a 38°C reading, or push the raw air sensor to 650. Clear the inputs to resume normal sampling. The same alert rules apply during these experiments.
- **Zone controls** include command expiry. In the Lab, open **Test duplicate commands** and generate a UUID. Repeating the same action with that ID checks idempotency. Clear the ID for normal use. The controller still enforces local watering limits.

See [STATUS.md](STATUS.md) for current verification. The screenshots above show the original 1.0 layout.

## Quickstart (Windows PowerShell & Docker)

### Prerequisites
- Docker Desktop (Linux containers + Compose v2) running.
- Optional for local test/bench runners: Python 3.10+ and Node 22+.

### One-Command Startup
```powershell
# Optional: copy safe defaults to .env (adjust ports if 8000/5173 are busy)
if (-not (Test-Path .env)) { Copy-Item .env.example .env }

docker compose up --build -d --wait
```

Default URLs (bound strictly to `127.0.0.1`; broker and DB publish **no host ports**):
- **Dashboard:** `http://127.0.0.1:5173` (or `WEB_PORT` in `.env`)
- **API Health:** `http://127.0.0.1:8000/health` (or `API_PORT` in `.env`)
- **Zones JSON:** `http://127.0.0.1:8000/api/zones`

### Port Conflicts
If `8000` or `5173` are occupied locally, change `API_PORT` / `WEB_PORT` in `.env` (for example `API_PORT=18000`, `WEB_PORT=15173`) and re-run `docker compose up -d --wait`.

### Environment Configuration & Telemetry Retention
See [.env.example](.env.example) and [API.md](API.md). Automatic deletion is **OFF and dry-run by default** (`RETENTION_ENABLED=false`, `RETENTION_DRY_RUN=true`). Inspect eligible rows safely without deleting:
```powershell
docker compose exec api python -m retention --dry-run
# Delete oldest rows only when explicitly intended (take a pg_dump backup first):
docker compose exec api python -m retention --execute --max-age-days 30 --batch-size 1000 --max-batches 10
```

### Shutdown (Preserving Data)
```powershell
# Optional backup while the database is running. Use docker cp for a binary-safe copy.
$backup = "nursery-$(Get-Date -Format yyyyMMdd-HHmmss).dump"
docker compose exec -T db pg_dump -U nursery -d nursery -Fc -f "/tmp/$backup"
if ($LASTEXITCODE -ne 0) { throw "Backup failed" }
docker compose cp "db:/tmp/$backup" ".\$backup"
if ($LASTEXITCODE -ne 0) { throw "Could not copy backup" }
# Stop containers and keep the data volume.
docker compose down
```
Avoid `docker compose down -v` unless you intentionally want to wipe the local database volume.

---

## Automated Testing & CI

All local runners execute against an **isolated** Compose project (`verdant-qa` on `:28000`/`:25173` or `verdant-bench` on `:38000`/`:35173`) with throwaway volumes, leaving any running `smart-nursery` stack untouched.

```powershell
# Fresh checkout on Windows with Docker Desktop and Node 22+.
# Install locked packages and Playwright browsers, then run the isolated release suite.
.\qa\verify-release.ps1

# Full isolated local suite (unit tests + web build + migrations + retention + Playwright Chromium)
.\qa\run-qa.ps1

# Quick regression subset (@quick)
.\qa\run-qa.ps1 -Suite quick

# Full cross-browser run (Chromium full + Firefox/WebKit critical @quick flows)
.\qa\run-qa.ps1 -Suite cross-browser

# Isolated performance benchmarks (separate from QA)
.\bench\run-bench.ps1 -Mode tiers        # or dashboard | irrigation | soak
```

### Verification Summary (Phase 6)
### Earlier results from the 1.0 release

Current results are in [STATUS.md](STATUS.md). The original test records are in [QA-REPORT.md](QA-REPORT.md).

- **Simulator unit tests (`simulator/test_model.py`):** `14/14 PASS`
- **API & retention unit tests (`api/test_api.py`):** `22/22 PASS` (`17` existing + `5` retention)
- **DB migrations & bounded retention (`api/verify_db.py`):** `4/4 PASS` (fresh idempotent, pre-Phase-5 upgrade, minimal v1 upgrade, retention dry-run & bounded batches) + `python -m retention --dry-run` PASS
- **Web production build & QA type-check:** PASS
- **Playwright Chromium full suite (`27` scenarios, pre-a11y semantic fix):** `26/27 PASS` (`08-a11y-keyboard` caught 2 real WCAG `serious` issues in `AutomationPage` and `CommandLog`, both fixed)
- **Playwright post-fix cross-browser critical suite (`@quick`):**
  - Chromium: **`13/13 PASS`** (incl. `axe-core`: **`0` violations across all 6 pages**)
  - Firefox (`148.0.2`): **`12/12 PASS`** (`1` skipped — `axe-core` runs in Chromium only)
  - WebKit (`26.4`): **`12/12 PASS`** (`1` skipped — `axe-core` runs in Chromium only)
- **Control coverage:** `46/46` UI controls covered (mobile `390×844`, tablet `768×1024`, desktop `1440×900`)
- **GitHub Actions CI ([.github/workflows/ci.yml](.github/workflows/ci.yml)):** Configured and YAML-validated locally (Python tests, frontend `npm ci` + build, QA type-check, isolated Compose migration/retention checks, Chromium `@quick` suite, failure artifacts, guaranteed teardown). The two checks passed for PR #7. The 1.1 workflow needs a new hosted run. A manual dispatch adds full Chromium and critical Firefox and WebKit coverage.

---

## Troubleshooting

- **Docker daemon permission/connection error:** Start Docker Desktop (Linux containers / WSL 2 engine) and verify with `docker info`.
- **Dashboard shows `Offline` or `Reconnecting`:** Check `docker compose ps` and `docker compose logs --tail=40 api broker`. Ensure `API_PORT` matches `.env` and no firewall blocks `127.0.0.1`.
- **Guided demo returns `409` or `Restore` waits:** Only one demo runs at a time (`409` prevents overlap). If `Restore` is clicked mid-blackout, it waits for the active blackout window to expire because suppressed commands are intentionally not bypassed.
- **High disk growth under load benchmarks:** Run benchmarks in `verdant-bench` (torn down with `-v`), or inspect growth with `python -m retention --dry-run`.

---

## Future Physical ESP32-C6 Integration Guide

To connect real ESP32-C6 hardware without changing the backend schema:
1. **Enable broker auth & TLS:** Configure Mosquitto TLS (port `8883`), per-device username/password, and ACLs restricting each client to `nursery/v1/{device_id}/#` (remove `allow_anonymous true`).
2. **Match Telemetry v1 ([CONTRACT.md](CONTRACT.md)):** Publish UTF-8 JSON with `qos=1`, `retain=false`, matching topic/payload `device_id`, UUIDv4 `boot_id` per boot, monotonic `seq >= 1`, and NTP-synced UTC timestamps. Keep `source` explicit (extending validation/DB `CHECK` constraint cleanly for hardware devices rather than spoofing `"simulated"`).
3. **Preserve local safety on-device:** Keep the `16 s` pump runtime watchdog, `timeout_lock` latch, and `invalid_soil` halt in firmware using `esp_timer_get_time()` / FreeRTOS monotonic ticks — never depend on MQTT reachability for pump shutoff.
4. **Calibrate sensors:** Map raw ADC values (soil capacitive probe, LDR, MQ-135) with per-board calibration curves and document real warm-up drift before drawing agronomic conclusions.

---

## Documentation Index

- [API.md](API.md) — REST endpoints, WebSocket protocol, env vars, retention CLI
- [CONTRACT.md](CONTRACT.md) — Versioned Telemetry v1 MQTT schema contract
- [BENCHMARK.md](BENCHMARK.md) — Phase 5 baseline, Phase 5B micro-batching, Phase 6 proxy recheck & storage growth
- [QA-REPORT.md](QA-REPORT.md) — Full Section A/B/C/D test evidence and finding history
- [DEMO.md](DEMO.md) — 90-second guided interview walkthrough
- [INTERVIEW.md](INTERVIEW.md) — Architecture deep dive, 20 interview Q&As, and 3 verified resume bullets
- [STATUS.md](STATUS.md) — Concise current state summary

## Honest Limitations & Future Scope

- Single-host pooled load (`10` MQTT connections, not `1,000` distinct TCP/TLS device sockets) on WSL2 / Docker Desktop.
- Single-worker Uvicorn (`--workers 1`) caps concurrent HTTP read throughput around `~40–75 RPS`; horizontal scaling requires external pub/sub (e.g., Redis) and a dedicated ingestion worker.
- Anonymous plaintext MQTT inside an isolated Docker network (suitable for local demo only; not public deployment).
- Unpartitioned `telemetry` table; multi-day `1,000`-device ingestion requires native PostgreSQL range partitioning by `recorded_at` or TimescaleDB hypertables.
- No physical ESP32-C6 field validation, sensor calibration, or measured agronomic water-saving data.
