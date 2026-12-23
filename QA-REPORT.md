# Verdant — QA Report (Common + Section A Baseline)

- **Revision**: `d105b6e` (plus uncommitted `compose.yaml`, `STATUS.md`, `web/`, `Verdant-QA.md`)
- **Date**: `2026-12-23`
- **Scope**: `Verdant-QA.md` Common + Section A (testing and reporting only; **no application code fixes**)
- **Environment**: Windows host, Docker `29.10.1`, Compose `v5.8.1`, Node `v24.15.0`, `@playwright/test@1.59.1`, Chromium (`chromium-1217`, desktop `1440x900`, tablet `768x1024`, mobile `390x844`)
- **Isolation**: Fresh Compose project `verdant-qa` (`qa/qa.env`, `--env-file`), loopback ports `127.0.0.1:28000` (API) / `127.0.0.1:25173` (Web), private network `verdant-qa_default`, throwaway volume `verdant-qa_nursery_data`. Existing `smart-nursery` stack, `.env`, ports (`18000`/`15173`), and `smart-nursery_nursery_data` remained untouched and running.
- **Artifacts**: Raw JSON/HTML reports, failure screenshots, traces, logs, and `alert-metrics.json` live in `qa/artifacts/` (ignored via `qa/.gitignore`).

## Commands & Executed Counts

| Run | Command | Result |
| --- | --- | --- |
| Full run 1 (unit + build + 20 specs) | `powershell -ExecutionPolicy Bypass -File .\qa\run-qa.ps1` | Simulator `11/11 PASS`, API `12/12 PASS`, Web `tsc --noEmit && vite build PASS`, QA `tsc --noEmit PASS`, Playwright `11 PASS / 9 FAIL` (7 selector/harness issues + 2 app/synthetic findings) |
| Full run 2 (after harness-only fixes) | `powershell -ExecutionPolicy Bypass -File .\qa\run-qa.ps1 -SkipUnit -SkipBuild` | Playwright `18 PASS / 2 FAIL` (`01-global-overview` synthetic reload bug in harness; `02-zones-analytics` real race bug) |
| Quick subset run 3 (`@quick`) | `powershell -ExecutionPolicy Bypass -File .\qa\run-qa.ps1 -Suite quick -SkipUnit -SkipBuild` | Playwright `11/11 PASS` (`60.0s`) |

**Unique Playwright scenarios executed**: `20` (`18 PASS` latest executed, `1 FAIL` real app defect `QA-A-001`, `1 FAIL/RETEST NEEDED` synthetic harness fix not yet re-run `QA-A-004`). Total Playwright test executions across runs 1–3: `51` (`40 PASS`, `11 FAIL`).

**One-command reusable runners**:
- Full suite: `.\qa\run-qa.ps1`
- Quick subset (`@quick`): `.\qa\run-qa.ps1 -Suite quick`

## Open Findings (Severity Ordered)

