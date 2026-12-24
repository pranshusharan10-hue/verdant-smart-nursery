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


---

## Repair Run Results (`2026-12-23`, Post-Fix Isolated Verification)

Original baseline findings above are preserved intact. All repairs were verified on a fresh isolated `verdant-qa` stack (`127.0.0.1:28000` / `127.0.0.1:25173`); the user's live `smart-nursery` stack remained untouched.

### Bug Runner Fix Found During Repair
- `qa/run-qa.ps1` previously ran `simulator`/`api` unit tests before `docker compose build`, which could execute stale cached images. Updated to build `simulator` and `api` first when `-SkipBuild` is unset.

### Finding Status After Repair

| ID | Prior Status | New Status | Root Cause & Fix | Before → After Evidence |
| --- | --- | --- | --- | --- |
| `QA-A-001` | FAIL | **PASS** | `AnalyticsPage.tsx` `fetchWindow` lacked cancellation and request identity guards; `useNurseryStore.ts` `loadZoneHistory` didn't forward `AbortSignal`. Added `AbortController`, monotonic `reqIdRef` guarding data/loading/error/unmount, and cleared `series` on `>120`-pt zone switch. | Delayed `Tomato` `480 pts` overwriting `Aloe` (`26.36%` vs `0.04%` avg diff) → strict delayed data & delayed `500` error regression tests both **PASS**. |
| `QA-A-002` | FAIL | **PASS** | `simulator/model.py` drew i.i.d. uniform `rng.randint(480, 530)` and flipped `mq135_trend_warning` on 1 tick while continuously updating baseline. Added env-configurable persistence (`MQ135_ACTIVATE_TICKS=3`, `MQ135_CLEAR_TICKS=3`), hysteresis (`MQ135_TREND_ON=25.0`, `MQ135_TREND_OFF=15.0`), wider rolling window (`MQ135_WINDOW_SIZE=12`), and baseline freeze on candidate/active abnormal readings. Critical pump/sensor protections unchanged. | **2h deterministic (`4×3,600` ticks)**: `700` opens / `1,400` rows / `666` (`95.1%`) `≤4.5s` → `w=6` trial: `51` / `102` / `0` (max `104s`) → **`w=12` final: `18` / `36` (`-97.4%`) / `0` `≤4.5s` (durations `6/12/26s`)**. **Isolated QA run**: `44` total alerts (`28` MQ-135, `13/14 ≤4.5s`) → **`17` total alerts (`0` MQ-135)**. Sustained `+35` stays active with frozen baseline `500.0`. |
| `QA-A-003` | FAIL | **PASS** | `AlertsPage.tsx` labeled client buffer (`limit=150`, cap `200`) as `"stored events"`. Changed to `"loaded events"` (plus `"(latest loaded window)"` when `alerts.length >= 150`); no invented DB totals. | Verified UI text matches loaded buffer (`≤200`); live DB count not fabricated. |
| `QA-A-004` | NOT RUN | **PASS** | `01-global-overview.spec.ts` reused same hash and didn't reload SPA; also added explicit clicks on `Retry connection`, `Retry`, `Dismiss status message`, and mobile drawer backdrop. | All `[synthetic]` loading, slow, empty + `Retry connection`, and `503` + `Retry` paths **PASS**. |
| `QA-A-005` | Observation | **OPEN (Phase 5)** | Transient `ws_clients: 2` briefly after rapid reload; settled to `1` within `5s` poll in every post-fix run (no persistent leak reproduced). | Monitor connection count stability under Phase 5 concurrent load. |
| `QA-A-006` | Coverage note | **Updated** | Minor UI wording applied: `Latest reading`, `Alert history`, `readings`, `Reset controller`, `Manual watering`, `Readings stored`, `Duplicates`. | **39/39 existing UI controls covered**. Product gaps (Phase 4 demo, `ttl_seconds` UI, server-side alert pagination, date pickers, Firefox/WebKit) remain out of scope for repair. |

