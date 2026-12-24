# Status
Phase: steps/5.md + Phase 5B micro-batch optimization complete; Phase 6 not started.
Live stack (untouched): `smart-nursery` (`web` `:15173`, `api` `:18000`, internal `broker`/`db`, volume `smart-nursery_nursery_data`).
Local `.env` (gitignored): `API_PORT=18000`, `WEB_PORT=15173`.
Phase 5B config (`api/config.py`): `INGEST_BATCH_SIZE=50`, `INGEST_BATCH_MAX_WAIT_MS=20`, `DB_POOL_MAX_SIZE=8`, `INGEST_QUEUE_MAXSIZE=1024`.
Changes:
- `api/db.py`, `api/ingest.py`: Multi-row tx batching, intra-batch dedupe, bad-row isolation, rollback snapshot, shutdown flush, post-commit WS publish, partial live indexes.
- `api/main.py`: Concurrent WS receive wait for immediate disconnect cleanup (`QA-A-005`).
- `/health`: Added `dropped_full_bench`, `dropped_full_normal`, `batches_committed`, `commit_latency_ms` (last 2,000 commits).
- `bench/`: Per-source reconciliation, post-commit timing, `-Prefix` flag (baseline JSON preserved).
Commands:
- `.\bench\run-bench.ps1 -Prefix opt-` (isolated `verdant-bench` `:38000`/`:35173`)
- `.\qa\run-qa.ps1` (`14/14` sim, `17/17` API, web build, QA tsc, `25/25` Playwright PASS, `46/46` controls)
Results (`BENCHMARK.md`):
- `1,000` dev (`500 mps`): `30,000/30,000` (was `16,614`; `0%` loss vs `44.62%`), `e2e p95 112.4ms` (was `4,486.2ms`, `-97.5%`), `post_commit p95 89.3ms`, `maxQ 10` (was `1,024`).
- 10m soak (`1,000` dev): `300,000/300,000`, `0` drops/dupes/errors, `e2e p95 39.4ms`, `post_commit p95 36.95ms`, `db_conns 11->11`, DB `46->308 MiB`.
- WS storm (`50` rapid reconnects): `+0s..+10s: 0` (was `+0s: 50`).
Pending: Live `smart-nursery` rebuild when owner chooses; retention/partitioning for multi-day `1,000`-dev load; single-worker `~40-46 RPS` HTTP cap.
Next action: Start `steps/6.md` when requested.
