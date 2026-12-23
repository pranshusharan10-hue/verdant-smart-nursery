# Smart Nursery — Phase 5 Benchmark Report (`BENCHMARK.md`)

- **Date**: `2026-12-23`
- **Project**: Isolated Compose stack `verdant-bench` (`127.0.0.1:38000` API, `127.0.0.1:35173` Web, private `broker:1883`, separate volume `verdant-bench_nursery_data`). Live `smart-nursery` stack, `.env`, and `smart-nursery_nursery_data` were untouched.
- **Environment**: Windows WSL2 / Docker Desktop, `16` logical CPUs, `7.46 GiB` RAM (`8,008,667,136` bytes).
- **Commands**:
  - Full benchmark: `.\bench\run-bench.ps1`
  - Subsets: `.\bench\run-bench.ps1 -Mode tiers|dashboard|irrigation|soak`
  - Machine-readable JSON (gitignored): `bench/artifacts/{tiers,dashboard,soak,irrigation}.json`
- **Assumptions & Methodology**:
  - Load generator (`bench/load_gen.py`) runs inside `verdant-bench_default` using the exact same Telemetry v1 MQTT schema (QoS 1, non-retained), sharing the Linux VM clock with `api` and `db`.
  - Benchmark devices use `device_id="bench-0001".."bench-1000"` and `zone="bench-load"` (excluded from dashboard `/api/zones` queries while still validated, queued, and inserted through the real ingestion pipeline). Normal 4 simulator zones stayed running (~`2 msg/s` background traffic included in `counter_deltas`).
  - Logical device count is separated from independent MQTT connections (`min(devices, 10)` pooled Paho v2 clients, staggered evenly across the `2.0s` cadence).
  - Latency: `ingest` = `received_at - recorded_at` (publish → API MQTT callback); `e2e` = `COALESCE(persisted_at, received_at) - recorded_at` (publish → Postgres `INSERT` via `clock_timestamp()`).
  - Escalation stop criteria: `dropped_full > 0`, `db_errors > 0`, `loss_pct > 5%`, `drain_time_s > 30s`, total container RAM `> 5,200 MiB`, or API unhealthy.

## 1. Device Scalability Tiers (`60s` each, `1 msg / 2s / device`)

| Devices | MQTT Conns | Offered (msg/s) | Achieved (msg/s) | Expected | Sent / Acked | Committed (Unique) | Missing (%) | Dupes | Dropped Queue | Drain (s) | Max Q | Ingest p95 (ms) | E2E p50 / p95 / p99 (ms) | Peak CPU api / db / broker (%) | Peak Mem api / db (MiB) | DB Size (MiB) | Status |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `10` | `10` | `5` | `4.82` | `300` | `300 / 300` | `300 (300)` | `0 (0%)` | `0` | `0` | `2.47` | `0` | `1.14` | `2.02 / 2.69 / 3.09` | `25.58 / 9.44 / 0.59` | `42.5 / 43.4` | `0.54` | Sustainable |
| `100` | `10` | `50` | `48.59` | `3,000` | `3,000 / 3,000` | `3,000 (3,000)` | `0 (0%)` | `0` | `0` | `1.76` | `0` | `1.26` | `2.09 / 2.75 / 4.32` | `33.20 / 16.29 / 1.96` | `48.3 / 47.8` | `3.03` | Sustainable |
| `250` | `10` | `125` | `120.23` | `7,500` | `7,500 / 7,500` | `7,500 (7,500)` | `0 (0%)` | `0` | `0` | `2.39` | `0` | `1.19` | `1.92 / 2.87 / 6.28` | `54.68 / 27.21 / 4.08` | `52.5 / 53.6` | `9.16` | Sustainable |
| `500` | `10` | `250` | `241.10` | `15,000` | `15,000 / 15,000` | `15,000 (15,000)` | `0 (0%)` | `0` | `0` | `2.22` | `13` | `1.26` | `1.99 / 98.11 / 182.55` | `53.55 / 73.98 / 8.60` | `52.7 / 90.7` | `21.59` | **Last sustainable** |
| `1,000` | `10` | `500` | `252.92` | `30,000` | `30,000 / 30,000` | `16,614 (16,614)` | `13,386 (44.62%)` | `0` | `13,471` | `5.69` | `1,024` | `1.24` | `3,788.8 / 4,486.2 / 4,716.4` | `87.37 / 46.17 / 16.15` | `52.3 / 83.3` | `35.75` | **First degraded** |

