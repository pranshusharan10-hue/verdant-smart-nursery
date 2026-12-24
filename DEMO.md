# Verdant — 90-Second Guided Interview Demo (`DEMO.md`)

A crisp walkthrough using real local MQTT, PostgreSQL, WebSocket, and simulated plant-zone physics. Keep all claims explicitly scoped as **software-simulated** (no physical validation claims).

## Before You Start (30 seconds before call)
```powershell
docker compose up -d --wait
# Open http://127.0.0.1:5173 (or your .env WEB_PORT, e.g. 15173)
```
Verify the top bar shows `SIMULATED` and `Live`, and all four zone cards (`Tomato`, `Aloe`, `Mint`, `Orchid`) read `Fresh`.

## 90-Second Script

| Time | Page | Action | What to Say |
| --- | --- | --- | --- |
| `0:00–0:15` | **Overview** | Show 4 zone cards + `SIMULATED` + `Live` badge. | "Verdant extends our ESP32-C6 smart nursery academic project into a full-stack IoT platform with four simulated plant zones streaming over MQTT v1 into FastAPI, PostgreSQL, and live WebSockets." |
| `0:15–0:30` | **Simulation Lab** | Click **`Start Demo`** (dry Tomato, `no_flow` fault, pump ON, 20s blackout). | "Here is the core reliability story: Tomato starts dry with a no-flow fault and the pump running, then loses connectivity for 20 seconds — longer than its 16-second local watering safety limit." |
| `0:30–0:50` | **Simulation Lab** | Point at Tomato turning **`Stale`** (>6s) while `Aloe`, `Mint`, `Orchid` stay **`Fresh`**. | "Notice the dashboard marks Tomato stale honestly with zero fabricated readings, while the other three zones keep streaming normally over the shared broker." |
| `0:50–1:10` | **Simulation Lab** | Watch Tomato return automatically (`Result: PASS`), point at **`Local pump cutoff` (`16s`)**, **`Suppressed ticks` (`10`)**, and **`Locked cmd result` (`rejected / timeout_lock`)**. | "When Tomato reconnects, its `recovery_summary` proves the simulated local controller cut the pump off at 16 seconds using its monotonic deadline and latched a lockout — even rejecting remote `manual_water` commands until an explicit reset. Click **`Restore`** to return Tomato to its exact prior state." |
| `1:10–1:22` | **Analytics** | Scroll to **Simulated Irrigation Usage & Baseline Comparison**. | "In Analytics we run a deterministic same-weather model comparing threshold hysteresis against fixed schedules — clearly labeled simulated model only, not real-world water savings." |
| `1:22–1:30` | **Closing** | Summarize verified Phase 5B metrics & QA. | "Switching PostgreSQL ingestion from 1-row commits to bounded micro-batching lifted capacity from ~253 to ~473 msg/s achieved on 1,000 simulated devices (`300,000/300,000` committed in a 10-minute soak, zero loss, `39.4 ms` e2e p95), backed by isolated Playwright end-to-end and CI checks." |

## Quick Recovery Evidence Numbers (from Verified Runs)
- **Local cutoff elapsed**: `16 s` (simulator `local_cutoff_at` UTC timestamp recorded during blackout)
- **Recovery duration**: `21.68 s` / `21.69 s` across repeated runs; `10` suppressed ticks; `1.3 s` restore
- **Broker outage drill (isolated QA)**: API detected disconnect, resubscribed after restart in `8,428 ms`, `0` duplicate `(device_id, boot_id, seq)` keys

## Five Common Quick Questions
1. **Why not control the pump from the backend?** If MQTT or the API drops while a pump is running, a backend timer fails open and floods the plant. Safety cutoffs (`8` ticks / `16 s` monotonic deadline + `timeout_lock`) must live locally on the device.
2. **How do you prevent duplicate writes during MQTT QoS 1 retries?** A unique constraint on `(device_id, boot_id, seq)`, FIFO intra-batch deduplication, and `INSERT ... ON CONFLICT DO NOTHING RETURNING id`.
3. **Why show WebSocket updates only after `conn.commit()`?** So the UI never displays phantom telemetry or alert transitions that later roll back on a DB error.
4. **Did you test 1,000 physical ESP32s?** No — benchmarks simulated `1,000` logical devices multiplexed across `10` pooled MQTT connections on a single WSL2 host.
5. **What broke during optimization?** Baseline single-row commits saturated around `~250 msg/s` (`44.62%` loss at `1,000` devices). Bounded micro-batching (`50` items / `20 ms`) resolved it in one iteration (`0%` loss, `112.4 ms` e2e p95 at 60s; `39.4 ms` during 10-min soak).