### Post-Repair Test Execution Summary (`.\qa\run-qa.ps1`)
- Simulator unit tests (`test_model.py`): **`13/13 PASS`** (includes `test_mq135_noise_does_not_flap`, `test_mq135_sustained_anomaly_and_recovery`)
- API unit tests (`test_api.py`): **`12/12 PASS`**
- Frontend `tsc --noEmit && vite build`: **PASS**
- QA `tsc --noEmit`: **PASS**
- Playwright full isolated suite (`verdant-qa`): **`20/20 PASS`** (`2.3m`)
- Control inventory coverage: **`39/39` existing UI controls covered** (`backdrop click`, `Dismiss status message`, and `Retry`/`Retry connection` now verified)
- Raw evidence: `qa/artifacts/results.json`, `qa/artifacts/alert-metrics.json`, `qa/artifacts/run.log` (gitignored via `qa/.gitignore`).


---

## Phase 4 / Section B Verification (`2026-12-23`, Isolated `verdant-qa`)

All previous Section A and Repair evidence above is preserved intact. Phase 4 ran strictly against a fresh isolated `verdant-qa` stack (`127.0.0.1:28000` / `127.0.0.1:25173`, `verdant-qa_nursery_data`); the user's `smart-nursery` stack was not modified.

### Executed Counts (`.\qa\run-qa.ps1`)
- Simulator unit tests (`test_model.py`): **`14/14 PASS`** (`0.630s`, added `test_set_soil_and_combined_faults` + `local_cutoff_at` checks)
- API unit tests (`test_api.py`): **`13/13 PASS`** (`0.274s`, added `set_soil` validation, demo route checks, `test_demo_runner_prevents_overlap`)
- Frontend `tsc --noEmit && vite build`: **PASS**
- QA `tsc --noEmit`: **PASS**
- Playwright full isolated suite (`verdant-qa`): **`24/24 PASS`** (`4.1m`: 20 existing regression tests + 4 new Phase 4 tests)
- New UI controls added & covered: `Start Demo`, `Restore` (overlap disabled state + `409`, repeat run, mid-blackout interrupt/restore) — **`41/41`** total existing + Phase 4 controls covered.

### Phase 4 Scenario Matrix

| Scenario | Expected | Actual | Status |
| --- | --- | --- | --- |
| One-click `Start Demo` (`tomato` dry `29%`, `no_flow`, pump ON, `20s` blackout) | Overlap blocked (`409`/disabled), stale `>6s`, 3 unaffected zones advance, recovery + `local_cutoff_at` + `timeout_lock`, `manual_water` rejected, `Result: PASS` | Run 1 & Run 2 both **PASS** (`16s` cutoff, `21.68s`/`21.69s` recovery, `10` suppressed ticks, `1.3s` restore) | PASS |
| Interrupted demo `Restore` mid-blackout | Waits out blackout, restores custom original thresholds (`28`/`58`), unlocks, clears faults | **PASS** (`31.1s`) — verified live telemetry back to `28/58` | PASS |
| Combined `stuck_soil + invalid_soil`, duplicate HTTP+MQTT commands, expired MQTT command | `invalid_soil` halts pump; duplicate `200`/`duplicate_count>=1`; expired command does not execute | **PASS** (`10.1s`) | PASS |
| Stop/restart isolated QA `broker` | API detects disconnect (`mqtt_connected=false`), resubscribes, WS recovers, DB history preserved, `0` duplicate keys | **PASS** (`11.9s`; `rows 468 → 472`, `broker_recovery_ms=8428`, `duplicate_keys=0`) | PASS |
| Existing regression suite (`01`–`06`) + alert churn audit | All 20 pass, `0` MQ-135 flaps | **PASS** (`13` DB alert rows, `0` MQ-135 cycles, `0` dupes) | PASS |

### Measured Timings (`qa/artifacts/phase4-metrics.json`, `broker-recovery.json`)

| Metric | Run 1 | Run 2 |
| --- | --- | --- |
| `local_cutoff_at` (UTC) | `2026-12-23T14:44:04.470971+00:00` | `2026-12-23T14:44:30.470969+00:00` |
| `local_cutoff_elapsed_seconds` | `16` | `16` |
| `recovery_duration_seconds` | `21.68` | `21.69` |
| `suppressed_ticks` | `10` | `10` |
| `restore_duration_seconds` | `1.3` | `1.3` |
| Broker stop→recover (`verdant-qa`) | `8,428 ms` recovery / `10,281 ms` outage | `rows 468 → 472`, `0` dupes |

