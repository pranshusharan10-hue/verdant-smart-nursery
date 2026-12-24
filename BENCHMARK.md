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

---

## 6. Phase 5B — Targeted Optimization Before/After (`2026-12-24`)

All Phase 5 baseline tables and JSON files (`bench/artifacts/{tiers,dashboard,soak,irrigation}.json`) are preserved verbatim above. Optimized runs used identical isolated workloads (`verdant-bench`, `:38000`/`:35173`, `bench/artifacts/opt-*.json`). **Tuning iteration 1 met every target**; no second tuning iteration was needed.

### Changes Applied
- **Bounded micro-batching (`api/config.py`, `api/ingest.py`, `api/db.py`)**: `INGEST_BATCH_SIZE=50`, `INGEST_BATCH_MAX_WAIT_MS=20` (`INGEST_QUEUE_MAXSIZE` kept at `1024`, Postgres durability and individual validation unchanged). One multi-row `INSERT ... ON CONFLICT DO NOTHING RETURNING`, alert transitions, and acks execute in a single transaction per batch with FIFO intra-batch deduplication, rollback safety (`_snapshot_alert_state` / `_restore_alert_state`), individual-row isolation on `(DataError, IntegrityError)`, immediate flush on shutdown, and WebSocket publication only after `conn.commit()`.
- **Measurement & reconciliation**: Added `dropped_full_bench`, `dropped_full_normal`, `batches_committed`, and bounded `commit_latency_ms` (`deque(maxlen=2000)`) on `/health`. `e2e` (`persisted_at - recorded_at`) measures inside the transaction before fsync; `post_commit` (`commit_latency_ms`) measures wall-clock time until after `conn.commit()` completes.
- **Secondary optimizations**: Partial live-device indexes (`WHERE device_id NOT LIKE 'bench-%%'`) + `DB_POOL_MAX_SIZE=8` (`api/db.py`), and concurrent `websocket.receive()` wait inside `/ws` (`api/main.py`) to close `QA-A-005`.

### 6.1 Device Scalability — Before vs After (`60s` / tier, `10` pooled MQTT conns)

| Devices (Offer) | Achieved mps (Base → Opt) | Committed / Expected (Base → Opt) | Missing % (Base → Opt) | Batches (Avg Rows) | Drain s (Base → Opt) | Max Q (Base → Opt) | E2E p95 ms (Base → Opt, Δ) | Post-Commit p50 / p95 / p99 ms (Opt) | Peak CPU api / db / broker % (Opt) | Peak Mem api / db MiB (Opt) | DB MiB (Opt) | Status (Base → Opt) |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| `10` (`5`) | `4.82 → 4.86` | `300 → 300 / 300` | `0% → 0%` | `335` (`~1.3` w/ norm) | `2.47 → 1.87` | `0 → 0` | `2.69 → 23.85` (wait trade-off) | `27.39 / 34.75 / 45.90` | `31.01 / 16.29 / 0.66` | `45.4 / 48.0` | `0.58` | Sus → Sus |
| `100` (`50`) | `48.59 → 48.43` | `3,000 → 3,000 / 3,000` | `0% → 0%` | `1,559` (`~2.0`) | `1.76 → 1.96` | `0 → 0` | `2.75 → 24.65` (wait trade-off) | `26.18 / 33.01 / 44.03` | `30.72 / 21.95 / 2.19` | `42.8 / 47.7` | `3.05` | Sus → Sus |
| `250` (`125`) | `120.23 → 119.61` | `7,500 → 7,500 / 7,500` | `0% → 0%` | `1,946` (`~3.9`) | `2.39 → 2.71` | `0 → 1` | `2.87 → 44.25` (wait trade-off) | `22.21 / 34.51 / 38.86` | `43.03 / 45.49 / 5.92` | `47.1 / 55.5` | `9.28` | Sus → Sus |
| `500` (`250`) | `241.10 → 240.28` | `15,000 → 15,000 / 15,000` | `0% → 0%` | `1,957` (`~7.7`) | `2.22 → 2.43` | `13 → 1` (`-92.3%`) | `98.11 → 40.45` (`-58.8%`) | `25.55 / 76.89 / 316.29` | `50.87 / 19.95 / 9.97` | `45.4 / 68.8` | `21.78` | Sus → Sus |
| `1,000` (`500`) | `252.92 → 473.20` (`+87.1%`) | `16,614 → 30,000 / 30,000` (`+80.6%`) | `44.62% → 0%` | `1,437` (`21.0`) | `5.69 → 3.40` (`-40.2%`) | `1,024 → 10` (`-99.0%`) | `4,486.19 → 112.43` (`-97.5%`) | `41.45 / 89.33 / 175.71` | `122.77 / 100.92 / 18.74` | `55.4 / 97.9` | `45.97` | Degraded → **Sustainable** |

