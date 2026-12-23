# Verdant Phase 5 Benchmarks (`verdant-bench`)

Isolated local Compose benchmark runner (`127.0.0.1:38000` API, `127.0.0.1:35173` Web, separate `verdant-bench_nursery_data` volume). Never modifies `smart-nursery`, `.env`, or `nursery_data`.

## Commands
- Full suite (device tiers `10..1000`, dashboard concurrency + WS storm, irrigation comparisons, 10-minute soak):
  ```powershell
  .\bench\run-bench.ps1
  ```
- Individual modes:
  ```powershell
  .\bench\run-bench.ps1 -Mode tiers
  .\bench\run-bench.ps1 -Mode dashboard
  .\bench\run-bench.ps1 -Mode irrigation
  .\bench\run-bench.ps1 -Mode soak -SoakSeconds 600 -SoakDevices 100
  ```

Machine-readable JSON outputs are saved under `bench/artifacts/` (ignored via `bench/.gitignore`).