- `db_errors = 0`, `rejected = 0`, `duplicates = 0` across all 5 tiers.
- **Escalation stopped cleanly at `1,000` logical devices** (`dropped_full=13,471`, `loss_pct=44.62%`).
- **Bottleneck confirmed**: Single-threaded DB writer (`api/ingest.py` `_writer_loop`) executes **1 row + 1 `COMMIT` per `INSERT`**, saturating around **`~250–255` commits/s**. MQTT receive stayed fast (`ingest p95 = 1.24 ms`, all `30,136` messages received), while the bounded queue (`1,024` slots) filled completely and dropped excess events instead of growing memory unboundedly.

## 2. Dashboard Concurrency & `QA-A-005` WebSocket Investigation

Read-only mix across `/health`, `/api/zones`, `/api/zones/tomato/history?limit=120`, `/api/alerts?limit=100`, `/api/analytics/irrigation?ticks=288` (4 requests per worker; `0` errors across all runs):

| Target | Concurrency | Requests | Errors | RPS | p50 (ms) | p95 (ms) | p99 (ms) |
| --- | --- | --- | --- | --- | --- | --- | --- |
| `api_direct` (`:38000`) | `1` | `4` | `0` | `34.15` | `36.19` | `44.59` | `44.59` |
| `api_direct` | `5` | `20` | `0` | `48.78` | `93.88` | `127.48` | `167.07` |
| `api_direct` | `10` | `40` | `0` | `44.42` | `205.17` | `378.25` | `389.39` |
| `api_direct` | `20` | `80` | `0` | `42.60` | `467.72` | `593.21` | `610.13` |
| `web_proxy` (`:35173`) | `1` | `4` | `0` | `10.65` | `84.62` | `215.47` | `215.47` |
| `web_proxy` | `5` | `20` | `0` | `35.74` | `130.85` | `181.01` | `192.65` |
| `web_proxy` | `10` | `40` | `0` | `35.94` | `241.68` | `388.60` | `403.96` |
| `web_proxy` | `20` | `80` | `0` | `54.39` | `316.53` | `591.41` | `620.40` |

- **Post-load recovery (single client)**: `/health 19.2 ms` (vs `20.3` baseline), `/api/zones 32.0 ms` (`38.7`), `/history 29.0 ms` (`28.5`), `/alerts 10.2 ms` (`38.3`), `/irrigation 54.3 ms` (`58.0`).
- **WS reconnect storm (`QA-A-005`)**: `10` concurrent clients × `5` rapid reconnects (`50` sessions in `1.79s`). `ws_clients_before = 0` → **`+0s: 50`**, **`+1s: 0`**, **`+3s: 0`**, **`+5s: 0`**, **`+10s: 0`**. **`persistent_leak_detected = false`**.
  - Root cause confirmed: `/ws` blocks inside `asyncio.wait_for(client.queue.get(), timeout=10.0)` without concurrently reading close frames, so `unregister()` waits briefly (~`0.2–1s`) for the next send/disconnect teardown. No persistent leak.

## 3. 10-Minute Steady Soak (`100` logical devices, `10` MQTT conns, `600s`)

- **Messages**: `30,000` expected / `30,000` sent / `30,000` acked / `30,000` committed / `30,000` unique (`0` missing, `0` dupes, `0` dropped_full, `0` db_errors).
- **Throughput & Queue**: `49.84 msg/s` achieved (`50.0` offered), drain **`1.93s`**, `max_queue_depth = 0`, `end_queue_depth = 0`.
- **Latency**: ingest `p50=0.86 / p95=1.40 / p99=1.89 ms` (max `253.4 ms`); e2e `p50=2.10 / p95=3.04 / p99=11.91 ms` (max `432.9 ms`).
- **Growth (early 25% vs late 25%, 33 samples)**:
  - Total container RAM: `226.72 MiB` → `232.97 MiB` (mid) → `243.92 MiB` (**`+17.20 MiB`**; Postgres page cache/buffers warming as table grew `35.96 → 63.69 MiB` = `+27.73 MiB`). Peak `api` RAM `61.74 MiB`, `db` `128.10 MiB`, `broker` `5.27 MiB`, max total `258.36 MiB`.
  - DB connections: `7.12` → `7.00` (flat, no leak).
  - Queue depth: early max `0` → late max `0`.
  - Peak CPU: `api 33.03%`, `db 31.22%`, `broker 2.19%`.

