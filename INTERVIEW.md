# Verdant — Technical Architecture & Interview Guide (`INTERVIEW.md`)

## Architecture Overview
Verdant connects a Python plant-zone simulator (`simulator/`) to a FastAPI ingestion/control service (`api/`) and a React/TypeScript dashboard (`web/`) through an internal Mosquitto MQTT broker and PostgreSQL 16 database. All services run via Docker Compose with loopback-only host bindings (`127.0.0.1`) for the UI and API and no published host ports for the broker or database.

Key implementation boundaries:
- **Telemetry v1 contract (`CONTRACT.md`)**: QoS 1, non-retained UTF-8 JSON on `nursery/v1/{device_id}/telemetry` with strict JSON type/finite checks, topic-vs-payload `device_id` matching, and UTC timestamps.
- **Transactional micro-batch writer (`api/ingest.py`, `api/db.py`)**: Bounded in-memory queue (`1,024`) feeds a single writer thread that drains up to `50` items or waits `20 ms`, deduplicates intra-batch keys in FIFO order, inserts via multi-row `INSERT ... ON CONFLICT DO NOTHING RETURNING`, evaluates alert state transitions, applies command acks, commits once, and publishes WebSocket events only *after* `conn.commit()`.
- **Fail-safe local control (`simulator/model.py`)**: Hysteresis bands, `invalid_soil` immediate pump halt, `8`-tick / `16 s` monotonic runtime deadline, `timeout_lock` latch rejecting `manual_water` until explicit `reset`, and `blackout` simulation preserving local safety with `recovery_summary`.
- **Frontend state & concurrency safety (`web/src/useNurseryStore.ts`, `AnalyticsPage.tsx`)**: Snapshot + ID-based replay (`since_telemetry_id`, `since_alert_id`), `AbortController` + monotonic request sequence guards on history fetches, and bounded client-side history/alert arrays.
- **Retention & migrations (`api/retention.py`, `api/db.py`, `api/verify_db.py`)**: Idempotent `SCHEMA_SQL` verified on fresh, pre-Phase-5, and minimal v1 disposable DBs; configurable telemetry retention defaults to `RETENTION_ENABLED=false` and `RETENTION_DRY_RUN=true`.

---

## 20 Technical Interview Questions & Concise Answers

1. **Why MQTT instead of REST polling for device telemetry?**
   MQTT provides lightweight persistent pub/sub over TCP with QoS 1 delivery guarantees, clean topic scoping (`nursery/v1/{device_id}/telemetry`), bidirectional command/ack topics, and natural decoupling between device outages and the ingestion API.

2. **Why `retain=false` on telemetry and commands?**
   Retained stale telemetry tricks dashboards into showing old soil data as fresh on reconnect; retained commands could accidentally re-trigger watering or blackouts after a device reboots.

3. **How does MQTT QoS 1 stay idempotent end-to-end?**
   QoS 1 guarantees *at-least-once* delivery, so retries produce duplicates. Every reading carries `(device_id, boot_id, seq)` enforced by a PostgreSQL `UNIQUE` constraint, paired with FIFO intra-batch deduplication and `ON CONFLICT DO NOTHING RETURNING id`. Commands use client/server UUID `command_id` with a `commands` primary key and `duplicate_count` tracking.

4. **Why separate `recorded_at`, `received_at`, and `persisted_at`?**
   `recorded_at` captures device event time; `received_at` marks API MQTT arrival (used for honest staleness); `persisted_at` uses Postgres `clock_timestamp()` to split transport latency (`ingest`) from DB write/queue latency (`e2e`).

5. **How did you fix the `1,000`-device bottleneck without losing durability?**
   Profiling showed single-row `INSERT` + `COMMIT` saturated at `~250 commits/s`, filling the `1,024`-slot queue (`44.62%` loss). Bounded micro-batching (`INGEST_BATCH_SIZE=50`, `INGEST_BATCH_MAX_WAIT_MS=20`) keeps full Postgres durability while amortizing fsync across batches — lifting sustained `1,000`-device throughput to `473.2 msg/s` (60s tier) / `498.3 msg/s` (10m soak) with `0` loss.

6. **What happens if one row in a 50-row micro-batch fails a DB constraint?**
   The batch raises `DataError`/`IntegrityError`, rolls back, restores the in-memory alert-state snapshot (`_restore_alert_state`), and replays each item individually so only the single bad item increments `rejected` while the remaining 49 valid rows commit cleanly.

7. **What is the trade-off of `INGEST_BATCH_MAX_WAIT_MS=20`?**
   At low traffic (`10–250` devices), `e2e p95` rises from `~2.7 ms` to `~24–44 ms` while waiting to coalesce writes. That stays >5× under the `250 ms` budget while cutting DB CPU by `73%` at `500` devices and eliminating loss at `1,000`.

8. **What is the difference between `e2e_latency_ms` and `post_commit_latency_ms`?**
   `e2e` measures `persisted_at - recorded_at` using `clock_timestamp()` *inside* the transaction before fsync across all rows. `post_commit` measures wall-clock time *after* `conn.commit()` completes (buffered in a bounded `deque(maxlen=2000)` on `/health`), reflecting true durability latency visible to subscribers.

9. **Why publish WebSocket messages only after `conn.commit()`?**
   Publishing inside or before the transaction risks showing ghost readings or phantom alerts if the commit fails and rolls back. Post-commit fan-out guarantees every streamed ID exists in PostgreSQL for replay and refresh.

