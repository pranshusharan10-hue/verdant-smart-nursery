# Status
Phase: steps/1.md implemented and live-verified via temporary port override (`127.0.0.1:18000`); host `127.0.0.1:8000` blocked.
Services: `broker` (mosquitto:2, internal 1883), `db` (postgres:16-alpine, internal 5432, volume `nursery_data`), `simulator`, `api` (FastAPI, single uvicorn worker, Paho MQTT v2, bounded queue 1024).
MQTT contract: `nursery/v1/{device_id}/telemetry` QoS 1 UTC JSON (`source=simulated`), dedupe `(device_id, boot_id, seq)`, separate `received_at`.
API endpoints (`compose.yaml` binds `127.0.0.1:8000:8000`):
- `GET /health` -> 200 ok / 503 degraded (DB, MQTT, writer, queue, counters, row/device counts)
- `GET /api/zones` -> latest reading per device and `last_seen_at` (UTC)
DB schema: `telemetry` with `UNIQUE (device_id, boot_id, seq)` and UTC indexes on `(device_id, recorded_at DESC, id DESC)`, `(recorded_at DESC)`, `(device_id, received_at DESC, id DESC)`.
Commands:
- `docker compose config --quiet`
- `docker compose run --rm --no-deps simulator python -m unittest -v`
- `docker compose run --rm --no-deps api python -m unittest -v`
- `docker compose up -d --wait`
- `docker compose exec -T broker mosquitto_sub -h 127.0.0.1 -p 1883 -t "nursery/v1/+/telemetry" -q 1 -C 4 -W 15 -v`
- `docker compose exec -T db psql -U nursery -d nursery -c "SELECT device_id, COUNT(*) FROM telemetry GROUP BY device_id ORDER BY device_id;"`
Verified: 7/7 model tests; 10/10 API unit tests; live 4-device ingestion; duplicate inserted once; 6 malformed payloads rejected (0 DB rows); broker restart reconnect/resubscribe; db+api restart kept history (45 -> 53 rows).
Pending blocker: Host `127.0.0.1:8000` is occupied by unrelated PID 30004 (`uvicorn backend.app.main:app --env-file .env --host 127.0.0.1 --port 8000`). Direct `127.0.0.1:8000` binding and HTTP check are unverified.
Temp override `api` container removed; `broker`, `db`, `simulator` and `nursery_data` remain intact. No UI yet.
Next action: Free `127.0.0.1:8000` (or choose another port), run `docker compose up -d --wait api`, verify `http://127.0.0.1:8000/health` and `/api/zones`.
