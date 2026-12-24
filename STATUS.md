# Status
Phase: Phase 6 / Section D local release readiness complete (ready for local/portfolio release).
Live stack (untouched): `smart-nursery` (`web` `:15173`, `api` `:18000`, internal `broker`/`db`, volume `smart-nursery_nursery_data`).
Local `.env` (gitignored): `API_PORT=18000`, `WEB_PORT=15173`; `.env.example` added with safe placeholders.
Interfaces & config: Telemetry v1 unchanged; `/health` adds `retention` status + Phase 5B `commit_latency_ms`/`dropped_full_*`.
Retention (`api/retention.py`): `RETENTION_ENABLED=false`, `RETENTION_DRY_RUN=true` defaults; CLI `--dry-run`/`--execute` bounded batches.
Fixes: `QA-D-001` (`AutomationPage` `<dl>`), `QA-D-002` (`CommandLog` keyboard scroll region); `0` axe violations on all 6 pages.
Commands:
- `.\qa\run-qa.ps1` (full Chromium + `verify_db.py` + retention dry-run) | `-Suite quick` | `-Suite cross-browser`
- `.\bench\run-bench.ps1 -Prefix opt-` (isolated `verdant-bench` `:38000`/`:35173`)
- `docker compose exec api python -m retention --dry-run`
Verified (isolated `verdant-qa`, torn down cleanly):
- Unit: `14/14` sim, `22/22` API (`+5` retention); `verify_db.py`: `4/4 PASS` (fresh, pre-5, v1, bounded retention).
- Web build & QA tsc: PASS; Proxy `c=20` 3-run recheck: `0` errs (`api` `385.1ms` / `web` `408.6ms` median p95; jitter, no rewrite).
- Playwright: Chromium `26/27` full pre-a11y + `13/13` `@quick` post-fix; Firefox `12/12` + WebKit `12/12` (`@quick`, `1` skip each).
- Phase 5B (reused): `1,000` dev `300,000/300,000` 600s soak, `0` loss, `e2e p95 39.4ms`, `post_commit p95 36.95ms`.
Docs: `README.md` (+5 live `docs/screenshots/*.png`), `API.md`, `BENCHMARK.md`, `QA-REPORT.md`, `DEMO.md`, `INTERVIEW.md`, `.github/workflows/ci.yml`.
Pending: GitHub-hosted CI not yet executed; live `smart-nursery` rebuild optional; TLS/ACLs, partitioning & physical ESP32 future scope.
Next action: Owner reviews diffs and optionally runs `docker compose up --build -d --wait` to refresh live stack.