10. **How did you fix the WebSocket client count lag (`QA-A-005`)?**
    `/ws` previously blocked on `client.queue.get()` with a `10 s` timeout without reading incoming close frames. Using `asyncio.wait((queue_task, recv_task), return_when=FIRST_COMPLETED)` detects `websocket.disconnect` immediately — dropping a `50`-connection storm from `+0s: 50` to `+0s: 0`.

11. **How does WebSocket reconnection avoid missing or duplicating events?**
    Clients reconnect with exponential backoff, receive a `snapshot` containing `latest_telemetry_id` / `latest_alert_id`, and optionally replay rows with `since_telemetry_id` / `since_alert_id`. The frontend deduplicates by DB row `id` and caps history/alert arrays.

12. **Why use a bounded ingestion queue (`1,024`) instead of an unbounded queue?**
    Under sustained DB outage or overload, an unbounded queue grows memory until OOM-kill. A bounded queue sheds excess load deterministically via `dropped_full` counters (split into `bench` vs `normal`) and keeps API memory flat (`~56–59 MiB` during the 10-minute soak).

13. **Why hysteresis instead of a single moisture threshold?**
    A single cutoff causes relay chatter whenever sensor noise crosses the line (wearing out pumps/valves). Separate `low` (turn ON) and `high` (turn OFF) thresholds create a deadband. We applied the same pattern to `MQ-135` (`+25` on / `+15` off, 3-tick persistence, wider 12-tick window, baseline freeze), cutting false flaps by `97.4%` (`700 → 18` opens over 2 simulated hours).

14. **How do you prevent a stuck/missing soil reading or outage from flooding plants?**
    `soil_percent=None` (`invalid_soil`) immediately halts the pump. Any watering run is bounded locally by both `8` ticks and a `16 s` monotonic clock deadline; exceeding it latches `timeout_lock`, turns the pump off, and rejects remote `manual_water` until an explicit `reset`.

15. **What UI race condition did Playwright catch and how was it fixed?**
    `QA-A-001`: switching `Tomato` (`480 pts`, delayed `1.5 s`) to `Aloe` let the slow `Tomato` response overwrite `Aloe` charts. Fixed in `AnalyticsPage.tsx` with `AbortController` cancellation forwarded through `loadZoneHistory` plus a monotonic request ID ref guarding data, loading, and error updates.

16. **How did you handle storage growth and safe cleanup?**
    At `1,000` devices (`500 msg/s`), Postgres grew `+261.74 MiB` in `10 min` (`~36.8 GiB/day`). Added `api/retention.py` with automatic deletion **OFF** by default (`RETENTION_ENABLED=false`, `RETENTION_DRY_RUN=true`), oldest-first bounded delete batches (`1,000` rows/tx, `10` batches/run), and a dry-run CLI. Long-term scale calls for range partitioning by `recorded_at`.

17. **Why single-worker Uvicorn (`--workers 1`) and what does it limit?**
    In-process MQTT client state, the bounded writer queue, active-alert cache, and WebSocket hub live inside one process. That simplifies consistency but caps concurrent HTTP reads at `~40–75 RPS` on this WSL2 host. Horizontal scaling requires externalizing WS fan-out (e.g., Redis pub/sub) and moving ingestion to a separate worker service.

18. **Why wasn't the `680.4 ms` `web_proxy` `c=20` p95 rewritten with Nginx?**
    Three alternating-order recheck runs showed `web_proxy` spiked only in Run 1 (`713.1 ms`, hitting `/health` identically) and *beat* `api_direct` in Runs 2 and 3 (`408.6` vs `452.3 ms`; `316.4` vs `385.1 ms`), confirming transient cold-connection/WSL2 jitter rather than a proxy bottleneck.

19. **How do your tests avoid touching user data?**
    `qa/run-qa.ps1` and `bench/run-bench.ps1` refuse `smart-nursery`, assert the resolved `docker compose config` references throwaway volumes (`verdant-qa_nursery_data`), bind unused loopback ports (`28000`/`25173`, `38000`/`35173`), and restore faults in `finally` blocks. `api/verify_db.py` creates and drops uniquely named disposable databases.

20. **What are the biggest honest limitations of this system?**
    Pooled load (`10` MQTT connections, not `1,000` TLS sockets) on one WSL2 host; no physical ESP32-C6 field validation; anonymous MQTT inside an isolated Docker network (no TLS/ACL auth yet); single-process API read cap; unpartitioned `telemetry` table; and simulated weather/irrigation math rather than measured agronomic savings.

---

## 3 Draft Resume Bullets (Verified Metrics Only)
- Engineered a full-stack IoT telemetry platform (**FastAPI, MQTT/Mosquitto, PostgreSQL 16, React/TypeScript, WebSockets**) with strict JSON validation, QoS 1 idempotency, and fail-safe local pump cutoffs (`16 s` monotonic deadline + lockout verified through a `20 s` simulated outage).
- Eliminated a single-row DB commit bottleneck (`44.62%` loss at `1,000` simulated devices) via bounded transactional micro-batching (`50` items / `20 ms`), achieving **`300,000/300,000` messages committed** over a 10-minute `500 msg/s` soak (`0` loss/dupes, `39.4 ms` e2e p95, `36.95 ms` post-commit p95, `10` pooled MQTT connections).
- Built an isolated Docker Compose QA pipeline (**Playwright, axe-core, unittest, GitHub Actions**) covering unit, migration, retention, broker-restart, and cross-browser tests — resolving an analytics race condition (`QA-A-001`), a WS disconnect lag (`QA-A-005`), and reducing MQ-135 false alert flapping by **`97.4%`** (`700 → 18` opens over 2 simulated hours).