| ID | Severity | Status | Component | Summary & Evidence |
| --- | --- | --- | --- | --- |
| `QA-A-001` | High | FAIL | `web/src/pages/AnalyticsPage.tsx` | **Delayed history response overwrites newly selected zone.** Switching `Tomato` (`480 pts`, delayed `1.5s` `[synthetic]`) to `Aloe` left the summary header reading `Aloe`, while KPI cards/charts rendered `Tomato` data. Run 1: `\|uiAvg - aAvg\| = 24.91` vs `\|uiAvg - tAvg\| = 0.29`. Run 2: `26.36` vs `0.04`. Likely cause: `fetchWindow` has no `AbortController` or request-sequence guard. Repro: run `02-zones-analytics.spec.ts` delayed-response test. |
| `QA-A-002` | High | FAIL (data quality) | `simulator/model.py` (`_update_warnings`) | **Excessive single-tick `mq135_trend` warning/clear flapping.** Isolated QA (~2 min): `14` opens + `14` clears = `28/44` alert rows (`63.6%`); `13/14` (`92.9%`) cleared within `<= 4.5s` (`aloe` 3/3, `mint` 5/5 at `2s`, `orchid` 3/3, `tomato` 2/3, max `6s`). Read-only audit of live `smart-nursery` (~2h): `626` opens + `626` clears = `1,252/2,211` alert rows (`56.6%`); **median active duration `2.00s`** (single tick); `596/626` (`95.2%`) cleared `<= 4.5s` (`aloe` 134/142, `mint` 157/165, `orchid` 149/156, `tomato` 156/163, max `8s`). Confirmed **not** replay duplicates (`0` duplicate alert IDs, `0` duplicate telemetry `(device_id, boot_id, seq)`, `0` consecutive same-state transitions). Cause: i.i.d. uniform `rng.randint(480, 530)` triggers on a single draw `>= baseline + 25.0` without multi-tick persistence, flooding `GET /api/alerts?limit=150`. |
| `QA-A-003` | Medium | FAIL (UX accuracy) | `web/src/pages/AlertsPage.tsx` | **Loaded buffer mislabeled as total stored DB events.** UI renders `"Showing X of Y stored events"`, where `Y` is the client array size (`GET /api/alerts?limit=150`, capped at `MAX_ALERTS = 200`). On the running stack, DB holds `2,211` rows while UI loads `150`. (In fresh isolated QA with `44`–`45` rows, `displayed_total_in_ui` matched total.) |
| `QA-A-004` | Low | NOT RUN (post-edit) | `qa/tests/01-global-overview.spec.ts` | **`[synthetic]` loading/empty/503 test.** Run 1 showed WS `snapshot` arrives before delayed REST `/api/zones`, bypassing `[aria-busy="true"]`. Run 2 hit a harness issue where `page.goto("/#overview")` on the same hash did not reload SPA state for Empty/503 sub-steps. Updated test to use `page.reload()`; not yet re-run in this session. |
| `QA-A-005` | Low | Observation | `web/vite.config.ts` / `api/main.py` | **Transient `ws_clients: 2` briefly after rapid reload.** Run 1 asserted `ws_clients === 1` after `800ms` and saw `2`. Run 2 and Quick Run 3 polled up to `5s` and consistently settled at `1`. Likely normal close handshake lag; track in Phase 5. |

## Scenario Matrix (Section A)

