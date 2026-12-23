# Status
Phase: steps/5.md (Phase 5 benchmarks + irrigation analytics + Section C QA) complete; Phase 6 not started.
Live stack (untouched): `smart-nursery` (`web` `:15173`, `api` `:18000`, internal `broker`/`db`, volume `smart-nursery_nursery_data`).
Local `.env` (gitignored): `API_PORT=18000`, `WEB_PORT=15173`.
Additions:
- `api/analytics.py` + `GET /api/analytics/irrigation` + `persisted_at` column on `telemetry` (additive, `clock_timestamp()`).
- `web/src/components/IrrigationComparison.tsx` on Analytics page (controls, bar chart, 4-zone table, simulated disclaimer).
- `bench/` (`run-bench.ps1`, `load_gen.py`, `orchestrate.py`, `bench.env`, `README.md`) + `BENCHMARK.md`.
Commands:
- `.\bench\run-bench.ps1` (isolated `verdant-bench` `:38000`/`:35173`; `-Mode tiers|dashboard|irrigation|soak`)
- `.\qa\run-qa.ps1` (`14/14` sim, `14/14` API, web build, QA tsc, `25/25` Playwright PASS, `46/46` controls)
Key results (`BENCHMARK.md`):
- Tiers (`10` MQTT conns): last sustainable `500` dev (`250 msg/s`, `0` loss, `e2e p95=98.1ms`); first degraded `1,000` (`500 msg/s`, `44.6%` loss, `13,471` queue drops).
- 10m soak (`100` dev): `30,000/30,000` committed, `0` drops, `e2e p95=3.04ms`, DB conns `7.12 -> 7.00`, RAM `+17.2 MiB`.
- `QA-A-005`: 50 rapid WS reconnects cleared `+1s: 0` (no persistent leak; transient close-read delay).
Pending: Live `smart-nursery` rebuild when owner chooses; optional batch DB commit optimization documented in `BENCHMARK.md`.
Next action: Start `steps/6.md` when requested.
