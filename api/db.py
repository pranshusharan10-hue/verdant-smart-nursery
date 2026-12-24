"""PostgreSQL persistence, idempotent migrations, history, alerts, and commands."""
from datetime import datetime, timezone
import psycopg
from psycopg.types.json import Jsonb
from psycopg_pool import ConnectionPool, PoolTimeout

from config import Settings
from validation import AckEvent, TelemetryEvent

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
    persisted_at TIMESTAMPTZ NULL DEFAULT clock_timestamp(),
    temperature_c DOUBLE PRECISION NOT NULL,
    humidity_percent DOUBLE PRECISION NOT NULL CHECK (humidity_percent >= 0 AND humidity_percent <= 100),
    ldr_raw INTEGER NOT NULL CHECK (ldr_raw >= 0 AND ldr_raw <= 4095),
    mq135_raw INTEGER NOT NULL CHECK (mq135_raw >= 0 AND mq135_raw <= 4095),
    pir_state BOOLEAN NOT NULL,
    soil_percent DOUBLE PRECISION NULL CHECK (soil_percent IS NULL OR (soil_percent >= 0 AND soil_percent <= 100)),
    pump_on BOOLEAN NOT NULL,
    reason TEXT NOT NULL,
    meta JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT telemetry_event_unique UNIQUE (device_id, boot_id, seq)
);

ALTER TABLE telemetry
    ADD COLUMN IF NOT EXISTS meta JSONB NOT NULL DEFAULT '{}'::jsonb;

ALTER TABLE telemetry
    ADD COLUMN IF NOT EXISTS persisted_at TIMESTAMPTZ NULL DEFAULT clock_timestamp();