### Remaining Defects & Limitations
- **`QA-A-005` (Low, deferred to Phase 5)**: Transient `ws_clients: 2` briefly after rapid reload; settles to `1` within `5s` poll (no leak reproduced).
- **Phase 4 limitations**: Guided demo targets `tomato` only (per `steps/4.md`). `Restore` during blackout waits for the blackout window to expire before reset applies because suppressed commands are intentionally not buffered/bypassed. `QA-A-003` displays `16` vs `13` DB alerts during test snapshot due to live WS events arriving slightly after the SQL count query (still `<=200` loaded buffer).
- **Untested / deferred**: Multi-tier load/soak (`steps/5.md`), Firefox/WebKit (`Section D`), and deploying Phase 4 changes to the live `smart-nursery` stack (owner-controlled).


---

## Phase 5 / Section C Benchmark & Regression Results (`2026-12-23`)

Full benchmark tables, methodology, environment, and proposed optimizations are recorded in `BENCHMARK.md` (raw JSON in `bench/artifacts/`, gitignored). All runs used isolated `verdant-bench` (`:38000`/`:35173`) and `verdant-qa` (`:28000`/`:25173`); the user's `smart-nursery` stack remained untouched.

### Summary Findings
- **Device Scalability (`60s` / tier, `10` pooled MQTT conns)**: `10`, `100`, `250`, and `500` logical devices (`5–250 msg/s`) sustainable with `0` loss and `0` dupes. **Last sustainable tier**: `500` (`e2e p95 = 98.11 ms`, `maxQ = 13`, `db CPU = 73.98%`). **First degraded tier**: `1,000` (`500 msg/s` offered; `16,614` committed, `13,386` missing / `44.62%` loss, `dropped_full = 13,471`, `maxQ = 1,024`, `e2e p95 = 4,486.2 ms`). Single-row DB commit loop saturates around `~250–255` commits/s.
- **Dashboard Concurrency**: `0` errors across `c=1..20` (`api_direct` peak `48.78` RPS / `593 ms` p95 at `c=20`; `web_proxy` peak `54.39` RPS / `591 ms` p95). Post-load latency matched baseline (`10.2–54.3 ms`).
- **`QA-A-005` Resolved as Transient (No Leak)**: `50` rapid WS reconnect sessions (`10×5`, `1.79s`) → `ws_clients_before=0`, **`+0s: 50`**, **`+1s..+10s: 0`**, `persistent_leak_detected=false`. Cause: `/ws` awaits `queue.get()` without concurrently reading close frames; drops within `<1s`.
- **10-Minute Soak (`100` devices, `600s`)**: `30,000/30,000` committed, `0` missing/dupes/drops/errors, `maxQ = 0`, `e2e p95 = 3.04 ms`, DB conns flat (`7.12 → 7.00`), total RAM `226.7 → 243.9 MiB` (`+17.2 MiB` cache/buffers as DB grew `36.0 → 63.7 MiB`).
- **Irrigation Baseline Comparison (`288` ticks, `0.25 L/tick`, assumed model)**: `dry_2d_12x2` `-56.3%` to `-66.7%` volume; `rain10_2d_12x2` `-89.6%` to `-91.7%`; `dry_2d_24x3` `-41.7%` to `-55.6%` (with brief `0.35–1.74%` below-target trade-off). No physical water-saving claims.

### Regression Suite (`.\qa\run-qa.ps1`)
- Simulator unit tests: **`14/14 PASS`** (`0.651s`)
- API unit tests: **`14/14 PASS`** (includes `test_irrigation_comparison_deterministic` and `/api/analytics/irrigation` route check)
- Frontend `tsc --noEmit && vite build` & QA `tsc --noEmit`: **PASS**
- Playwright isolated suite (`verdant-qa`): **`25/25 PASS`** (`4.4m`; includes new Irrigation Comparison controls + validation test; **`46/46` UI controls covered**)

---

## Phase 5B — Micro-Batching Correctness & Regression Results (`2026-12-24`)

