"""Single-worker FastAPI service exposing ingestion health and latest zone state."""
from contextlib import asynccontextmanager
import logging
import time

from fastapi import FastAPI
from fastapi.responses import JSONResponse
import psycopg
from psycopg_pool import PoolTimeout

from config import Settings
from db import Database
from ingest import TelemetryIngestor

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)
logger = logging.getLogger("nursery.api")


def create_app(settings: Settings | None = None) -> FastAPI:
    cfg = settings or Settings.from_env()
    db = Database(cfg)
    ingestor = TelemetryIngestor(cfg, db)

    @asynccontextmanager
    async def lifespan(_app: FastAPI):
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
        ingestor.start()
        try:
            yield
        finally:
            ingestor.stop()
            db.close()

    app = FastAPI(title="Smart Nursery Ingestion API", version="1.0.0", lifespan=lifespan)
    app.state.db = db
    app.state.ingestor = ingestor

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
            content={"source": "simulated", "count": len(rows), "zones": rows},
        )

    return app


app = create_app()
