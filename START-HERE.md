# Smart Nursery | Antigravity starter
**Goal** — Demonstrate four simulated nursery zones and show why local pump control matters when connectivity drops. All physical components are optional. No circuit editor, cloud account for the application or paid API key is needed.

## Before spending a prompt
1. Extract the ZIP into a new folder. Open the folder containing AGENTS.md and compose.yaml in Google Antigravity on your computer. Use a local workspace. Sign in and choose an included model with remaining quota. For strict cost control disable AI credit overages if offered and avoid API-key billing.
2. Install and start Docker Desktop with Linux containers. Wait for the engine to be ready. Docker Desktop includes Compose. The first build needs internet for images and packages. No global Python or Node install is needed for the Compose workflow.
3. In PowerShell in this folder run the checks below. If docker info fails, start Docker Desktop and check its WSL 2 prerequisites before using an agent. If you already have Python 3.10+ you can run the offline preview with "py simulator/model.py".

```powershell
docker info
docker compose version
docker compose config --quiet
docker compose build simulator
docker compose run --rm --no-deps simulator python -m unittest -v
docker compose run --rm --no-deps simulator python model.py
```

Expect seven passing model tests. The preview prints a scripted outage label and shows the local pump switching off on tick 9. This preview does not interrupt real network traffic. The real broker test comes later. The starter has no dashboard yet.

## Six prompts
Use one line per conversation in the same project folder. Wait for each check to pass before moving on. Open the numbered file to see exactly what it requests. No need to attach the course PDF, source code or logs again. If workspace rules are unavailable, explicitly mention AGENTS.md in the prompt.

1. Follow AGENTS.md and implement steps/1.md only. Verify ingestion.
2. Follow AGENTS.md and implement steps/2.md only. Verify controls.
3. Follow AGENTS.md and implement steps/3.md only. Verify the live UI.
4. Follow AGENTS.md and implement steps/4.md only. Prove recovery.
5. Follow AGENTS.md and implement steps/5.md only. Measure and report.
6. Follow AGENTS.md and implement steps/6.md only. Verify the release.

For a failed check, stay in that conversation and use this once, replacing N with the phase number.

> Fix only the failed check in steps/N.md using the latest error. Run that check again, update STATUS.md and stop. Include one precise blocker if unresolved.

For an interrupted session use "Resume steps/N.md from STATUS.md. Skip passing checks unless affected by your changes." If a prerequisite is missing, resolve it before retrying. Use Git locally to checkpoint successful phases if desired.

## Run the finished version
```powershell
docker compose up --build -d
docker compose ps
```
After phase 1 visit http://127.0.0.1:8000/health and http://127.0.0.1:8000/api/zones. After phase 3 visit http://127.0.0.1:5173. After phase 4 run the failure demo. For shutdown use `docker compose down` to retain database volumes.

## Scope and costs
The starter contains a Python model, tests, MQTT publisher and local Compose configuration. The remaining tasks include ingestion, UI, failure handling, benchmarks and documentation. The starter broker accepts anonymous clients only inside the Compose network. Keep it and the database off public networks. The sample DB password is for this isolated demo only. Do not expose or deploy the local stack publicly. Public hosting and physical validation are separate work.

Six tasks are planned. Budget 2–6 extra prompts for corrections. Usage depends on model, context, generated code, checks and retries. A short prompt can still start substantial work. Check quota between phases.

## Useful links
- [Google Antigravity](https://antigravity.google/download)
- [Antigravity usage and credits](https://antigravity.google/docs/plans/)
- [Antigravity workspace rules](https://antigravity.google/docs/rules/)
- [Docker Desktop on Windows](https://docs.docker.com/desktop/setup/install/windows-install/)
