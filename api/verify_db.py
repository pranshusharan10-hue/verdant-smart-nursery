"""Verify schema migrations and bounded retention against disposable databases only.

Creates uniquely named temporary databases on the configured (isolated) PostgreSQL
server, exercises fresh, pre-Phase-5, and minimal v1 schemas plus idempotent re-run
and retention dry-run/bounded-delete behavior, then drops every disposable DB.
Never touches the configured primary DB data.
"""
from datetime import datetime, timedelta, timezone
import json
import sys
from uuid import uuid4

import psycopg
from psycopg import sql

from config import Settings
from db import init_schema_on_conn
from retention import RetentionPolicy, run_telemetry_retention

PRE_PHASE_5_SCHEMA = """
CREATE TABLE telemetry (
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
    meta JSONB NOT NULL DEFAULT '{}'::jsonb,
    CONSTRAINT telemetry_event_unique UNIQUE (device_id, boot_id, seq)
);
CREATE INDEX idx_telemetry_device_recorded ON telemetry (device_id, recorded_at DESC, id DESC);
CREATE INDEX idx_telemetry_zone_recorded ON telemetry (zone, recorded_at DESC, id DESC);
CREATE INDEX idx_telemetry_recorded_at ON telemetry (recorded_at DESC);
CREATE INDEX idx_telemetry_device_received ON telemetry (device_id, received_at DESC, id DESC);
CREATE TABLE alert_events (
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
CREATE TABLE commands (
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
CREATE TABLE demo_runs (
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

MINIMAL_V1_SCHEMA = """
CREATE TABLE telemetry (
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
"""

EXPECTED_TABLES = {"telemetry", "alert_events", "commands", "demo_runs"}
EXPECTED_INDEXES = {
    "idx_telemetry_device_recorded",
    "idx_telemetry_zone_recorded",
    "idx_telemetry_recorded_at",
    "idx_telemetry_device_received",
    "idx_telemetry_live_device_recorded",
    "idx_telemetry_live_device_received",
    "idx_alert_events_zone_recorded",
    "idx_alert_events_recorded",
    "idx_commands_zone_issued",
}


def inspect_schema(conn: psycopg.Connection) -> tuple[set[str], set[str], set[str]]:
    with conn.cursor() as cur:
        cur.execute("SELECT table_name FROM information_schema.tables WHERE table_schema = 'public'")
        tables = {r[0] for r in cur.fetchall()}
        cur.execute("SELECT indexname FROM pg_indexes WHERE schemaname = 'public'")
        indexes = {r[0] for r in cur.fetchall()}
        cur.execute("SELECT column_name FROM information_schema.columns WHERE table_schema = 'public' AND table_name = 'telemetry'")
        cols = {r[0] for r in cur.fetchall()}
    return tables, indexes, cols


def with_temp_db(base_kwargs: dict[str, object], label: str, fn) -> dict[str, object]:
    db_name = f"verdant_verify_{label}_{uuid4().hex[:8]}"
    admin_kwargs = {**base_kwargs, "dbname": "postgres"}
    with psycopg.connect(**admin_kwargs, autocommit=True) as admin_conn:
        with admin_conn.cursor() as cur:
            cur.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(db_name)))
        try:
            temp_kwargs = {**base_kwargs, "dbname": db_name}
            with psycopg.connect(**temp_kwargs) as temp_conn:
                return fn(temp_conn)
        finally:
            with admin_conn.cursor() as cur:
                cur.execute(
                    "SELECT pg_terminate_backend(pid) FROM pg_stat_activity WHERE datname = %s AND pid <> pg_backend_pid()",
                    (db_name,),
                )
                cur.execute(sql.SQL("DROP DATABASE IF EXISTS {}").format(sql.Identifier(db_name)))


def check_fresh(conn: psycopg.Connection) -> dict[str, object]:
    init_schema_on_conn(conn)
    init_schema_on_conn(conn)  # idempotency
    tables, indexes, cols = inspect_schema(conn)
    assert EXPECTED_TABLES.issubset(tables), f"Missing tables: {EXPECTED_TABLES - tables}"
    assert EXPECTED_INDEXES.issubset(indexes), f"Missing indexes: {EXPECTED_INDEXES - indexes}"
    assert {"meta", "persisted_at"}.issubset(cols), f"Missing telemetry cols: {cols}"
    return {"case": "fresh_idempotent", "status": "PASS", "tables": sorted(EXPECTED_TABLES), "indexes_count": len(EXPECTED_INDEXES)}


def check_pre_phase5(conn: psycopg.Connection) -> dict[str, object]:
    boot_id = str(uuid4())
    old_ts = datetime(2026, 12, 1, 10, 0, tzinfo=timezone.utc)
    with conn.cursor() as cur:
        cur.execute(PRE_PHASE_5_SCHEMA)
        cur.execute(
            """
            INSERT INTO telemetry (
                schema_version, device_id, zone, boot_id, seq, source,
                recorded_at, received_at, temperature_c, humidity_percent,
                ldr_raw, mq135_raw, pir_state, soil_percent, pump_on, reason, meta
            ) VALUES (
                1, 'sim-tomato', 'tomato', %s, 1, 'simulated',
                %s, %s, 24.5, 65.0, 1200, 500, false, 40.0, false, 'idle', '{"mode":"auto"}'::jsonb
            )
            """,
            (boot_id, old_ts, old_ts),
        )
    conn.commit()
    init_schema_on_conn(conn)
    init_schema_on_conn(conn)
    tables, indexes, cols = inspect_schema(conn)
    assert EXPECTED_TABLES.issubset(tables)
    assert EXPECTED_INDEXES.issubset(indexes)
    assert {"meta", "persisted_at"}.issubset(cols)
    with conn.cursor() as cur:
        cur.execute("SELECT seq, meta, persisted_at FROM telemetry WHERE boot_id = %s", (boot_id,))
        row = cur.fetchone()
    assert row is not None and row[0] == 1 and row[1] == {"mode": "auto"} and row[2] is not None
    return {"case": "pre_phase5_upgrade", "status": "PASS", "preserved_rows": 1, "persisted_at_backfilled": True}


def check_minimal_v1(conn: psycopg.Connection) -> dict[str, object]:
    boot_id = str(uuid4())
    old_ts = datetime(2026, 11, 20, 8, 0, tzinfo=timezone.utc)
    with conn.cursor() as cur:
        cur.execute(MINIMAL_V1_SCHEMA)
        cur.execute(
            """
            INSERT INTO telemetry (
                schema_version, device_id, zone, boot_id, seq, source,
                recorded_at, received_at, temperature_c, humidity_percent,
                ldr_raw, mq135_raw, pir_state, soil_percent, pump_on, reason
            ) VALUES (
                1, 'sim-aloe', 'aloe', %s, 7, 'simulated',
                %s, %s, 26.0, 48.0, 1400, 490, false, 28.0, false, 'idle'
            )
            """,
            (boot_id, old_ts, old_ts),
        )
    conn.commit()
    init_schema_on_conn(conn)
    tables, indexes, cols = inspect_schema(conn)
    assert EXPECTED_TABLES.issubset(tables)
    assert EXPECTED_INDEXES.issubset(indexes)
    assert {"meta", "persisted_at"}.issubset(cols)
    with conn.cursor() as cur:
        cur.execute("SELECT seq, meta, persisted_at FROM telemetry WHERE boot_id = %s", (boot_id,))
        row = cur.fetchone()
    assert row is not None and row[0] == 7 and row[1] == {} and row[2] is not None
    return {"case": "minimal_v1_upgrade", "status": "PASS", "preserved_rows": 1, "meta_defaulted": True}


def check_retention(conn: psycopg.Connection) -> dict[str, object]:
    init_schema_on_conn(conn)
    now = datetime(2026, 12, 24, 12, 0, tzinfo=timezone.utc)
    boot_id = str(uuid4())
    rows = []
    # 5 expired rows (40..36 days old) + 3 fresh rows (10..0 days old)
    for idx, age_days in enumerate((40, 39, 38, 37, 36, 10, 5, 0), start=1):
        ts = now - timedelta(days=age_days)
        rows.append((boot_id, idx, ts, ts))
    with conn.cursor() as cur:
        cur.executemany(
            """
            INSERT INTO telemetry (
                schema_version, device_id, zone, boot_id, seq, source,
                recorded_at, received_at, temperature_c, humidity_percent,
                ldr_raw, mq135_raw, pir_state, soil_percent, pump_on, reason
            ) VALUES (
                1, 'sim-mint', 'mint', %s, %s, 'simulated',
                %s, %s, 23.0, 62.0, 1000, 495, false, 52.0, false, 'idle'
            )
            """,
            rows,
        )
    conn.commit()

    dry = run_telemetry_retention(
        conn,
        RetentionPolicy(max_age_days=30, batch_size=2, max_batches_per_run=2, dry_run=True),
        now=now,
    )
    assert dry.dry_run and dry.eligible_before == 5 and dry.deleted_rows == 0 and dry.remaining_eligible == 5

    run1 = run_telemetry_retention(
        conn,
        RetentionPolicy(max_age_days=30, batch_size=2, max_batches_per_run=2, dry_run=False),
        now=now,
    )
    assert run1.deleted_rows == 4 and run1.batches_executed == 2 and run1.remaining_eligible == 1 and run1.capped_by_max_batches

    with conn.cursor() as cur:
        cur.execute("SELECT seq FROM telemetry WHERE boot_id = %s ORDER BY seq ASC", (boot_id,))
        remaining_seqs = [int(r[0]) for r in cur.fetchall()]
    assert remaining_seqs == [5, 6, 7, 8], f"Unexpected surviving seqs: {remaining_seqs}"

    run2 = run_telemetry_retention(
        conn,
        RetentionPolicy(max_age_days=30, batch_size=2, max_batches_per_run=2, dry_run=False),
        now=now,
    )
    assert run2.deleted_rows == 1 and run2.batches_executed == 1 and run2.remaining_eligible == 0 and not run2.capped_by_max_batches

    with conn.cursor() as cur:
        cur.execute("SELECT seq FROM telemetry WHERE boot_id = %s ORDER BY seq ASC", (boot_id,))
        final_seqs = [int(r[0]) for r in cur.fetchall()]
    assert final_seqs == [6, 7, 8], f"Fresh rows altered: {final_seqs}"

    return {
        "case": "retention_bounded_batches",
        "status": "PASS",
        "dry_run_eligible": dry.eligible_before,
        "run1_deleted": run1.deleted_rows,
        "run1_capped": run1.capped_by_max_batches,
        "run2_deleted": run2.deleted_rows,
        "surviving_fresh_seqs": final_seqs,
    }


def main() -> int:
    base_kwargs = Settings.from_env().db_kwargs()
    results = [
        with_temp_db(base_kwargs, "fresh", check_fresh),
        with_temp_db(base_kwargs, "pre5", check_pre_phase5),
        with_temp_db(base_kwargs, "v1", check_minimal_v1),
        with_temp_db(base_kwargs, "ret", check_retention),
    ]
    print(json.dumps({"status": "PASS", "checks": results}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