Full before/after tables, reconciliation, and soak measurements are appended in `BENCHMARK.md` §6 (baseline `bench/artifacts/*.json` preserved; optimized runs in `bench/artifacts/opt-*.json`). Isolated stacks `verdant-bench` and `verdant-qa` tore down cleanly; the live `smart-nursery` stack remained untouched.

### Summary Verification
- **1,000-device lossless target met (iteration 1)**: `30,000/30,000` committed (`0` loss, `0` dupes, `0` DB errors, `dropped_full_bench=0`, `dropped_full_normal=0`, `maxQ=10`, `e2e p95=112.43 ms`, `post_commit p95=89.33 ms`).
- **10-minute soak (`1,000` dev, `600s`)**: `300,000/300,000` committed, `0` drops/dupes/errors, `maxQ=6`, `e2e p95=39.40 ms`, `post_commit p95=36.95 ms`, `db_conns` flat (`11→11`), `api` RAM `56.1→58.9 MiB`, `db` RAM `112.4→284.5 MiB` (buffering `46.4→308.1 MiB` DB growth).
- **`QA-A-005` fixed**: Concurrent `websocket.receive()` wait inside `/ws` cleared `50` rapid reconnect sessions immediately (`ws_clients_after`: `+0s..+10s: 0`, improved from `+0s: 50`; `persistent_leak_detected=false`).
- **Batch correctness unit tests added (`api/test_api.py`)**: `test_batch_dedupe_and_post_commit_ws_order`, `test_batch_bad_row_isolation_and_shutdown_flush`, `test_partial_batch_low_traffic_and_dropped_bench_counters`.

### Regression Suite (`.\qa\run-qa.ps1`)
- Simulator unit tests: **`14/14 PASS`** (`0.616s`)
- API unit tests: **`17/17 PASS`** (`1.051s`)
- Frontend `tsc --noEmit && vite build` (`11.78s`) & QA `tsc --noEmit`: **PASS**
- Playwright isolated suite (`verdant-qa`): **`25/25 PASS`** (`4.3m`; **`46/46` existing UI controls covered**)
- Remaining non-blocking notes: unbounded DB growth at `1,000` dev (`~300 MiB / 10 min`), single Uvicorn worker HTTP ceiling (`~40–46 RPS`), and live `smart-nursery` stack awaiting owner rebuild.

---

## Phase 6 / Section D — Final Local Release Readiness (`2026-12-24`)

All previous Section A, Repair, Phase 4, Phase 5, and Phase 5B records above are preserved intact. All checks executed against a fresh isolated `verdant-qa` stack (`127.0.0.1:28000` / `127.0.0.1:25173`, throwaway `verdant-qa_nursery_data`, torn down cleanly afterward). Live `smart-nursery` stack (`:18000`/`:15173`), `.env`, and `smart-nursery_nursery_data` remained untouched and healthy.

### Environment & Dependencies
- Host: Windows, Docker Compose v2, Node `v24.15.0`, `@playwright/test@1.59.1`, Chromium `1217`, Firefox `148.0.2`, WebKit `26.4`.
- New dev dependency: `@axe-core/playwright` in `qa/package.json` + `qa/package-lock.json` (`+2` packages, `0` vulnerabilities). No new production dependencies.

### Commands & Executed Counts

