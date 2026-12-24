# Verdant 1.1.0 · local release candidate

Based on PR #7 at `d14b614`. Original phases 1–6 are included. All devices and actuators remain simulated.
API and dashboard use loopback ports, by default 8000 and 5173. Keep existing .env overrides.
MQTT v1, four nursery zones, bounded ingestion and optional telemetry retention remain in place.
Analytics supports local time ranges and bounded live windows. Alerts supports message search and cursor paging.
Simulation Lab adds sensor overrides and duplicate-command testing. See API.md for expiry and conflict rules.

## Verification on 24 December 2026

- 15 simulator tests and 25 API tests passed. All four PostgreSQL migration and retention checks passed.
- Frontend production build and QA type-check passed. Chromium passed 32/32, including accessibility on six pages.
- Firefox and WebKit each passed 14 critical checks. Each skipped the Chromium-only accessibility scan.
- Two guided runs recorded a 16-second local cutoff and ten suppressed ticks each. See QA-REPORT.md.
- Test services ran as separate processes on Linux. Docker Compose on Windows and hosted CI still need verification.
- Run `.\qa\verify-release.ps1` on Windows with Docker Desktop and Node 22+. Existing installations can use `.\qa\run-qa.ps1 -Suite quick`.
- Phase 5B performance numbers are historical. Reproduce separately using `.\bench\run-bench.ps1 -Prefix opt-`.
- Local demo scope excludes public deployment, real hardware validation, broker TLS/ACLs and distributed workers.