- At `1,000` devices: `e2e p50` dropped `3,788.78 → 31.38 ms` (`-99.2%`), `e2e p99` dropped `4,716.35 → 681.30 ms` (`-85.6%`), `ingest p95 = 6.20 ms` (vs `1.24 ms` base), `post_commit` max `200.12 ms` (`2,000` recent commits), `0` duplicates, `0` DB errors, `0` rejected.
- At `500` devices: `db` peak CPU dropped `73.98% → 19.95%` (`-73.0%`).
- **Low-load trade-off**: `10–250` devices rose from `~2.7 ms` to `~24–44 ms` `e2e p95` due to the `20 ms` batch wait window (still `>5×` below the `250 ms` target).
- **Reconciliation (`1,000` devices)**:
  - Baseline: `received = 30,136` (`30,000` bench + `136` normal), `inserted = 16,665` (`16,614` bench + `51` normal), global `dropped_full = 13,471` (`13,386` missing bench + `85` dropped normal — exact delta `85`, no per-source counter existed in baseline).
  - Optimized: `received = 30,140`, `inserted = 30,140`, `dropped_full_bench = 0`, `dropped_full_normal = 0`, `unexplained_bench_loss = 0`.
- **Targets**: Lossless `1,000` devices (`500 msg/s` offered), `p95 < 250 ms` (`e2e p95 = 112.43 ms`, `post_commit p95 = 89.33 ms`), `0` duplicates, `0` DB errors — **all met** (`last_sustainable_tier = 1,000`, `first_degraded_tier = null`).

### 6.2 Dashboard Concurrency & `QA-A-005` — Before vs After

| Metric | Baseline (Phase 5) | Optimized (Phase 5B) | Δ |
| --- | --- | --- | --- |
| `api_direct` `c=10` p95 / RPS | `378.25 ms` / `44.42` | `315.39 ms` / `40.47` | `-16.6%` p95 |
| `api_direct` `c=20` p95 / RPS | `593.21 ms` / `42.60` | `532.29 ms` / `45.92` | `-10.3%` p95 |
| `web_proxy` `c=10` p95 / RPS | `388.60 ms` / `35.94` | `353.60 ms` / `38.78` | `-9.0%` p95 |
| `web_proxy` `c=20` p95 / RPS | `591.41 ms` / `54.39` | `680.42 ms` / `39.42` | `+15.1%` p95 (noise / single Uvicorn worker) |
| Post-load `/api/zones` (single client) | `32.04 ms` | `14.11 ms` | `-56.0%` |
| Post-load `/api/zones/tomato/history?limit=120` | `29.04 ms` | `17.42 ms` | `-40.0%` |
| Post-load `/api/alerts?limit=100` | `10.20 ms` | `8.76 ms` | `-14.1%` |
| Post-load `/health` / `/irrigation` | `19.17 / 54.30 ms` | `22.05 / 52.98 ms` | comparable |
| WS storm (`10×5 = 50` sessions) `ws_clients_after` | `+0s: 50`, `+1s..+10s: 0` | **`+0s..+10s: 0`** | Immediate disconnect cleanup |

- `0` HTTP errors across all `c=1..20` runs; `persistent_leak_detected = false`. Note `c=5..20` still plateaus around `~36–46 RPS` because Uvicorn runs a single worker (`--workers 1`).

### 6.3 10-Minute Soak at `1,000` Logical Devices (`600s`, `10` MQTT conns, `opt-soak.json`)

