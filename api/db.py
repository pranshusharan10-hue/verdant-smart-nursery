"""PostgreSQL persistence, idempotent schema init, and UTC queries."""
from datetime import datetime, timezone
import psycopg
from psycopg_pool import ConnectionPool, PoolTimeout

from config import Settings
from validation import TelemetryEvent

SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS telemetry (
    id BIGSERIAL PRIMARY KEY,
    schema_version SMALLINT NOT NULL CHECK (schema_version = 1),
    device_id TEXT NOT NULL,
    zone TEXT NOT NULL,
    boot_id UUID NOT NULL,
    seq BIGINT NOT NULL CHECK (seq >= 1),
    source TEXT NOT NULL CHECK (source = 'simulated'),
    recorded_at TIMESTAMPTZ NOT NULL,
    received_at TIMESTAMPTZ NOT NULL,
    temperature_c DOUBLE PRECISION NOT NULL,
    humidity_percent DOUBLE PRECISION NOT NULL CHECK (humidity_percent >= 0 AND humidity_percent <= 100),
    ldr_raw INTEGER NOT NULL CHECK (ldr_raw >= 0 AND ldr_raw <= 4095),
    mq135_raw INTEGER NOT NULL CHECK (mq135_raw >= 0 AND mq135_raw <= 4095),
    pir_state BOOLEAN NOT NULL,
    soil_percent DOUBLE PRECISION NULL CHECK (soil_percent IS NULL OR (soil_percent >= 0 AND soil_percent <= 100)),
    pump_on BOOLEAN NOT NULL,
    reason TEXT NOT NULL,
    CONSTRAINT telemetry_event_unique UNIQUE (device_id, boot_id, seq)
);

CREATE INDEX IF NOT EXISTS idx_telemetry_device_recorded
    ON telemetry (device_id, recorded_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_telemetry_recorded_at
    ON telemetry (recorded_at DESC);

CREATE INDEX IF NOT EXISTS idx_telemetry_device_received
    ON telemetry (device_id, received_at DESC, id DESC);
"""

INSERT_SQL = """
INSERT INTO telemetry (
    schema_version, device_id, zone, boot_id, seq, source,
    recorded_at, received_at, temperature_c, humidity_percent,
    ldr_raw, mq135_raw, pir_state, soil_percent, pump_on, reason
) VALUES (
    %(schema_version)s, %(device_id)s, %(zone)s, %(boot_id)s, %(seq)s, %(source)s,
    %(recorded_at)s, %(received_at)s, %(temperature_c)s, %(humidity_percent)s,
    %(ldr_raw)s, %(mq135_raw)s, %(pir_state)s, %(soil_percent)s, %(pump_on)s, %(reason)s
)
ON CONFLICT (device_id, boot_id, seq) DO NOTHING
"""

STATS_SQL = "SELECT COUNT(*), COUNT(DISTINCT device_id) FROM telemetry"

ZONES_SQL = """
SELECT DISTINCT ON (t.device_id)
    t.device_id,
    t.zone,
    t.schema_version,
    t.boot_id::text,
    t.seq,
    t.source,
    t.recorded_at,
    t.received_at,
    ls.last_seen_at,
    t.temperature_c,
    t.humidity_percent,
    t.ldr_raw,
    t.mq135_raw,
    t.pir_state,
    t.soil_percent,
    t.pump_on,
    t.reason
FROM telemetry t
JOIN (
    SELECT device_id, MAX(received_at) AS last_seen_at
    FROM telemetry
    GROUP BY device_id
) ls ON ls.device_id = t.device_id
ORDER BY t.device_id, t.recorded_at DESC, t.id DESC
"""


def _utc_iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).isoformat()


def init_schema_on_conn(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(SCHEMA_SQL)
    conn.commit()


def insert_event_on_conn(
    conn: psycopg.Connection,
    event: TelemetryEvent,
    received_at: datetime,
) -> bool:
    params = {
        "schema_version": event.schema_version,
        "device_id": event.device_id,
        "zone": event.zone,
        "boot_id": event.boot_id,
        "seq": event.seq,
        "source": event.source,
        "recorded_at": event.recorded_at.astimezone(timezone.utc),
        "received_at": received_at.astimezone(timezone.utc),
        "temperature_c": event.temperature_c,
        "humidity_percent": event.humidity_percent,
        "ldr_raw": event.ldr_raw,
        "mq135_raw": event.mq135_raw,
        "pir_state": event.pir_state,
        "soil_percent": event.soil_percent,
        "pump_on": event.pump_on,
        "reason": event.reason,
    }
    with conn.cursor() as cur:
        cur.execute(INSERT_SQL, params)
        inserted = cur.rowcount == 1
    conn.commit()
    return inserted


class Database:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._pool = ConnectionPool(
            kwargs=settings.db_kwargs(),
            min_size=1,
            max_size=4,
            timeout=3.0,
            open=False,
        )

    def open(self) -> None:
        self._pool.open(wait=False)

    def close(self) -> None:
        self._pool.close(timeout=3.0)

    def connect_writer(self) -> psycopg.Connection:
        conn = psycopg.connect(**self._settings.db_kwargs())
        init_schema_on_conn(conn)
        return conn

    def init_schema(self) -> None:
        with psycopg.connect(**self._settings.db_kwargs()) as conn:
            init_schema_on_conn(conn)

    def check_health(self) -> tuple[bool, int | None, int | None]:
        try:
            with self._pool.connection(timeout=2.0) as conn:
                with conn.cursor() as cur:
                    cur.execute(STATS_SQL)
                    row = cur.fetchone()
            if row is None:
                return False, None, None
            return True, int(row[0]), int(row[1])
        except (psycopg.Error, PoolTimeout):
            return False, None, None

    def fetch_zones(self) -> list[dict[str, object]]:
        with self._pool.connection(timeout=3.0) as conn:
            with conn.cursor() as cur:
                cur.execute(ZONES_SQL)
                rows = cur.fetchall()
        zones: list[dict[str, object]] = []
        for row in rows:
            zones.append({
                "device_id": row[0],
                "zone": row[1],
                "last_seen_at": _utc_iso(row[8]),
                "latest": {
                    "schema_version": int(row[2]),
                    "device_id": row[0],
                    "zone": row[1],
                    "boot_id": row[3],
                    "seq": int(row[4]),
                    "source": row[5],
                    "timestamp": _utc_iso(row[6]),
                    "received_at": _utc_iso(row[7]),
                    "temperature_c": float(row[9]),
                    "humidity_percent": float(row[10]),
                    "ldr_raw": int(row[11]),
                    "mq135_raw": int(row[12]),
                    "pir_state": bool(row[13]),
                    "soil_percent": None if row[14] is None else float(row[14]),
                    "pump_on": bool(row[15]),
                    "reason": row[16],
                },
            })
        return zones
