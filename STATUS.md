# Status
Phase: QA baseline repairs complete (steps/3.md + QA-A-001..004 + minor wording); steps/4.md not started.
Live stack (unchanged during repair): `smart-nursery` (`web` `:15173`, `api` `:18000`, internal `broker`/`db`, volume `smart-nursery_nursery_data`).
Local `.env` (gitignored): `API_PORT=18000`, `WEB_PORT=15173` (host `8000`/`5173` used by unrelated processes).
Repairs applied (rebuilt/verified only on isolated `verdant-qa` `:28000`/`:25173`):
- `QA-A-001`: `AnalyticsPage.tsx` + `useNurseryStore.ts` abort + latest-request guard on history fetch.
- `QA-A-002`: `simulator/model.py` configurable MQ-135 persistence (`3`/`3`), hysteresis (`+25`/`+15`), `w=12`, frozen baseline on abnormal/active ticks (`1,400 -> 36` rows/2h, `0` `<=4.5s`).
- `QA-A-003`: `AlertsPage.tsx` `"loaded events"` label (no invented DB totals).
- UI wording: `Latest reading`, `Alert history`, `readings`, `Reset controller`, `Manual watering`, `Readings stored`, `Duplicates`.
- `qa/run-qa.ps1`: builds `simulator`/`api` before unit tests; runs `verdant-qa` isolated & tears down.
Commands:
- `.\qa\run-qa.ps1` (`13/13` sim, `12/12` API, web build, QA tsc, `20/20` Playwright PASS, `39/39` controls)
- `.\qa\run-qa.ps1 -Suite quick` (11-test smoke subset)
Details & before/after metrics: `QA-REPORT.md`. Raw artifacts: `qa/artifacts/`.
Pending: Rebuild/roll `smart-nursery` `simulator`/`web` when owner is ready to deploy repairs live. `QA-A-005` (`ws_clients` brief close lag) deferred to Phase 5.
Next action: Deploy repairs to live stack if desired, then start `steps/4.md` when requested.
