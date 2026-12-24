"""Single-worker FastAPI service: ingestion, history, alerts, commands, and WS stream."""
import asyncio
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
import logging
import time
from uuid import uuid4

from fastapi import FastAPI, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import JSONResponse
import psycopg
from psycopg_pool import PoolTimeout

from analytics import build_irrigation_analytics
from config import Settings
from db import Database
from demo import DemoRunner
from ingest import TelemetryIngestor
from validation import (
    ValidationError,
    parse_utc_timestamp,
    parse_uuid,
    validate_command_request,
    validate_zone_id,
)
from ws import WsHub

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("nursery.api")


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings.from_env()
    db = Database(cfg)
    ws_hub = WsHub()
    ingestor = TelemetryIngestor(cfg, db, ws_hub=ws_hub)
    demo_runner = DemoRunner(db, ingestor, ws_hub=ws_hub)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
        ws_hub.bind_loop(asyncio.get_running_loop())
        for attempt in range(1, 11):
            try:
                db.init_schema()
                break
            except psycopg.Error as exc:
                if attempt == 10:
                    logger.warning("schema init deferred to writer after %d attempts: %s",
                                   attempt, exc.__class__.__name__)
                    break
                time.sleep(1.0)
        db.open()
        demo_runner.load_latest()
        ingestor.start()
        try:
            yield
        finally:
            ingestor.stop()
            db.close()

    app = FastAPI(title="Smart Nursery API", version="2.0.0", lifespan=lifespan)
    app.state.db = db
    app.state.ingestor = ingestor
    app.state.ws_hub = ws_hub
    app.state.demo_runner = demo_runner

    @app.get("/health")
    def health() -> JSONResponse:
        db_ok, total_rows, device_count = db.check_health()
        snap = ingestor.health_snapshot()
        healthy = bool(db_ok and snap["mqtt_connected"] and snap["writer_alive"])
        body = {
            "status": "ok" if healthy else "degraded",
            "source": "simulated",
            "db_connected": db_ok,
            **snap,
            "total_rows": total_rows,
            "device_count": device_count,
        }
        return JSONResponse(status_code=200 if healthy else 503, content=body)

    @app.get("/api/zones")
    def zones() -> JSONResponse:
        try:
            rows = db.fetch_zones()
        except (psycopg.Error, PoolTimeout):
            return JSONResponse(status_code=503, content={"detail": "database unavailable"})
        return JSONResponse(
            status_code=200,
            content={
                "source": "simulated",
                "stale_after_seconds": cfg.stale_after_seconds,
                "count": len(rows),
                "zones": rows,
            },
        )

    @app.get("/api/zones/{zone}/history")
    def zone_history(
        zone: str,
        limit: int = Query(default=100, ge=1, le=500),
        since: str | None = Query(default=None),
        until: str | None = Query(default=None),
    ) -> JSONResponse:
        try:
            zone_id = validate_zone_id(zone)
            since_dt = parse_utc_timestamp(since, "since") if since is not None else None
            until_dt = parse_utc_timestamp(until, "until") if until is not None else None
        except ValidationError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        if since_dt is not None and until_dt is not None and since_dt > until_dt:
            return JSONResponse(status_code=422, content={"detail": "since must be <= until"})
        try:
            items, has_more = db.fetch_zone_history(zone_id, limit=limit, since=since_dt, until=until_dt)
        except (psycopg.Error, PoolTimeout):
            return JSONResponse(status_code=503, content={"detail": "database unavailable"})
        return JSONResponse(
            status_code=200,
            content={
                "source": "simulated",
                "zone": zone_id,
                "count": len(items),
                "limit": limit,
                "has_more": has_more,
                "items": items,
            },
        )

    @app.get("/api/alerts")
    def alerts(
        zone: str | None = Query(default=None),
        active_only: bool = Query(default=False),
        before_id: int | None = Query(default=None, ge=1, le=9223372036854775807),
        alert_type: str | None = Query(default=None, min_length=1, max_length=64),
        q: str | None = Query(default=None, max_length=100),
        limit: int = Query(default=100, ge=1, le=500),
    ) -> JSONResponse:
        zone_id: str | None = None
        if zone is not None:
            try:
                zone_id = validate_zone_id(zone)
            except ValidationError as exc:
                return JSONResponse(status_code=422, content={"detail": str(exc)})
        try:
            items = db.fetch_alerts(zone=zone_id, active_only=active_only, limit=limit + 1,
                                    before_id=before_id, alert_type=alert_type, search=q)
            has_more = len(items) > limit
            items = items[:limit]
        except (psycopg.Error, PoolTimeout):
            return JSONResponse(status_code=503, content={"detail": "database unavailable"})
        return JSONResponse(
            status_code=200,
            content={
                "source": "simulated",
                "zone": zone_id,
                "active_only": active_only,
                "has_more": has_more,
                "next_before_id": items[-1]["id"] if has_more else None,
                "count": len(items),
                "items": items,
            },
        )

    @app.post("/api/zones/{zone}/commands")
    async def send_command(zone: str, request: Request) -> JSONResponse:
        try:
            zone_id = validate_zone_id(zone)
            raw_body = await request.body()
            action, client_cmd_id, params, ttl_seconds = validate_command_request(
                raw_body,
                default_ttl_seconds=cfg.cmd_default_ttl_seconds,
            )
        except ValidationError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})

        try:
            device_id = await asyncio.to_thread(db.resolve_device_id, zone_id)
        except (psycopg.Error, PoolTimeout):
            return JSONResponse(status_code=503, content={"detail": "database unavailable"})
        if device_id is None:
            return JSONResponse(status_code=404, content={"detail": f"unknown zone: {zone_id}"})

        if client_cmd_id is None and not ingestor.health_snapshot()["mqtt_connected"]:
            return JSONResponse(status_code=503, content={"detail": "mqtt broker unavailable"})

        command_id = client_cmd_id or str(uuid4())
        issued_at = datetime.now(timezone.utc)
        expires_at = issued_at + timedelta(seconds=ttl_seconds)

        try:
            record, created = await asyncio.to_thread(
                db.create_command,
                command_id,
                device_id,
                zone_id,
                action,
                params,
                issued_at,
                expires_at,
            )
        except (psycopg.Error, PoolTimeout):
            return JSONResponse(status_code=503, content={"detail": "database unavailable"})

        if not created:
            if (record["zone"] != zone_id or record["device_id"] != device_id
                    or record["action"] != action or record["params"] != params):
                return JSONResponse(status_code=409, content={
                    "detail": "Command ID already used for a different target or action. Choose a new ID."
                })
            return JSONResponse(status_code=200, content={**record, "duplicate": True})

        mqtt_payload = {
            "schema_version": 1,
            "command_id": command_id,
            "device_id": device_id,
            "zone": zone_id,
            "action": action,
            "params": params,
            "issued_at": issued_at.isoformat(),
            "expires_at": expires_at.isoformat(),
            "source": "api",
        }
        published = ingestor.publish_command(device_id, mqtt_payload)
        if not published:
            failed = await asyncio.to_thread(db.mark_command_failed, command_id, "mqtt_unavailable")
            body = failed or {**record, "status": "failed", "reason": "mqtt_unavailable"}
            ws_hub.publish({"type": "command", "data": body}, zone=zone_id)
            return JSONResponse(status_code=503, content=body)

        ws_hub.publish({"type": "command", "data": record}, zone=zone_id)
        return JSONResponse(status_code=202, content={**record, "duplicate": False})

    @app.get("/api/zones/{zone}/commands")
    def list_commands(
        zone: str,
        limit: int = Query(default=50, ge=1, le=200),
    ) -> JSONResponse:
        try:
            zone_id = validate_zone_id(zone)
        except ValidationError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        try:
            items = db.fetch_commands(zone=zone_id, limit=limit)
        except (psycopg.Error, PoolTimeout):
            return JSONResponse(status_code=503, content={"detail": "database unavailable"})
        return JSONResponse(
            status_code=200,
            content={"source": "simulated", "zone": zone_id, "count": len(items), "items": items},
        )

    @app.get("/api/zones/{zone}/commands/{command_id}")
    def get_command(zone: str, command_id: str) -> JSONResponse:
        try:
            zone_id = validate_zone_id(zone)
            cmd_uuid = parse_uuid(command_id, "command_id")
        except ValidationError as exc:
            return JSONResponse(status_code=422, content={"detail": str(exc)})
        try:
            record = db.fetch_command(zone_id, cmd_uuid)
        except (psycopg.Error, PoolTimeout):
            return JSONResponse(status_code=503, content={"detail": "database unavailable"})
        if record is None:
            return JSONResponse(status_code=404, content={"detail": "command not found"})
        return JSONResponse(status_code=200, content=record)

    @app.get("/api/analytics/irrigation")
    def irrigation_analytics(
        ticks: int = Query(default=288, ge=24, le=2880),
        flow_l_per_tick: float = Query(default=0.25, gt=0.0, le=10.0),
        rain_probability: float = Query(default=0.0, ge=0.0, le=0.5),
        schedule_period_ticks: int = Query(default=12, ge=2, le=144),
        schedule_run_ticks: int = Query(default=2, ge=1, le=24),
    ) -> JSONResponse:
        if schedule_run_ticks >= schedule_period_ticks:
            return JSONResponse(status_code=422, content={"detail": "schedule_run_ticks must be < schedule_period_ticks"})
        try:
            payload = build_irrigation_analytics(
                db,
                ticks=ticks,
                flow_l_per_tick=flow_l_per_tick,
                rain_probability=rain_probability,
                schedule_period_ticks=schedule_period_ticks,
                schedule_run_ticks=schedule_run_ticks,
            )
        except (psycopg.Error, PoolTimeout):
            return JSONResponse(status_code=503, content={"detail": "database unavailable"})
        return JSONResponse(status_code=200, content=payload)

    @app.get("/api/demo/status")
    def demo_status() -> JSONResponse:
        return JSONResponse(status_code=200, content=demo_runner.get_status())

    @app.post("/api/demo/start")
    def demo_start() -> JSONResponse:
        try:
            status, started = demo_runner.start()
        except ConnectionError as exc:
            return JSONResponse(status_code=503, content={"detail": str(exc)})
        except LookupError as exc:
            return JSONResponse(status_code=404, content={"detail": str(exc)})
        return JSONResponse(status_code=202 if started else 409, content=status)

    @app.post("/api/demo/restore")
    def demo_restore() -> JSONResponse:
        try:
            status, started = demo_runner.restore()
        except ConnectionError as exc:
            return JSONResponse(status_code=503, content={"detail": str(exc)})
        return JSONResponse(status_code=202 if started else 409, content=status)

    @app.websocket("/ws")
    async def ws_stream(
        websocket: WebSocket,
        zone: str | None = Query(default=None),
        since_telemetry_id: int | None = Query(default=None, ge=0),
        since_alert_id: int | None = Query(default=None, ge=0),
    ) -> None:
        zone_filter: str | None = None
        if zone is not None:
            try:
                zone_filter = validate_zone_id(zone)
            except ValidationError:
                await websocket.close(code=1008, reason="invalid zone")
                return

        await websocket.accept()
        client = ws_hub.register(websocket, zone=zone_filter)
        try:
            try:
                # Capture the replay boundary first so a concurrent alert cannot be
                # newer than the state snapshot yet excluded from live processing.
                latest_t_id, latest_a_id = await asyncio.to_thread(db.fetch_latest_ids)
                zones_data = await asyncio.to_thread(db.fetch_zones)
                if zone_filter is not None:
                    zones_data = [z for z in zones_data if z["zone"] == zone_filter]
                db_ok = True
            except (psycopg.Error, PoolTimeout):
                zones_data = []
                latest_t_id, latest_a_id = 0, 0
                db_ok = False

            snap = ingestor.health_snapshot()
            await websocket.send_json({
                "type": "snapshot",
                "data": {
                    "source": "simulated",
                    "server_time": datetime.now(timezone.utc).isoformat(),
                    "db_connected": db_ok,
                    "mqtt_connected": snap["mqtt_connected"],
                    "stale_after_seconds": cfg.stale_after_seconds,
                    "latest_telemetry_id": latest_t_id,
                    "latest_alert_id": latest_a_id,
                    "zones": zones_data,
                },
            })

            if db_ok and since_telemetry_id is not None:
                replay_t = await asyncio.to_thread(db.fetch_telemetry_since, since_telemetry_id, zone_filter, 200)
                for row in replay_t:
                    await websocket.send_json({"type": "telemetry", "id": row["id"], "replayed": True, "data": row})
            if db_ok and since_alert_id is not None:
                replay_a = await asyncio.to_thread(db.fetch_alerts_since, since_alert_id, zone_filter, 200)
                for row in replay_a:
                    await websocket.send_json({"type": "alert", "id": row["id"], "replayed": True, "data": row})

            queue_task = asyncio.create_task(client.queue.get())
            recv_task = asyncio.create_task(websocket.receive())
            try:
                while True:
                    done, _pending = await asyncio.wait(
                        (queue_task, recv_task),
                        timeout=10.0,
                        return_when=asyncio.FIRST_COMPLETED,
                    )
                    if not done:
                        await websocket.send_json({
                            "type": "heartbeat",
                            "data": {
                                "source": "simulated",
                                "mqtt_connected": ingestor.health_snapshot()["mqtt_connected"],
                                "server_time": datetime.now(timezone.utc).isoformat(),
                            },
                        })
                        continue
                    if recv_task in done:
                        frame = recv_task.result()
                        if frame.get("type") == "websocket.disconnect":
                            break
                        recv_task = asyncio.create_task(websocket.receive())
                    if queue_task in done:
                        msg = queue_task.result()
                        if msg is None:
                            await websocket.close(code=1013, reason="slow consumer")
                            break
                        await websocket.send_json(msg)
                        queue_task = asyncio.create_task(client.queue.get())
            finally:
                for task in (queue_task, recv_task):
                    if not task.done():
                        task.cancel()
                await asyncio.gather(queue_task, recv_task, return_exceptions=True)
        except WebSocketDisconnect:
            pass
        finally:
            ws_hub.unregister(client)

    return app


app = create_app()