| Metric | Phase 5 Baseline (`100` dev) | Phase 5B Optimized (`1,000` dev — **10× load**) |
| --- | --- | --- |
| Offered / Achieved (msg/s) | `50` / `49.84` | `500` / `498.32` |
| Expected / Committed / Unique | `30,000 / 30,000 / 30,000` | `300,000 / 300,000 / 300,000` |
| Missing / Drops / Dupes / DB Errors | `0 / 0 / 0 / 0` | `0 / 0 / 0 / 0` (`dropped_full_bench=0`, `normal=0`) |
| Batches Committed (Avg Rows) | n/a (`1` row/tx) | `19,199` (`15.7` rows/batch incl. `1,220` normal) |
| Drain (s) / Max Q / End Q | `1.93 / 0 / 0` | `2.02 / 6 / 0` |
| Ingest p50 / p95 / p99 (ms) | `0.86 / 1.40 / 1.89` | `0.65 / 1.68 / 4.45` (max `111.42`) |
| E2E p50 / p95 / p99 (ms) | `2.10 / 3.04 / 11.91` | `20.68 / 39.40 / 81.76` (max `808.35`) |
| Post-Commit p50 / p95 / p99 (ms) | not recorded | `23.70 / 36.95 / 39.05` (max `43.57`, last `2,000`) |
| Peak CPU api / db / broker (%) | `33.03 / 31.22 / 2.19` | `72.15 / 74.91 / 16.68` |
| DB Connections (early → late) | `7.12 → 7.00` | `11.00 → 11.00` (flat) |
| Total RAM (early → mid → late MiB) | `226.72 → 232.97 → 243.92` (`+17.20`) | `272.75 → 330.47 → 409.07` (`+136.32`) |
| DB Size (start → end / final MiB) | `35.96 → 63.69` / `64.05` | `46.38 → 308.12` / `312.23` |
| Verdict | Sustainable | **Sustainable** (`degraded_reasons=[]`) |

- Per-service RAM delta (first → last sample): `api` `56.07 → 58.89 MiB` (`+2.82 MiB`), `web` `51.82 → 50.68`, `broker` `2.69 → 4.27`, `simulator` `14.64 → 14.89`, **`db` `112.40 → 284.50 MiB` (`+172.10 MiB`)** as Postgres buffered the rapidly growing `46.38 → 308.12 MiB` table and indexes (`+261.74 MiB` on disk in 10 minutes).

### 6.4 Remaining Bottlenecks & Limitations
- **Unbounded table growth**: `1,000` devices at `500 msg/s` adds `~300 MiB / 10 min` (`~1.8 GiB/h`); production needs retention/partitioning before multi-day soak.
- **Single-process API**: Uvicorn runs 1 worker (required for in-process MQTT/WS state), capping concurrent HTTP reads around `~40–46 RPS`.
- **Single-host pooled load**: Benchmarks still used `10` pooled MQTT connections on one WSL2 host (not `1,000` independent TCP/TLS sockets or physical hardware).
- **Queue tail & `post_commit` sample window**: `post_commit_latency_ms` reflects the last `2,000` committed batches on `/health`, whereas `e2e_latency_ms` covers all `300,000` persisted rows; `1,000`-dev 60s tier saw `e2e p99 = 681.3 ms` (max `951.6 ms`), while the 10-min soak stabilized at `e2e p99 = 81.8 ms`.

---

## 7. Phase 6 — Proxy Latency Recheck, Storage Growth, Retention & Operations (`2026-12-24`)

### 7.1 Web Proxy Latency Recheck (`c=20`, 3 Equivalent Runs)
Investigated the Phase 5B single-run increase on `web_proxy c=20` (`591.41 ms → 680.42 ms` p95) using three alternating-order runs (`80` requests/target/run = `480` total requests, same 5 read-only endpoints, `0` errors) on a fresh isolated `verdant-qa` stack (`:28000` API / `:25173` Web, ~150 rows).

| Run (Order) | `api_direct` RPS | `api_direct` p50 / p95 / p99 (ms) | `web_proxy` RPS | `web_proxy` p50 / p95 / p99 (ms) |
| --- | --- | --- | --- | --- |
| Run 1 (`api → web`) | `74.43` | `249.66 / 331.84 / 377.22` | `43.96` | `389.88 / 713.09 / 744.96` |
| Run 2 (`web → api`) | `54.38` | `359.91 / 452.31 / 457.65` | `61.42` | `302.05 / 408.63 / 477.32` |
| Run 3 (`api → web`) | `71.25` | `279.83 / 385.06 / 445.14` | `82.36` | `246.86 / 316.40 / 327.56` |
| **Summary (median)** | **`71.25`** | **`279.83 / 385.06` (range `331.8–452.3`)** | **`61.42`** | **`302.05 / 408.63` (range `316.4–713.1`)** |