## 4. Same-Weather Irrigation Comparison (`288` ticks = `2` sim days, assumed `0.25 L/tick`)

Illustrative software model only (`Random(f"{zone}/{seq}")`, identical starting soil, rain, evaporation, `water_step=5.1%`). **Not real-world water-saving claims.**

| Scenario | Zone | Threshold (L / ticks / cycles / % low) | Fixed (L / ticks / cycles / % low) | Volume Diff | Below-Target Diff |
| --- | --- | --- | --- | --- | --- |
| `dry_2d_12x2` | Tomato | `5.25 / 21 / 4 / 1.74%` | `12.00 / 48 / 24 / 1.39%` | `-56.25%` (`-6.75 L`) | `+25.0%` |
| `dry_2d_12x2` | Aloe | `4.00 / 16 / 4 / 1.39%` | `12.00 / 48 / 24 / 0.00%` | `-66.67%` (`-8.00 L`) | `null` (0 base) |
| `dry_2d_12x2` | Mint | `4.25 / 17 / 4 / 1.04%` | `12.00 / 48 / 24 / 0.00%` | `-64.58%` (`-7.75 L`) | `null` (0 base) |
| `dry_2d_12x2` | Orchid | `5.00 / 20 / 4 / 1.04%` | `12.00 / 48 / 24 / 0.00%` | `-58.33%` (`-7.00 L`) | `null` (0 base) |
| `rain10_2d_12x2` | Tomato | `1.25 / 5 / 1 / 0.35%` | `12.00 / 48 / 24 / 0.35%` | `-89.58%` (`-10.75 L`) | `0.0%` |
| `rain10_2d_12x2` | Aloe | `1.00 / 4 / 1 / 0.35%` | `12.00 / 48 / 24 / 0.00%` | `-91.67%` (`-11.00 L`) | `null` (0 base) |
| `rain10_2d_12x2` | Mint | `1.25 / 5 / 1 / 0.35%` | `12.00 / 48 / 24 / 0.00%` | `-89.58%` (`-10.75 L`) | `null` (0 base) |
| `rain10_2d_12x2` | Orchid | `1.25 / 5 / 1 / 0.35%` | `12.00 / 48 / 24 / 0.00%` | `-89.58%` (`-10.75 L`) | `null` (0 base) |
| `dry_2d_24x3` | Tomato | `5.25 / 21 / 4 / 1.74%` | `9.00 / 36 / 12 / 1.74%` | `-41.67%` (`-3.75 L`) | `0.0%` |
| `dry_2d_24x3` | Aloe | `4.00 / 16 / 4 / 1.39%` | `9.00 / 36 / 12 / 0.00%` | `-55.56%` (`-5.00 L`) | `null` (0 base) |
| `dry_2d_24x3` | Mint | `4.25 / 17 / 4 / 1.04%` | `9.00 / 36 / 12 / 0.00%` | `-52.78%` (`-4.75 L`) | `null` (0 base) |
| `dry_2d_24x3` | Orchid | `5.00 / 20 / 4 / 1.04%` | `9.00 / 36 / 12 / 0.00%` | `-44.44%` (`-4.00 L`) | `null` (0 base) |

*(Note: threshold hysteresis naturally allows soil to dip briefly below `low` at turn-on before recovering, explaining the slight `% low` trade-off vs continuous fixed over-watering.)*

## 5. Proposed Optimizations (Not Yet Applied) & Limitations

1. **Batch DB commits (`api/ingest.py`)**: Drain up to `50–200` queued items per transaction (`executemany` / multi-row `INSERT`) to lift sustained ingestion well past the `~250` rows/s single-commit ceiling.
2. **Concurrent WS close reader (`api/main.py`)**: Pair `queue.get()` with `websocket.receive_text()` via `asyncio.wait` so `ws_clients` drops immediately on client close instead of waiting up to `1s`.
3. **Read-pool sizing**: `psycopg_pool` (`max_size=4`) + single Uvicorn worker plateaued around `~45–54` RPS under `c=5..20`; increasing pool size (`max_size=8..16`) and optimizing `ZONES_SQL` (avoiding full table scan over `bench-%` rows) reduces API tail latency.
4. **Limitations**: Benchmarks ran on a single WSL2 host (`10` pooled MQTT connections rather than `1,000` independent TCP sockets); results represent this hardware/Docker Desktop environment only. Real ESP32 TLS, Wi-Fi jitter, and physical sensor calibration are untested.
