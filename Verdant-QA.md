# Verdant automated test brief

Keep this file beside AGENTS.md. Run only the requested section plus Common. The project owner wants automated interaction, boundary, failure, recovery and performance tests with evidence. Do not delegate checks to the owner.

## Common

- Follow AGENTS.md. Use one agent, local test runners, concise logs and no paid services. Inspect relevant source, API.md and existing tests only. No Git writes, publishing, unrelated changes or secrets in evidence.
- Test a fresh isolated Compose project with unique name, unused loopback ports, private broker/network and separate throwaway DB volume. Check resolved config first for hardcoded names, mounts and collisions. Preserve the user's running stack, data, .env, ports and other processes. If isolation fails, run independent safe checks and mark affected cases BLOCKED. Never run destructive cleanup on the user's stack.
- Reuse tests and fixtures. Use real UI, API, MQTT, simulator and DB on core paths. Verify eventual state using IDs, sequence numbers, timestamps and bounded waits. A click, toast or HTTP 200 alone is insufficient. Mark synthetic response tests separately. Serialize shared-state cases. Restore settings, faults and services in finally blocks, even on failure. Clean up only resources created by this run.
- Write a concise QA-REPORT.md per run, preserving previous findings by ID. Include revision, date, environment, commands, executed counts and a table mapping each control or scenario to its test, expected result, actual result and PASS, FAIL, FLAKY, BLOCKED or NOT RUN. Distinguish unique scenarios from repeated browser runs. Report uncovered controls explicitly. Include severity, reproduction steps, relevant evidence and likely component for failures. Keep raw traces, screenshots, reports and logs in an ignored local directory, capture diagnostics on failures only, redact secrets. Keep test code, dependency locks and concise instructions versionable.
- Do not weaken assertions, silently retry failures away or count unavailable checks as passing. Continue independent tests after failures. Summarize counts, blockers, top findings, report path and rerun command within 80 words.

## A | Now, before merging the dashboard

Create and RUN reusable Playwright tests with TypeScript and a single PowerShell-compatible runner. Reuse existing tooling or add minimal dev dependencies with lockfile. Prefer role/label locators. No application fixes in this baseline. Repair test harness issues only. Run existing unit tests, frontend type-check and build. Use Chromium desktop for all functional checks. Run responsive checks at 390x844, 768x1024 and 1440x900. Save a repeatable quick subset for later phases.

Inventory every interactive control across the six pages using source and rendered UI. Include shared controls on every page where they appear, conditional states, icon buttons, menus, links, input options and disabled states. Map all to tests or explicit coverage gaps. Parameterize cases. Test shared logic deeply once, verify wiring at every location. Use representative pairwise combinations plus all critical sequences.

1. Global and Overview — Navigate all six pages and links, refresh, use keyboard, switch all four zones rapidly and reload. Observe 10 seconds of real updates. Verify selected zone, last seen, badges, pump/light totals and alert counts against matching API/stream snapshots. Check no unintended double subscriptions or cross-zone changes. Test loading, empty, slow and unavailable API states. Check unexpected browser errors, failed requests, focus, wrapping, clipping, overflow and reachable controls.
2. Zones and Analytics — Check latest 15 rows, sequence order, UTC, units, thresholds, pump reasons, missing readings and chart gaps. Try 60/120/240/480 points and Reload. Account for short history. Independently recompute averages and pump duty for matching samples within rounding. Test tooltips, correct zone after delayed responses and bounded chart data.
3. Automation — Exercise Auto, Pump off, Run pump, Save thresholds and reset with/without clearing faults. Verify command acknowledgement AND actual effect, audit entry and persistence after refresh. Test seconds blank, 0, 1, 8, 16, 17, negative and fractional. Test valid, equal, reversed, blank, nonnumeric and out-of-range thresholds plus documented boundaries. Invalid requests must leave prior settings intact. Check double clicks, pending edits during telemetry, two tabs and switching zone while a command is pending.
4. Alerts — Test every zone/type option, active-only, combined filters and empty results. Compare active counts with current backend state. Distinguish still-active warnings from historical openings. Measure repeated opens, clears, duplicate event IDs and short warning cycles by zone/type during normal simulation. Investigate MQ-135 warnings clearing in 2–4 seconds. Separate genuine state changes from replay duplicates. Check whether displayed total means all stored or only loaded events. No blanket suppression of critical alerts.
5. Simulation Lab — Toggle rain and verify its effect on unsaturated soil under controlled conditions. Inject and clear no-flow, invalid and stuck soil individually. Check that invalid soil stops watering. Test blackout duration boundaries 0/1/60/61 and a 20-second outage. Verify staleness after the configured 6 seconds for longer outages, last-known timestamps, independence of three other zones, command outcomes and automatic recovery. Verify reset outcomes. Test browser offline/online, WebSocket reconnect and replay without duplicate chart points or alerts. Record unavailable features as gaps.

## B | Phase 4

Implement steps/4.md in the isolated test setup. Extend A for one-click demo, no-flow plus blackout during active watering, proof of local cutoff from simulator timestamps, rejection while locked, reset and restoration. Verify duplicate and expired commands, restart of the QA broker, API recovery and persisted history. Check dashboard freshness throughout. Reproduce any open issues from A, fix confirmed in-scope defects with targeted regression tests, preserve evidence and rerun affected tests plus quick subset. Do not change alarm sensitivity without evidence and documented criteria.

## C | Phase 5

Implement steps/5.md. Use only local isolated resources. In addition to device tiers, exercise simultaneous read-only dashboards, history queries and reconnects. Measure per-tier p50/p95 latency, errors, throughput, backlog, CPU, memory, dropped data and time to recover. Run a 10-minute steady-load check at a sustainable tier for growth in memory, connections and queue depth. Stop increasing load on persistent errors, sustained saturation, memory pressure or growing backlog. Record the last sustainable tier and first degraded tier. If no limit is observed, say so. Keep benchmark data separate. Produce BENCHMARK.md and rerun quick checks after recovery.

## D | Phase 6

Implement steps/6.md. Run the full suite from a clean isolated setup, including Phase 4 and 5 UI additions. Run Chromium and critical flows in Firefox and WebKit where available. Include mobile navigation and desktop. Confirm repeatability and flag flaky cases. Put the quick subset in CI and document one command for the full local suite. Keep stress tests separate. Report outstanding failures and untested areas before recommending release.

## Repair | Only when needed

Read failing IDs and relevant evidence from QA-REPORT.md. Reproduce, add a regression test if missing, fix the smallest verified cause, rerun affected checks and quick subset. Preserve before/after results and report unresolved failures. Stop after two failed fixes per cause. No redesign or next phase.