| Check | Command | Result |
| --- | --- | --- |
| Simulator unit tests | `docker compose -p verdant-qa ... run --rm --no-deps simulator python -m unittest -v` | **`14/14 PASS`** (`0.615s`) |
| API & retention unit tests | `docker compose -p verdant-qa ... run --rm --no-deps api python -m unittest -v` | **`22/22 PASS`** (`1.080s`; `17` existing + `5` retention) |
| DB migrations & bounded retention | `docker compose -p verdant-qa ... exec -T api python verify_db.py` | **`4/4 PASS`** (`fresh_idempotent`, `pre_phase5_upgrade`, `minimal_v1_upgrade`, `retention_bounded_batches`) |
| Retention CLI dry-run | `docker compose -p verdant-qa ... exec -T api python -m retention --dry-run` | **`PASS`** (`mode: DRY-RUN`, `eligible_before: 0`, `deleted_rows: 0`, `7.52 ms`) |
| Frontend build & QA type-check | `npm run --prefix web build; npm run --prefix qa typecheck` | **`PASS`** (`13.15s` pre-fix, `11.86s` post-fix) |
| Proxy `c=20` 3-run recheck | `python scratch/proxy_recheck.py` (alternating order, `480` reqs) | **`0` errors** (`api_direct` p95 median `385.06 ms`; `web_proxy` median `408.63 ms`; details in `BENCHMARK.md` §7.1) |
| Chromium full suite (pre-a11y fix) | `npm --prefix qa test` (`27` unique scenarios) | `26 PASS / 1 FAIL` (`08-a11y-keyboard` caught 2 real `serious` WCAG defects — fixed below) |
| Chromium `@quick` (post-a11y fix) | `npm --prefix qa run test:quick` | **`13/13 PASS`** (`1.3m`, **`0` axe-core violations across all 6 pages**) |
| Firefox `@quick` (post-a11y fix) | `npm --prefix qa run test:firefox` | **`12/12 PASS`, `1` skipped** (`1.4m`; `axe-core` runs in Chromium only) |
| WebKit `@quick` (post-a11y fix) | `npm --prefix qa run test:webkit` | **`12/12 PASS`, `1` skipped** (`2.2m`; `axe-core` runs in Chromium only) |

- **Unique Playwright scenarios**: `27` (`25` existing regressions + `2` new accessibility/keyboard tests). Note honestly: after the 2 semantic HTML accessibility edits (`AutomationPage.tsx`, `CommandLog.tsx`), the `@quick` subset (`13` Chromium, `12` Firefox, `12` WebKit) was re-run covering both edited pages; non-`@quick` specs (`07-phase4-recovery`, synthetic/boundary specs) passed right before those edits and were not repeated a second time.
- **One-command local runners**: `.\qa\run-qa.ps1` (full Chromium + migrations + retention), `.\qa\run-qa.ps1 -Suite quick`, `.\qa\run-qa.ps1 -Suite cross-browser`.

### Section D Findings & Fixes

| ID | Severity | Status | Component | Summary & Evidence |
| --- | --- | --- | --- | --- |
| `QA-D-001` | Medium (WCAG `serious`) | **PASS (fixed)** | `web/src/pages/AutomationPage.tsx` | `<dl>` contained `<p>` directly inside group `<div>` alongside `<dt>`/`<dd>` (`axe-core` `definition-list`). Moved `<p>` inside `<dd>` (visually identical). Post-fix `axe-report.json`: `violations: []`. |
| `QA-D-002` | Medium (WCAG `serious`) | **PASS (fixed)** | `web/src/components/CommandLog.tsx` | Scrollable `.overflow-x-auto` table wrapper lacked keyboard access on `#lab` (`axe-core` `scrollable-region-focusable`). Added `tabIndex={0}`, `role="region"`, `aria-label="Command history table"`, and focus ring. Post-fix `axe-report.json`: `violations: []`. |

### Measured Phase 6 Verification Metrics (`qa/artifacts/*.json`)
- **Alerts & duplicates**: `112` DB alert rows (`112` displayed in UI), `0` duplicate alert IDs, `0` duplicate telemetry keys, `0` same-state consecutive transitions, `mq135_trend`: `2` cycles (`aloe 8s`, `orchid 12s`, **`0` cycles `<= 4.5s`**).
- **Phase 4 guided demo**: Run 1 & Run 2 both `PASS`; `local_cutoff_elapsed_seconds=16`, recovery `21.34s` / `21.83s`, `suppressed_ticks=10`, restore `1.3s` / `1.31s`.
- **Broker stop/restart**: `rows 2255 → 2259`, `duplicate_keys=0`, `broker_recovery_ms=8438`, `total_outage_ms=10090`.
- **Control coverage**: **`46/46`** UI controls covered across desktop (`1440×900`), tablet (`768×1024`), and mobile (`390×844`). Zero flaky failures observed.

