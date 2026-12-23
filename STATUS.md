# Status
Phase: steps/4.md (Phase 4 guided failure recovery + Section B QA) complete and verified on isolated `verdant-qa` (`:28000`/`:25173`).
Live stack (untouched): `smart-nursery` (`web` `:15173`, `api` `:18000`, internal `broker`/`db`, volume `smart-nursery_nursery_data`).
Local `.env` (gitignored): `API_PORT=18000`, `WEB_PORT=15173`.
Phase 4 additions (`API.md` updated):
- `simulator/model.py`: `local_cutoff_at`/`local_cutoff_reason`/`local_cutoff_elapsed_seconds` in `recovery_summary`, plus `set_soil` command (`0..100`, preserves lockouts).
- `api/demo.py` + `demo_runs` table: server-side `GET /api/demo/status`, `POST /api/demo/start` (`409` overlap guard), `POST /api/demo/restore` (safe mid-blackout wait + snapshot restore), WS `type: "demo"`.
- `web/src/components/DemoPanel.tsx` in Simulation Lab: one-click `Start Demo` / `Restore`, 7-step timeline, expected vs observed, evidence, PASS/FAIL summary, failure explanation.
Commands:
- `.\qa\run-qa.ps1` (`14/14` sim, `13/13` API, web build, QA tsc, `24/24` Playwright PASS, `41/41` controls)
- `.\qa\run-qa.ps1 -Suite quick` (11-test smoke subset)
Measured: Cutoff `16s` (runs 1 & 2), recovery `21.68s`/`21.69s`, `10` suppressed ticks, restore `1.3s`; broker restart recovery `8.4s` (`468 -> 472` rows, `0` dupes); `0` MQ-135 cycles.
Evidence: `QA-REPORT.md`, `qa/artifacts/phase4-metrics.json`, `qa/artifacts/broker-recovery.json`, `qa/artifacts/alert-metrics.json`.
Pending: Live `smart-nursery` rebuild (`docker compose up -d --build simulator api web`) when owner chooses; `QA-A-005` deferred to Phase 5.
Next action: Start `steps/5.md` when requested.