CREATE INDEX IF NOT EXISTS idx_telemetry_device_recorded
    ON telemetry (device_id, recorded_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_telemetry_zone_recorded
    ON telemetry (zone, recorded_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_telemetry_recorded_at
    ON telemetry (recorded_at DESC);

CREATE INDEX IF NOT EXISTS idx_telemetry_device_received
    ON telemetry (device_id, received_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_telemetry_live_device_recorded
    ON telemetry (device_id, recorded_at DESC, id DESC)
    WHERE device_id NOT LIKE 'bench-%%';

CREATE INDEX IF NOT EXISTS idx_telemetry_live_device_received
    ON telemetry (device_id, received_at DESC, id DESC)
    WHERE device_id NOT LIKE 'bench-%%';

CREATE TABLE IF NOT EXISTS alert_events (
    id BIGSERIAL PRIMARY KEY,
    zone TEXT NOT NULL,
    device_id TEXT NOT NULL,
    alert_type TEXT NOT NULL,
    severity TEXT NOT NULL CHECK (severity IN ('info', 'warning', 'critical')),
    state TEXT NOT NULL CHECK (state IN ('active', 'cleared', 'event')),
    message TEXT NOT NULL,
    details JSONB NOT NULL DEFAULT '{}'::jsonb,
    recorded_at TIMESTAMPTZ NOT NULL,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_alert_events_zone_recorded
    ON alert_events (zone, recorded_at DESC, id DESC);

CREATE INDEX IF NOT EXISTS idx_alert_events_recorded
    ON alert_events (recorded_at DESC, id DESC);

CREATE TABLE IF NOT EXISTS commands (
    command_id UUID PRIMARY KEY,
    device_id TEXT NOT NULL,
    zone TEXT NOT NULL,
    action TEXT NOT NULL,
    params JSONB NOT NULL DEFAULT '{}'::jsonb,
    status TEXT NOT NULL CHECK (status IN ('pending', 'applied', 'rejected', 'expired', 'failed')),
    reason TEXT NULL,
    duplicate_count INTEGER NOT NULL DEFAULT 0,
    issued_at TIMESTAMPTZ NOT NULL,
    expires_at TIMESTAMPTZ NOT NULL,
    acked_at TIMESTAMPTZ NULL,
    ack_payload JSONB NULL
);

CREATE INDEX IF NOT EXISTS idx_commands_zone_issued
    ON commands (zone, issued_at DESC);

CREATE TABLE IF NOT EXISTS demo_runs (
    run_id UUID PRIMARY KEY,
    zone TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('running', 'passed', 'failed', 'restoring', 'restored')),
    saved_snapshot JSONB NOT NULL,
    payload JSONB NOT NULL,
    started_at TIMESTAMPTZ NOT NULL,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    finished_at TIMESTAMPTZ NULL
);
"""

INSERT_SQL = """
INSERT INTO telemetry (
    schema_version, device_id, zone, boot_id, seq, source,
    recorded_at, received_at, temperature_c, humidity_percent,
    ldr_raw, mq135_raw, pir_state, soil_percent, pump_on, reason, meta
) VALUES (
    %(schema_version)s, %(device_id)s, %(zone)s, %(boot_id)s, %(seq)s, %(source)s,
    %(recorded_at)s, %(received_at)s, %(temperature_c)s, %(humidity_percent)s,
    %(ldr_raw)s, %(mq135_raw)s, %(pir_state)s, %(soil_percent)s, %(pump_on)s, %(reason)s, %(meta)s
)
ON CONFLICT (device_id, boot_id, seq) DO NOTHING
RETURNING id
"""

STATS_SQL = "SELECT COUNT(*), COUNT(DISTINCT device_id) FROM telemetry"

ZONES_SQL = """
SELECT DISTINCT ON (t.device_id)
    t.id,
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
    t.reason,
    t.meta
FROM telemetry t
JOIN (
    SELECT device_id, MAX(received_at) AS last_seen_at
    FROM telemetry
    WHERE device_id NOT LIKE 'bench-%%'
    GROUP BY device_id
) ls ON ls.device_id = t.device_id
WHERE t.device_id NOT LIKE 'bench-%%'
ORDER BY t.device_id, t.recorded_at DESC, t.id DESC
"""

ACTIVE_ALERTS_SQL = """
SELECT zone, alert_type, severity, message, details, recorded_at, id
FROM (
    SELECT DISTINCT ON (zone, alert_type)
        id, zone, alert_type, severity, state, message, details, recorded_at
    FROM alert_events
    WHERE state IN ('active', 'cleared')
    ORDER BY zone, alert_type, id DESC
) latest
WHERE state = 'active'
ORDER BY zone, alert_type
"""

INSERT_ALERT_SQL = """
INSERT INTO alert_events (
    zone, device_id, alert_type, severity, state, message, details, recorded_at
) VALUES (
    %(zone)s, %(device_id)s, %(alert_type)s, %(severity)s, %(state)s, %(message)s, %(details)s, %(recorded_at)s
)
RETURNING id, zone, device_id, alert_type, severity, state, message, details, recorded_at, created_at
"""

LAST_PIR_SQL = """
SELECT DISTINCT ON (zone) zone, pir_state
FROM telemetry
ORDER BY zone, recorded_at DESC, id DESC
"""

INSERT_COMMAND_SQL = """
INSERT INTO commands (
    command_id, device_id, zone, action, params, status, issued_at, expires_at
) VALUES (
    %(command_id)s, %(device_id)s, %(zone)s, %(action)s, %(params)s, 'pending', %(issued_at)s, %(expires_at)s
)
ON CONFLICT (command_id) DO NOTHING
RETURNING command_id::text, device_id, zone, action, params, status, reason,
          duplicate_count, issued_at, expires_at, acked_at, ack_payload
"""

GET_COMMAND_SQL = """
SELECT command_id::text, device_id, zone, action, params, status, reason,
       duplicate_count, issued_at, expires_at, acked_at, ack_payload
FROM commands
WHERE command_id = %s
"""

EXPIRE_COMMANDS_SQL = """
UPDATE commands
SET status = 'expired', reason = 'ack_timeout'
WHERE status = 'pending' AND expires_at <= NOW()
RETURNING command_id::text, device_id, zone, action, params, status, reason,
          duplicate_count, issued_at, expires_at, acked_at, ack_payload
"""


def _utc_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(timezone.utc).isoformat()


def _format_telemetry_dict(
    row_id: int,
    schema_version: int,
    device_id: str,
    zone: str,
    boot_id: str,
    seq: int,
    source: str,
    recorded_at: datetime,
    received_at: datetime,
    temperature_c: float,
    humidity_percent: float,
    ldr_raw: int,
    mq135_raw: int,
    pir_state: bool,
    soil_percent: float | None,
    pump_on: bool,
    reason: str,
    meta: dict[str, object] | None,
) -> dict[str, object]:
    payload: dict[str, object] = {
        "id": int(row_id),
        "schema_version": int(schema_version),
        "device_id": device_id,
        "zone": zone,
        "boot_id": boot_id,
        "seq": int(seq),
        "source": source,
        "timestamp": _utc_iso(recorded_at),
        "received_at": _utc_iso(received_at),
        "temperature_c": float(temperature_c),
        "humidity_percent": float(humidity_percent),
        "ldr_raw": int(ldr_raw),
        "mq135_raw": int(mq135_raw),
        "pir_state": bool(pir_state),
        "soil_percent": None if soil_percent is None else float(soil_percent),
        "pump_on": bool(pump_on),
        "reason": reason,
    }
    if meta:
        for key, value in meta.items():
            if key not in payload:
                payload[key] = value
    return payload


def _format_alert_row(row) -> dict[str, object]:
    return {
        "id": int(row[0]),
        "zone": row[1],
        "device_id": row[2],
        "alert_type": row[3],
        "severity": row[4],
        "state": row[5],
        "message": row[6],
        "details": dict(row[7] or {}),
        "recorded_at": _utc_iso(row[8]),
        "created_at": _utc_iso(row[9]),
    }


def _format_command_row(row) -> dict[str, object]:
    return {
        "command_id": row[0],
        "device_id": row[1],
        "zone": row[2],
        "action": row[3],
        "params": dict(row[4] or {}),
        "status": row[5],
        "reason": row[6],
        "duplicate_count": int(row[7]),
        "issued_at": _utc_iso(row[8]),
        "expires_at": _utc_iso(row[9]),
        "acked_at": _utc_iso(row[10]),
        "ack_payload": dict(row[11]) if row[11] is not None else None,
    }


def init_schema_on_conn(conn: psycopg.Connection) -> None:
    with conn.cursor() as cur:
        cur.execute(SCHEMA_SQL)
    conn.commit()


def load_alert_seed_on_conn(
    conn: psycopg.Connection,
) -> tuple[dict[tuple[str, str], bool], dict[str, bool]]:
    active: dict[tuple[str, str], bool] = {}
    last_pir: dict[str, bool] = {}
    with conn.cursor() as cur:
        cur.execute(ACTIVE_ALERTS_SQL)
        for row in cur.fetchall():
            active[(row[0], row[1])] = True
        cur.execute(LAST_PIR_SQL)
        for row in cur.fetchall():
            last_pir[row[0]] = bool(row[1])
    return active, last_pir


def insert_event_on_conn(
    conn: psycopg.Connection,
    event: TelemetryEvent,
    received_at: datetime,
    *,
    commit: bool = True,
) -> int | None:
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
        "meta": Jsonb(event.meta),
    }
    with conn.cursor() as cur:
        cur.execute(INSERT_SQL, params)
        row = cur.fetchone()
    if commit:
        conn.commit()
    return int(row[0]) if row is not None else None


def insert_events_batch_on_conn(
    conn: psycopg.Connection,
    items: list[tuple[TelemetryEvent, datetime]],
    *,
    commit: bool = False,
) -> dict[tuple[str, str, int], int]:
    """Multi-row insert returning (device_id, boot_id, seq) -> id for newly inserted rows.

    Expects caller to have deduplicated intra-batch keys in FIFO order.
    """
    if not items:
        return {}
    row_placeholders = "(%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)"
    sql = (
        "INSERT INTO telemetry ("
        "schema_version, device_id, zone, boot_id, seq, source, "
        "recorded_at, received_at, temperature_c, humidity_percent, "
        "ldr_raw, mq135_raw, pir_state, soil_percent, pump_on, reason, meta"
        ") VALUES "
        + ", ".join([row_placeholders] * len(items))
        + " ON CONFLICT (device_id, boot_id, seq) DO NOTHING "
        "RETURNING id, device_id, boot_id::text, seq"
    )
    params: list[object] = []
    for event, received_at in items:
        params.extend([
            event.schema_version,
            event.device_id,
            event.zone,
            event.boot_id,
            event.seq,
            event.source,
            event.recorded_at.astimezone(timezone.utc),
            received_at.astimezone(timezone.utc),
            event.temperature_c,
            event.humidity_percent,
            event.ldr_raw,
            event.mq135_raw,
            event.pir_state,
            event.soil_percent,
            event.pump_on,
            event.reason,
            Jsonb(event.meta),
        ])
    inserted_ids: dict[tuple[str, str, int], int] = {}
    with conn.cursor() as cur:
        cur.execute(sql, params)
        for row in cur.fetchall():
            inserted_ids[(str(row[1]), str(row[2]), int(row[3]))] = int(row[0])
    if commit:
        conn.commit()
    return inserted_ids


def insert_alert_on_conn(
    conn: psycopg.Connection,
    zone: str,
    device_id: str,
    alert_type: str,
    severity: str,
    state: str,
    message: str,
    details: dict[str, object],
    recorded_at: datetime,
    *,
    commit: bool = True,
) -> dict[str, object]:
    params = {
        "zone": zone,
        "device_id": device_id,
        "alert_type": alert_type,
        "severity": severity,
        "state": state,
        "message": message,
        "details": Jsonb(details),
        "recorded_at": recorded_at.astimezone(timezone.utc),
    }
    with conn.cursor() as cur:
        cur.execute(INSERT_ALERT_SQL, params)
        row = cur.fetchone()
    if commit:
        conn.commit()
    return _format_alert_row(row)


def apply_ack_on_conn(
    conn: psycopg.Connection,
    ack: AckEvent,
    received_at: datetime,
    *,
    commit: bool = True,
) -> dict[str, object] | None:
    ack_doc = {
        "schema_version": ack.schema_version,
        "command_id": ack.command_id,
        "device_id": ack.device_id,
        "zone": ack.zone,
        "status": ack.status,
        "duplicate": ack.duplicate,
        "reason": ack.reason,
        "acked_at": _utc_iso(ack.acked_at),
        "received_at": _utc_iso(received_at),
        "state": ack.state,
    }
    with conn.cursor() as cur:
        if ack.duplicate:
            cur.execute(
                """
                UPDATE commands
                SET duplicate_count = duplicate_count + 1
                WHERE command_id = %s AND device_id = %s
                RETURNING command_id::text, device_id, zone, action, params, status, reason,
                          duplicate_count, issued_at, expires_at, acked_at, ack_payload
                """,
                (ack.command_id, ack.device_id),
            )
            row = cur.fetchone()
        else:
            cur.execute(
                """
                UPDATE commands
                SET status = %s, reason = %s, acked_at = %s, ack_payload = %s
                WHERE command_id = %s AND device_id = %s AND status = 'pending'
                RETURNING command_id::text, device_id, zone, action, params, status, reason,
                          duplicate_count, issued_at, expires_at, acked_at, ack_payload
                """,
                (
                    ack.status,
                    ack.reason,
                    ack.acked_at.astimezone(timezone.utc),
                    Jsonb(ack_doc),
                    ack.command_id,
                    ack.device_id,
                ),
            )
            row = cur.fetchone()
            if row is None:
                cur.execute(
                    """
                    UPDATE commands
                    SET duplicate_count = duplicate_count + 1
                    WHERE command_id = %s AND device_id = %s
                    RETURNING command_id::text, device_id, zone, action, params, status, reason,
                              duplicate_count, issued_at, expires_at, acked_at, ack_payload
                    """,
                    (ack.command_id, ack.device_id),
                )
                row = cur.fetchone()
    if commit:
        conn.commit()
    return _format_command_row(row) if row is not None else None


def expire_pending_commands_on_conn(conn: psycopg.Connection) -> list[dict[str, object]]:
    with conn.cursor() as cur:
        cur.execute(EXPIRE_COMMANDS_SQL)
        rows = cur.fetchall()
    conn.commit()
    return [_format_command_row(row) for row in rows]


class Database:
    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._pool = ConnectionPool(
            kwargs=settings.db_kwargs(),
            min_size=1,
            max_size=settings.db_pool_max_size,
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

    def fetch_zones(self, stale_after_seconds: float | None = None) -> list[dict[str, object]]:
        stale_limit = self._settings.stale_after_seconds if stale_after_seconds is None else stale_after_seconds
        now = datetime.now(timezone.utc)
        with self._pool.connection(timeout=3.0) as conn:
            with conn.cursor() as cur:
                cur.execute(ZONES_SQL)
                rows = cur.fetchall()
                cur.execute(ACTIVE_ALERTS_SQL)
                active_by_zone: dict[str, list[dict[str, object]]] = {}
                for arow in cur.fetchall():
                    active_by_zone.setdefault(arow[0], []).append({
                        "id": int(arow[6]),
                        "alert_type": arow[1],
                        "severity": arow[2],
                        "message": arow[3],
                        "details": dict(arow[4] or {}),
                        "recorded_at": _utc_iso(arow[5]),
                    })
        zones: list[dict[str, object]] = []
        for row in rows:
            last_seen = row[9].astimezone(timezone.utc)
            age_seconds = max(0.0, (now - last_seen).total_seconds())
            stale = age_seconds > stale_limit
            latest = _format_telemetry_dict(
                row[0], row[3], row[1], row[2], row[4], row[5], row[6],
                row[7], row[8], row[10], row[11], row[12], row[13], row[14],
                row[15], row[16], row[17], row[18],
            )
            zones.append({
                "device_id": row[1],
                "zone": row[2],
                "last_seen_at": _utc_iso(last_seen),
                "age_seconds": round(age_seconds, 2),
                "stale": stale,
                "active_alerts": active_by_zone.get(row[2], []),
                "latest": latest,
            })
        return zones

    def fetch_zone_history(
        self,
        zone: str,
        limit: int = 100,
        since: datetime | None = None,
        until: datetime | None = None,
    ) -> tuple[list[dict[str, object]], bool]:
        clauses = ["zone = %s"]
        params: list[object] = [zone]
        if since is not None:
            clauses.append("recorded_at >= %s")
            params.append(since.astimezone(timezone.utc))
        if until is not None:
            clauses.append("recorded_at <= %s")
            params.append(until.astimezone(timezone.utc))
        params.append(limit + 1)
        sql = f"""
            SELECT id, schema_version, device_id, zone, boot_id::text, seq, source,
                   recorded_at, received_at, temperature_c, humidity_percent,
                   ldr_raw, mq135_raw, pir_state, soil_percent, pump_on, reason, meta
            FROM telemetry
            WHERE {' AND '.join(clauses)}
            ORDER BY recorded_at DESC, id DESC
            LIMIT %s
        """
        with self._pool.connection(timeout=3.0) as conn:
            with conn.cursor() as cur:
                cur.execute(sql, params)
                rows = cur.fetchall()
        has_more = len(rows) > limit
        items = [_format_telemetry_dict(*row) for row in rows[:limit]]
        return items, has_more

    def fetch_alerts(
        self,
        zone: str | None = None,
        active_only: bool = False,
        limit: int = 100,
    ) -> list[dict[str, object]]:
        with self._pool.connection(timeout=3.0) as conn:
            with conn.cursor() as cur:
                if active_only:
                    if zone is not None:
                        cur.execute(
                            """
                            SELECT id, zone, device_id, alert_type, severity, state, message, details, recorded_at, created_at
                            FROM (
                                SELECT DISTINCT ON (zone, alert_type)
                                    id, zone, device_id, alert_type, severity, state, message, details, recorded_at, created_at
                                FROM alert_events
                                WHERE state IN ('active', 'cleared') AND zone = %s
                                ORDER BY zone, alert_type, id DESC
                            ) latest
                            WHERE state = 'active'
                            ORDER BY recorded_at DESC, id DESC
                            LIMIT %s
                            """,
                            (zone, limit),
                        )
                    else:
                        cur.execute(
                            """
                            SELECT id, zone, device_id, alert_type, severity, state, message, details, recorded_at, created_at
                            FROM (
                                SELECT DISTINCT ON (zone, alert_type)
                                    id, zone, device_id, alert_type, severity, state, message, details, recorded_at, created_at
                                FROM alert_events
                                WHERE state IN ('active', 'cleared')
                                ORDER BY zone, alert_type, id DESC
                            ) latest
                            WHERE state = 'active'
                            ORDER BY recorded_at DESC, id DESC
                            LIMIT %s
                            """,
                            (limit,),
                        )
                elif zone is not None:
                    cur.execute(
                        """
                        SELECT id, zone, device_id, alert_type, severity, state, message, details, recorded_at, created_at
                        FROM alert_events
                        WHERE zone = %s
                        ORDER BY recorded_at DESC, id DESC
                        LIMIT %s
                        """,
                        (zone, limit),
                    )
                else:
                    cur.execute(
                        """
                        SELECT id, zone, device_id, alert_type, severity, state, message, details, recorded_at, created_at
                        FROM alert_events
                        ORDER BY recorded_at DESC, id DESC
                        LIMIT %s
                        """,
                        (limit,),
                    )
                rows = cur.fetchall()
        return [_format_alert_row(row) for row in rows]

    def fetch_telemetry_since(
        self,
        since_id: int,
        zone: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, object]]:
        with self._pool.connection(timeout=3.0) as conn:
            with conn.cursor() as cur:
                if zone is not None:
                    cur.execute(
                        """
                        SELECT id, schema_version, device_id, zone, boot_id::text, seq, source,
                               recorded_at, received_at, temperature_c, humidity_percent,
                               ldr_raw, mq135_raw, pir_state, soil_percent, pump_on, reason, meta
                        FROM telemetry
                        WHERE id > %s AND zone = %s
                        ORDER BY id ASC
                        LIMIT %s
                        """,
                        (since_id, zone, limit),
                    )
                else:
                    cur.execute(
                        """
                        SELECT id, schema_version, device_id, zone, boot_id::text, seq, source,
                               recorded_at, received_at, temperature_c, humidity_percent,
                               ldr_raw, mq135_raw, pir_state, soil_percent, pump_on, reason, meta
                        FROM telemetry
                        WHERE id > %s
                        ORDER BY id ASC
                        LIMIT %s
                        """,
                        (since_id, limit),
                    )
                rows = cur.fetchall()
        return [_format_telemetry_dict(*row) for row in rows]

    def fetch_alerts_since(
        self,
        since_id: int,
        zone: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, object]]:
        with self._pool.connection(timeout=3.0) as conn:
            with conn.cursor() as cur:
                if zone is not None:
                    cur.execute(
                        """
                        SELECT id, zone, device_id, alert_type, severity, state, message, details, recorded_at, created_at
                        FROM alert_events
                        WHERE id > %s AND zone = %s
                        ORDER BY id ASC
                        LIMIT %s
                        """,
                        (since_id, zone, limit),
                    )
                else:
                    cur.execute(
                        """
                        SELECT id, zone, device_id, alert_type, severity, state, message, details, recorded_at, created_at
                        FROM alert_events
                        WHERE id > %s
                        ORDER BY id ASC
                        LIMIT %s
                        """,
                        (since_id, limit),
                    )
                rows = cur.fetchall()
        return [_format_alert_row(row) for row in rows]

    def fetch_latest_ids(self) -> tuple[int, int]:
        with self._pool.connection(timeout=2.0) as conn:
            with conn.cursor() as cur:
                cur.execute("SELECT COALESCE(MAX(id), 0) FROM telemetry")
                t_id = int(cur.fetchone()[0])
                cur.execute("SELECT COALESCE(MAX(id), 0) FROM alert_events")
                a_id = int(cur.fetchone()[0])
        return t_id, a_id

    def resolve_device_id(self, zone: str) -> str | None:
        with self._pool.connection(timeout=2.0) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    "SELECT device_id FROM telemetry WHERE zone = %s ORDER BY recorded_at DESC, id DESC LIMIT 1",
                    (zone,),
                )
                row = cur.fetchone()
        if row is not None:
            return str(row[0])
        if zone in self._settings.known_zones:
            return f"sim-{zone}"
        return None

    def create_command(
        self,
        command_id: str,
        device_id: str,
        zone: str,
        action: str,
        params: dict[str, object],
        issued_at: datetime,
        expires_at: datetime,
    ) -> tuple[dict[str, object], bool]:
        payload = {
            "command_id": command_id,
            "device_id": device_id,
            "zone": zone,
            "action": action,
            "params": Jsonb(params),
            "issued_at": issued_at.astimezone(timezone.utc),
            "expires_at": expires_at.astimezone(timezone.utc),
        }
        with self._pool.connection(timeout=3.0) as conn:
            with conn.cursor() as cur:
                cur.execute(INSERT_COMMAND_SQL, payload)
                row = cur.fetchone()
                if row is not None:
                    conn.commit()
                    return _format_command_row(row), True
                cur.execute(GET_COMMAND_SQL, (command_id,))
                existing = cur.fetchone()
                conn.commit()
        if existing is None:
            raise RuntimeError("command insert conflict returned no existing row")
        return _format_command_row(existing), False

    def mark_command_failed(self, command_id: str, reason: str) -> dict[str, object] | None:
        with self._pool.connection(timeout=3.0) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE commands
                    SET status = 'failed', reason = %s
                    WHERE command_id = %s AND status = 'pending'
                    RETURNING command_id::text, device_id, zone, action, params, status, reason,
                              duplicate_count, issued_at, expires_at, acked_at, ack_payload
                    """,
                    (reason, command_id),
                )
                row = cur.fetchone()
            conn.commit()
        return _format_command_row(row) if row is not None else None

    def fetch_commands(self, zone: str | None = None, limit: int = 50) -> list[dict[str, object]]:
        with self._pool.connection(timeout=3.0) as conn:
            with conn.cursor() as cur:
                if zone is not None:
                    cur.execute(
                        """
                        SELECT command_id::text, device_id, zone, action, params, status, reason,
                               duplicate_count, issued_at, expires_at, acked_at, ack_payload
                        FROM commands
                        WHERE zone = %s
                        ORDER BY issued_at DESC
                        LIMIT %s
                        """,
                        (zone, limit),
                    )
                else:
                    cur.execute(
                        """
                        SELECT command_id::text, device_id, zone, action, params, status, reason,
                               duplicate_count, issued_at, expires_at, acked_at, ack_payload
                        FROM commands
                        ORDER BY issued_at DESC
                        LIMIT %s
                        """,
                        (limit,),
                    )
                rows = cur.fetchall()
        return [_format_command_row(row) for row in rows]

    def fetch_command(self, zone: str, command_id: str) -> dict[str, object] | None:
        with self._pool.connection(timeout=3.0) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    SELECT command_id::text, device_id, zone, action, params, status, reason,
                           duplicate_count, issued_at, expires_at, acked_at, ack_payload
                    FROM commands
                    WHERE zone = %s AND command_id = %s
                    """,
                    (zone, command_id),
                )
                row = cur.fetchone()
        return _format_command_row(row) if row is not None else None
