# Verdant 1.1 · Smart Nursery

This package contains all six implementation phases. The files in `steps/` and `Verdant-QA.md` are the original project brief. There is no need to replay the prompts.

1. Start Docker Desktop with Linux containers. Open PowerShell in the folder containing `compose.yaml`.
2. Keep your existing `.env`. On a new checkout, choose free local ports using [README.md](README.md).
3. Run `docker compose up -d --build --wait`. Use the configured ports for the dashboard and health endpoint. The defaults are 5173 and 8000.
4. Open Simulation Lab, start the guided demo and restore the original settings afterward. [DEMO.md](DEMO.md) explains the timeline.
5. For an automated check using disposable services, install Node 22+ and run `.\qa\verify-release.ps1`. The script installs the project dependencies and browsers.

All devices are simulated. See [STATUS.md](STATUS.md) for verification and [BENCHMARK.md](BENCHMARK.md) for the historical measurements.