| Area | Scenario / Check | Expected | Actual | Status |
| --- | --- | --- | --- | --- |
| A.1 | Navigate 6 pages, `View all alerts`, `Open lab`, refresh preserves `#hash` | Clean routes, 0 console/network errors | All 6 routes and links passed, 0 errors | PASS |
| A.1 | Keyboard zone tabs (`ArrowRight`, `End`, `Home`), rapid switching, reload | Selected zone & `ws_clients === 1`, no bleed | Passed after polling close lag (`QA-A-005`) | PASS |
| A.1 | 10s live updates vs `/api/zones` & pump totals + Refresh button | `seq` advances, values track backend | `seq` advanced >2 ticks, totals aligned | PASS |
| A.1 | `[synthetic]` Loading skeleton, empty state, slow API, 503 + Retry | Skeleton, empty copy, 503 banner & recovery | Needs post-edit rerun (`QA-A-004`) | NOT RUN |
| A.2 | Zones 15-row table, descending seq, UTC, thresholds, pump reason | ≤15 rows, descending, exact UTC format | Passed | PASS |
| A.2 | Analytics `60/120/240/480 pts`, `Reload`, recomputed averages/duty, tooltip, 120-pt live cap | Math within rounding, tooltip visible, cap ≤120 | Passed | PASS |
| A.2 | `invalid_soil` reading on `orchid` | Shows `Invalid` / `Soil sensor fault`, never `0%` | Passed (restored in `finally`) | PASS |
| A.2 | `[synthetic]` Delayed `Tomato` `480 pts` response after switching to `Aloe` | Displays `Aloe` data only | Overwritten by `Tomato` (`QA-A-001`) | FAIL |
| A.3 | `Auto mode`, `Pump off`, `Run pump` (4s), decimal thresholds, audit, reload persistence | Ack + telemetry effect + persists on reload | Passed (restored in `finally`) | PASS |
| A.3 | Manual duration boundaries (`""`, `0`, `1`, `16`, `17`, `-1`, `2.5`) & thresholds (`0/100`, `40/40`, `60/40`, `""`, `-1/50`, `20/101`, API `"abc"`) | Invalid rejected, prior live values intact | Passed | PASS |
| A.3 | `Reset` without vs with `clear_faults` checkbox | Default preserves fault; checked clears fault | Passed | PASS |
| A.3 | Unsaved edit survives tick, double-click Save, two-tab WS sync, switch zone while pending | No input clobber, tab 2 updates, original zone targeted | Passed | PASS |
| A.4 | Zone/type filters, `Active entries only`, combined filter, empty state, active count vs API | Accurate filtering & active badge parity | Passed | PASS |
| A.4 | Alert churn, `mq135_trend` short cycles, duplicate IDs, stored-vs-loaded count | No dupes; stable warnings; honest total label | `0` dupes; excessive `mq135_trend` flaps (`QA-A-002`) & misleading total copy (`QA-A-003`) | FAIL |
| A.5 | `Simulated rain`, `no_flow`, `invalid_soil` (halts pump), `stuck_soil` (`soil_stuck`), `Clear all` | Exact backend state & ack | Passed (restored in `finally`) | PASS |
| A.5 | Blackout boundaries (`0/1/60/61`) & 20s outage on `tomato` | `0/61` rejected, `stale` >6s, 3 others live, cmd expires, auto recovery summary | Passed (restored in `finally`) | PASS |
| A.5 | Browser offline/online WS reconnect & replay | Reconnects cleanly, `ws_clients === 1`, no duplicate IDs | Passed | PASS |
| A.6 | `390x844`, `768x1024`, `1440x900` overflow, drawer open/close/`Escape`, `SIMULATED` visible | Zero overflow/clipping across all 6 pages | All 3 viewports passed (`18/18` checks) | PASS |

## Control Inventory & Coverage Gaps

All **39 interactive controls** inventoried from `web/src/`:
- **Covered (36)**: Sidebar nav (`6`), mobile open/close/Escape (`3`), TopBar Refresh (`1`), ZoneSelector tabs (`4`), ZoneControls (`Auto`, `Pump off`, duration input, `Run pump`, low/high inputs, `Save thresholds`, `clear_faults` checkbox, `Reset`) (`9`), FaultPanel (`rain`, `Clear all`, `no_flow`, `invalid_soil`, `stuck_soil`, blackout input, `Start blackout`) (`7`), Overview links (`View all alerts`, `Open lab`) (`2`), Analytics window buttons (`60/120/240/480`) + `Reload` (`5` grouped), Alerts filters (zone select, type select, active-only checkbox) (`3`).
- **Partially covered / conditional (3)**: Mobile drawer backdrop click (`NOT RUN` — close tested via nav click & `Escape`), Global error `Retry` / Empty `Retry connection` (`QA-A-004`), `Dismiss status message` button (`NOT RUN`).
- **Product coverage gaps (unavailable in UI)**:
  - No UI controls for `ttl_seconds` or client-supplied `command_id` (duplicate command testing is API/MQTT-only).
  - No server-side alert pagination, "load older" button, or date/time range picker (`since`/`until`) on Analytics.
  - No manual WS reconnect button.
  - No direct Lab triggers for `motion`, `high_temp`, or `mq135_trend` (only naturally occurring).
  - Phase 4 one-click demo scenario not yet implemented (expected prior to `steps/4.md`).
  - Firefox and WebKit not yet run (scheduled in Section D).

## Next Action
Review `QA-A-001` (Analytics race), `QA-A-002` (MQ-135 debounce/persistence criteria), and `QA-A-003` (Alerts total copy) before Phase 4 repairs, and re-run `01-global-overview.spec.ts` `[synthetic]` test after the `page.reload()` edit.