### Historical limitations at the Phase 6 handoff
- **GitHub-hosted CI**: `.github/workflows/ci.yml` validated locally via YAML parse only; **NOT RUN** on GitHub Actions yet.
- **Full non-`@quick` specs on Firefox/WebKit**: Only `@quick` critical flows (`12/12` each) ran on Firefox/WebKit; `07-phase4-recovery` and synthetic specs ran on Chromium only.
- **Live `smart-nursery` stack**: Still runs the pre-Phase-6 image until owner runs `docker compose up --build -d --wait`.
- **Production limitations**: Pooled single-host load (`10` MQTT conns), single-worker Uvicorn read cap (`~40–75 RPS`), unpartitioned `telemetry` table, anonymous local broker, no physical ESP32 validation.

### Historical Phase 6 recommendation
**Local demo / portfolio release.** The original post-fix run covered the quick suite. The full rerun is recorded below. Before any public or hardware deployment, add Mosquitto TLS/ACLs, PostgreSQL partitioning, and multi-worker/externalized pub/sub.

## Verdant 1.1.0 · 24 December 2026

The owner confirmed the prior PR #7 merge and two successful CI checks. This section supersedes the older backlog and test totals for the updated source. The new workflow has yet to run on GitHub.

### Verified on the updated code

| Check | Result | Scope |
| --- | --- | --- |
| Python | 15 simulator and 25 API tests passed | Includes threshold precision, sensor logic, idle restore and WebSocket close handling |
| PostgreSQL | 4/4 passed | Fresh schema, pre-Phase-5 upgrade, minimal v1 upgrade, bounded retention |
| Frontend | Passed | TypeScript, Vite production build, QA type-check |
| Chromium 147 | 32/32 passed in 294.4 s | All eight existing specs and the new release spec |
| Firefox 148 | 14 passed, 1 skipped in 109.1 s | Critical subset |
| WebKit | 14 passed, 1 skipped in 167.7 s | Critical subset |
| axe-core | Zero findings in the configured scans | Six pages in Chromium. This is the intentional skip on each other engine. |
| PowerShell | Syntax and mocked runner checks passed | Cross-browser command routing, teardown selection and existing volume refusal |
| CI | YAML and shell syntax checked | Ubuntu 24.04 remains pinned. Manual dispatch selects the extended suite. |

The 60 browser passes count repeated scenarios across engines. The final runs had zero unexpected results and no retries. The test services used fresh local PostgreSQL 16.2 databases, Mosquitto 2.0.21, Python 3.12, Node 24 and the Vite preview server on Linux. The runner used a temporary adapter for the Compose-only calls to psql, MQTT publish and broker restart. Test assertions were unchanged. Chromium used a separate headless binary because the installed launcher lacked its executable. The release package retains the normal Compose test harness.

### Reproduction and fixes

- **Analytics** previously reused up to 120 readings for a 60-point selection. The test supplies a deterministic full window, checks 60, rejects reversed dates and requests an empty historical range from the real API. Returning to live restores 120.
- **Alerts** now resolves active state before searching and paging. The test seeds 27 motion events and an open/clear pair in the isolated database, checks two pages of 25 and 2, and verifies that a newer clear prevents a stale match.
- **Commands** reject thresholds that collapse after rounding. A first test run caught the old half-point browser input step suppressing precision errors. The final run checks blanks and excess precision, a five-second expiry, duplicate submission and conflicts across actions and zones.
- **Sensor simulation** exercises held motion, heat and high MQ-135 input through the broker and telemetry pipeline. Clearing the overrides restores normal sampling.
- **Reconnect** opens a replacement socket and verifies live frames and one remaining client. Slow-client queues retain their close signal.
- **Guided demo** serializes start and restore requests, rejects idle restores and verifies faults and mode as part of recovery. Both final runs reported a 16 s local shutoff, 10 suppressed ticks and recovery in 21.59 s and 21.73 s. The broker restart test recovered in 1.007 s after restart, with 492 to 496 rows and zero duplicate telemetry keys.

### Remaining verification

Run `.\qa\verify-release.ps1` for Windows Docker Desktop and create a PR to verify hosted CI. No stress benchmark, physical hardware test or public deployment was performed for this update. The original pooled simulation results remain in BENCHMARK.md.