- **Diagnosis**: Not a reproducible proxy regression. Run 1's `713.09 ms` spike affected `/health` (`713.09 ms`) equally with `/api/analytics/irrigation` (`702.50 ms`), pointing to cold Node/Vite proxy connection setup or WSL2 scheduling jitter. In Runs 2 and 3, `web_proxy` beat `api_direct` on p95 (`408.6` vs `452.3 ms`; `316.4` vs `385.1 ms`).
- **Context note**: Absolute latencies here are lower than Phase 5B's `532–680 ms` because `verdant-qa` had a fresh small table instead of ~55,800 post-tier benchmark rows. No architectural rewrite from `vite preview` to Nginx is warranted for this local demo.

### 7.2 Low-Load Micro-Batching Trade-Off
`INGEST_BATCH_MAX_WAIT_MS=20` intentionally waits up to `20 ms` to coalesce writes when traffic is light:
- `10–250` devices (`5–125 msg/s`): `e2e p95` rises from `2.69–2.87 ms` (1-row commit) to `23.85–44.25 ms` — still >5× below the `250 ms` target.
- `500` devices (`250 msg/s`): `e2e p95` improves `98.11 → 40.45 ms` (`-58.8%`) and `db` CPU drops `73.98% → 19.95%`.
- `1,000` devices (`500 msg/s`): `e2e p95` improves `4,486.2 → 112.4 ms` (`-97.5%`) and loss drops `44.62% → 0%`.
- Operators needing `<5 ms` single-device latency can set `INGEST_BATCH_SIZE=1` or `INGEST_BATCH_MAX_WAIT_MS=0` via env vars.

### 7.3 Storage Growth, Retention, Indexes, Backups & Partitioning
- **Observed growth (measured)**:
  - `4` live simulator zones (`2 msg/s`, default demo): `~172,800 rows/day` (table + indexes roughly `~180–210 MiB/day` scaled conservatively from the 10-min `1,000`-device soak ratio of `~1,040 bytes/row` incl. indexes, unmeasured directly over 24h).
  - `100` devices (`50 msg/s`, Phase 5 soak): `35.96 → 63.69 MiB` in `10 min` (`+27.73 MiB` ≈ `~166 MiB/h`, `~3.9 GiB/day`).
  - `1,000` devices (`500 msg/s`, Phase 5B soak): `46.38 → 308.12 MiB` in `10 min` (`+261.74 MiB` ≈ `~1.53 GiB/h`, `~36.8 GiB/day`, excluding WAL/backups).
- **Retention (`api/retention.py`)**: Automatic deletion is **OFF by default** (`RETENTION_ENABLED=false`, `RETENTION_DRY_RUN=true`). CLI defaults to `--dry-run` and requires `--execute` for deletion. Deletes run oldest-first (`ORDER BY recorded_at ASC, id ASC LIMIT batch_size`), commit per bounded batch (`RETENTION_BATCH_SIZE=1000`), and cap per invocation (`RETENTION_MAX_BATCHES_PER_RUN=10`) so writers are never starved by a single huge transaction. Note: PostgreSQL `DELETE` marks dead tuples for autovacuum reuse rather than shrinking disk files immediately.
- **Indexes (9 custom indexes verified via `api/verify_db.py`)**: `telemetry` carries `telemetry_event_unique (device_id, boot_id, seq)` plus `(device_id, recorded_at DESC, id DESC)`, `(zone, recorded_at DESC, id DESC)`, `(recorded_at DESC)`, `(device_id, received_at DESC, id DESC)`, and two partial live-device indexes (`WHERE device_id NOT LIKE 'bench-%'`). On production workloads without `bench-` traffic, drop the redundant duplicate indexes to cut write amplification and storage overhead.
- **Backup considerations**: For local volumes use `docker compose exec db pg_dump -U nursery -d nursery -Fc > backup.dump` (never delete `nursery_data` before confirming restore). Take a dump before running `--execute` retention with an aggressive cutoff. For multi-day deployments, add WAL archiving / point-in-time recovery (PITR).
- **Future partitioning**: Beyond tens of millions of rows, convert `telemetry` to native PostgreSQL declarative range partitioning by `recorded_at` (daily or weekly partitions, keeping `recorded_at` in the unique constraint `(device_id, boot_id, seq, recorded_at)` or using TimescaleDB hypertables). Dropping expired partitions becomes an O(1) metadata operation with immediate disk reclamation and zero autovacuum bloat.
