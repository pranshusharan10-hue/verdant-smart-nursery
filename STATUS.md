# Status
Phase: steps/3.md complete — Verdant dashboard running at `http://127.0.0.1:15173` (API at `http://127.0.0.1:18000`).
Services: `broker` (1883 internal), `db` (5432 internal, `nursery_data`), `simulator`, `api` (`127.0.0.1:${API_PORT:-8000}:8000`), `web` (`127.0.0.1:${WEB_PORT:-5173}:5173`, Vite proxy to `http://api:8000` for `/api`, `/health`, `/ws`).
Local `.env` (gitignored): `API_PORT=18000`, `WEB_PORT=15173` (host ports `8000` and `5173` occupied by unrelated local apps: PIDs `30004` and `11008`/`30084`).
UI (`web/`, React + TypeScript + Vite + Tailwind v4 + Recharts + Lucide):
- Pages: Overview, Zones, Analytics, Automation, Alerts, Simulation Lab (responsive sidebar + mobile drawer, keyboard nav, `SIMULATED` badge, stale >6s + offline/pending/error states).
- Data layer: relative `/api` & `/ws`, reconnect w/ backoff + `since_*` replay & ID deduplication, bounded 120-pt live history, cleanup on unmount.
- Controls: `auto`, `off`, bounded `manual_water` (1–16s), threshold editor (0≤low<high≤100), `reset`, `set_rain`, `set_fault`, timed `blackout` (1–60s).
Commands:
- `docker compose config --quiet`
- `docker compose run --rm --no-deps simulator python -m unittest -v` (11/11 pass)
- `docker compose run --rm --no-deps api python -m unittest -v` (12/12 pass)
- `npm run --prefix web build` / `docker compose build web` (`tsc --noEmit && vite build` pass)
- `docker compose up -d --wait` (all services running; `api`/`db` healthy; `ws_clients: 1` confirmed)
Verified in browser: 0 console errors, 0 failed requests (`14/14` 200), live `SIMULATED` + `Live` updates, 4 zones + switching (`Aloe`), all 6 tabs, threshold invalid/valid/restore, `Mint` rain toggle on/off, desktop `1440×900` & mobile `390×844` clean.
Note: `/health` confirmed Vite `/ws` proxy (`ws_clients: 1`). Backend unchanged in Phase 3.
Next action: Start `steps/4.md` when requested.
