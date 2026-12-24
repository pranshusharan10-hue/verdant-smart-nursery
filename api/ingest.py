"""Paho MQTT v2 subscriber/publisher with bounded micro-batch DB writer, alerts, and WS push."""
from collections import deque
from datetime import datetime, timezone
import json
import logging
import queue
import threading
import time
from uuid import uuid4

import paho.mqtt.client as mqtt
import psycopg

from config import Settings
from db import (
    Database,
    apply_ack_on_conn,
    expire_pending_commands_on_conn,
    insert_alert_on_conn,
    insert_event_on_conn,
    insert_events_batch_on_conn,
    load_alert_seed_on_conn,
)
from retention import RetentionPolicy, run_telemetry_retention
from validation import (
    AckEvent,
    TelemetryEvent,
    ValidationError,
    validate_ack,
    validate_telemetry,
)
from ws import WsHub

logger = logging.getLogger("nursery.ingest")


class IngestStats:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._counts = {
            "received": 0,
            "inserted": 0,
            "duplicates": 0,
            "rejected": 0,
            "dropped_full": 0,
            "dropped_full_bench": 0,
            "dropped_full_normal": 0,
            "db_errors": 0,
            "batches_committed": 0,
            "acks_received": 0,
            "alerts_recorded": 0,
            "commands_published": 0,
            "commands_expired": 0,
        }
        self._commit_latencies_ms: deque[float] = deque(maxlen=2000)

    def inc(self, key: str, amount: int = 1) -> None:
        with self._lock:
            self._counts[key] += amount

    def record_commit_latencies(self, values: list[float]) -> None:
        if not values:
            return
        with self._lock:
            self._commit_latencies_ms.extend(values)

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self._counts)

    def latency_snapshot(self) -> dict[str, float | int | None]:
        with self._lock:
            vals = list(self._commit_latencies_ms)
        if not vals:
            return {"samples": 0, "p50": None, "p95": None, "p99": None, "max": None}
        vals.sort()
        n = len(vals)
        def pct(p: float) -> float:
            idx = min(n - 1, max(0, int(round((p / 100.0) * (n - 1)))))
            return round(vals[idx], 2)
        return {
            "samples": n,
            "p50": pct(50),
            "p95": pct(95),
            "p99": pct(99),
            "max": round(vals[-1], 2),
        }


def _telemetry_out(row_id: int, event: TelemetryEvent, received_at: datetime) -> dict[str, object]:
    return {
        "id": row_id,
        "schema_version": event.schema_version,
        "device_id": event.device_id,
        "zone": event.zone,
        "boot_id": event.boot_id,
        "seq": event.seq,
        "source": event.source,
        "timestamp": event.recorded_at.astimezone(timezone.utc).isoformat(),
        "received_at": received_at.astimezone(timezone.utc).isoformat(),
        "temperature_c": event.temperature_c,
        "humidity_percent": event.humidity_percent,
        "ldr_raw": event.ldr_raw,
        "mq135_raw": event.mq135_raw,
        "pir_state": event.pir_state,
        "soil_percent": event.soil_percent,
        "pump_on": event.pump_on,
        "reason": event.reason,
        **event.meta,
    }


class TelemetryIngestor:
    def __init__(self, settings: Settings, db: Database, ws_hub: WsHub | None = None) -> None:
        self._settings = settings
        self._db = db
        self._ws_hub = ws_hub
        self._stats = IngestStats()
        self._queue: queue.Queue[tuple[str, object, datetime]] = queue.Queue(
            maxsize=settings.queue_maxsize
        )
        self._stop_event = threading.Event()
        self._mqtt_connected = threading.Event()
        self._state_lock = threading.Lock()
        self._active_alerts: dict[tuple[str, str], bool] = {}
        self._last_pir: dict[str, bool] = {}
        self._last_seen: dict[str, tuple[str, datetime]] = {}
        self._last_retention_result: dict[str, object] | None = None
        self._next_retention_at: float = time.monotonic() + settings.retention_interval_seconds
        self._writer_thread: threading.Thread | None = None
        self._monitor_thread: threading.Thread | None = None
        self._client = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"nursery-api-{uuid4().hex[:8]}",
            clean_session=True,
        )
        self._client.reconnect_delay_set(1, 15)
        self._client.on_connect = self._on_connect
        self._client.on_disconnect = self._on_disconnect
        self._client.on_message = self._on_message

    def start(self) -> None:
        self._stop_event.clear()
        self._seed_state()
        self._writer_thread = threading.Thread(
            target=self._writer_loop,
            name="telemetry-db-writer",
            daemon=True,
        )
        self._monitor_thread = threading.Thread(
            target=self._monitor_loop,
            name="telemetry-monitor",
            daemon=True,
        )
        self._writer_thread.start()
        self._monitor_thread.start()
        self._client.connect_async(
            self._settings.mqtt_host,
            self._settings.mqtt_port,
            self._settings.mqtt_keepalive,
        )
        self._client.loop_start()

    def stop(self) -> None:
        self._client.disconnect()
        self._client.loop_stop()
        self._mqtt_connected.clear()
        self._stop_event.set()
        if self._writer_thread is not None:
            self._writer_thread.join(timeout=5.0)
        if self._monitor_thread is not None:
            self._monitor_thread.join(timeout=3.0)

    def _seed_state(self) -> None:
        try:
            with self._db.connect_writer() as conn:
                active, last_pir = load_alert_seed_on_conn(conn)
            zones = self._db.fetch_zones()
        except psycopg.Error:
            return
        with self._state_lock:
            self._active_alerts = active
            self._last_pir = last_pir
            for z in zones:
                last_seen_str = z["last_seen_at"]
                if isinstance(last_seen_str, str):
                    self._last_seen[str(z["zone"])] = (
                        str(z["device_id"]),
                        datetime.fromisoformat(last_seen_str).astimezone(timezone.utc),
                    )

    def publish_command(self, device_id: str, command_payload: dict[str, object]) -> bool:
        if not self._mqtt_connected.is_set():
            return False
        topic = f"nursery/v1/{device_id}/command"
        encoded = json.dumps(command_payload, allow_nan=False)
        result = self._client.publish(topic, encoded, qos=1, retain=False)
        ok = result.rc == mqtt.MQTT_ERR_SUCCESS
        if ok:
            self._stats.inc("commands_published")
        return ok

    def handle_raw_message(
        self,
        topic: str,
        payload: bytes,
        received_at: datetime | None = None,
    ) -> str:
        stamp = received_at or datetime.now(timezone.utc)
        if isinstance(topic, str) and topic.endswith("/ack"):
            return self._handle_raw_ack(topic, payload, stamp)
        self._stats.inc("received")
        try:
            event = validate_telemetry(topic, payload, self._settings.max_payload_bytes)
        except ValidationError as exc:
            self._stats.inc("rejected")
            safe_topic = topic[:128] if isinstance(topic, str) else "<invalid>"
            logger.warning("rejected topic=%s reason=%s", safe_topic, exc)
            return "rejected"
        try:
            self._queue.put_nowait(("telemetry", event, stamp))
        except queue.Full:
            self._stats.inc("dropped_full")
            if event.device_id.startswith("bench-"):
                self._stats.inc("dropped_full_bench")
            else:
                self._stats.inc("dropped_full_normal")
            logger.warning("dropped event: bounded queue full (%d)", self._settings.queue_maxsize)
            return "dropped_full"
        return "queued"

    def _handle_raw_ack(self, topic: str, payload: bytes, stamp: datetime) -> str:
        try:
            ack = validate_ack(topic, payload, self._settings.max_payload_bytes)
        except ValidationError as exc:
            self._stats.inc("rejected")
            safe_topic = topic[:128] if isinstance(topic, str) else "<invalid>"
            logger.warning("rejected ack topic=%s reason=%s", safe_topic, exc)
            return "rejected"
        self._stats.inc("acks_received")
        try:
            self._queue.put_nowait(("ack", ack, stamp))
        except queue.Full:
            self._stats.inc("dropped_full")
            if ack.device_id.startswith("bench-"):
                self._stats.inc("dropped_full_bench")
            else:
                self._stats.inc("dropped_full_normal")
            logger.warning("dropped ack: bounded queue full (%d)", self._settings.queue_maxsize)
            return "dropped_full"
        return "queued"

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        if reason_code.is_failure:
            self._mqtt_connected.clear()
            logger.warning("mqtt connect failed: %s", reason_code)
            return
        res_tel, _ = client.subscribe(self._settings.mqtt_topic, qos=1)
        res_ack, _ = client.subscribe(self._settings.mqtt_ack_topic, qos=1)
        if res_tel == mqtt.MQTT_ERR_SUCCESS and res_ack == mqtt.MQTT_ERR_SUCCESS:
            self._mqtt_connected.set()
            logger.info(
                "mqtt connected and subscribed: %s, %s",
                self._settings.mqtt_topic,
                self._settings.mqtt_ack_topic,
            )
            self._push_status({"mqtt_connected": True})
        else:
            self._mqtt_connected.clear()
            logger.warning("mqtt subscribe failed tel=%s ack=%s", res_tel, res_ack)

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties) -> None:
        self._mqtt_connected.clear()
        logger.warning("mqtt disconnected: %s", reason_code)
        self._push_status({"mqtt_connected": False})

    def _on_message(self, client, userdata, msg) -> None:
        self.handle_raw_message(msg.topic, msg.payload)

    def _push_ws(self, message: dict[str, object], zone: str | None = None) -> None:
        if self._ws_hub is not None:
            self._ws_hub.publish(message, zone=zone)

    def _push_status(self, extra: dict[str, object]) -> None:
        body = {
            "source": "simulated",
            "mqtt_connected": self._mqtt_connected.is_set(),
            "server_time": datetime.now(timezone.utc).isoformat(),
            **extra,
        }
        self._push_ws({"type": "status", "data": body})

    def _snapshot_alert_state(self) -> tuple[dict[tuple[str, str], bool], dict[str, bool], dict[str, tuple[str, datetime]]]:
        with self._state_lock:
            return dict(self._active_alerts), dict(self._last_pir), dict(self._last_seen)

    def _restore_alert_state(
        self,
        snap: tuple[dict[tuple[str, str], bool], dict[str, bool], dict[str, tuple[str, datetime]]],
    ) -> None:
        active, last_pir, last_seen = snap
        with self._state_lock:
            self._active_alerts = active
            self._last_pir = last_pir
            self._last_seen = last_seen

    def _evaluate_alert_transitions(
        self,
        conn: psycopg.Connection,
        event: TelemetryEvent,
        received_at: datetime,
    ) -> list[dict[str, object]]:
        meta = event.meta
        zone = event.zone
        conditions = [
            (
                "timeout_lock",
                "critical",
                event.reason == "timeout_lock" or bool(meta.get("locked", False)),
                "Pump timeout lockout active; explicit reset required",
                "Pump timeout lockout cleared",
            ),
            (
                "invalid_soil",
                "warning",
                event.reason == "invalid_soil" or event.soil_percent is None,
                "Invalid or missing soil moisture reading; pump halted",
                "Soil moisture reading valid again",
            ),
            (
                "stuck_soil",
                "warning",
                bool(meta.get("soil_stuck", False)),
                "Soil moisture reading appears stuck",
                "Soil moisture reading changing normally",
            ),
            (
                "high_temp",
                "warning",
                bool(meta.get("high_temp_warning", False)),
                f"High temperature warning ({event.temperature_c} C)",
                f"Temperature returned below warning threshold ({event.temperature_c} C)",
            ),
            (
                "mq135_trend",
                "warning",
                bool(meta.get("mq135_trend_warning", False)),
                f"MQ-135 raw trend warning (raw={event.mq135_raw})",
                f"MQ-135 raw trend cleared (raw={event.mq135_raw})",
            ),
        ]

        emitted: list[dict[str, object]] = []
        with self._state_lock:
            stale_was_active = self._active_alerts.get((zone, "stale"), False)
            if stale_was_active:
                self._active_alerts[(zone, "stale")] = False
            prev_pir = self._last_pir.get(zone, False)
            self._last_pir[zone] = event.pir_state
            self._last_seen[zone] = (event.device_id, received_at)

            transitions: list[tuple[str, str, str, str, dict[str, object]]] = []
            if stale_was_active:
                transitions.append((
                    "stale",
                    "warning",
                    "cleared",
                    f"Zone {zone} telemetry resumed",
                    {"last_seen_at": received_at.astimezone(timezone.utc).isoformat()},
                ))

            for alert_type, severity, is_active, active_msg, clear_msg in conditions:
                key = (zone, alert_type)
                was_active = self._active_alerts.get(key, False)
                if is_active and not was_active:
                    self._active_alerts[key] = True
                    transitions.append((
                        alert_type,
                        severity,
                        "active",
                        active_msg,
                        {"seq": event.seq, "reason": event.reason},
                    ))
                elif not is_active and was_active:
                    self._active_alerts[key] = False
                    transitions.append((
                        alert_type,
                        severity,
                        "cleared",
                        clear_msg,
                        {"seq": event.seq, "reason": event.reason},
                    ))

            if event.pir_state and not prev_pir:
                transitions.append((
                    "motion",
                    "info",
                    "event",
                    f"Simulated motion detected in {zone}",
                    {"seq": event.seq, "pir_state": True},
                ))

            recovery = meta.get("recovery_summary")
            if isinstance(recovery, dict):
                transitions.append((
                    "recovery_summary",
                    "info",
                    "event",
                    f"Zone {zone} returned from telemetry blackout",
                    recovery,
                ))

        for alert_type, severity, state, msg, details in transitions:
            alert_row = insert_alert_on_conn(
                conn,
                zone=zone,
                device_id=event.device_id,
                alert_type=alert_type,
                severity=severity,
                state=state,
                message=msg,
                details=details,
                recorded_at=event.recorded_at,
                commit=False,
            )
            emitted.append(alert_row)
        return emitted

    def _collect_batch(self) -> list[tuple[str, object, datetime]]:
        try:
            first = self._queue.get(timeout=0.25)
        except queue.Empty:
            return []
        batch: list[tuple[str, object, datetime]] = [first]
        max_size = self._settings.batch_size
        if max_size <= 1 or self._stop_event.is_set():
            while len(batch) < max_size:
                try:
                    batch.append(self._queue.get_nowait())
                except queue.Empty:
                    break
            return batch

        deadline = time.monotonic() + (self._settings.batch_max_wait_ms / 1000.0)
        while len(batch) < max_size:
            remaining = deadline - time.monotonic()
            if remaining <= 0 or self._stop_event.is_set():
                try:
                    batch.append(self._queue.get_nowait())
                    continue
                except queue.Empty:
                    break
            try:
                batch.append(self._queue.get(timeout=remaining))
            except queue.Empty:
                break
        return batch

    def _flush_batch(
        self,
        conn: psycopg.Connection,
        batch: list[tuple[str, object, datetime]],
    ) -> None:
        alert_snap = self._snapshot_alert_state()
        seen_keys: set[tuple[str, str, int]] = set()
        unique_telemetry: list[tuple[TelemetryEvent, datetime]] = []
        intra_dup_count = 0
        ordered_acks: list[tuple[AckEvent, datetime]] = []

        for kind, item, received_at in batch:
            if kind == "telemetry":
                event = item
                assert isinstance(event, TelemetryEvent)
                key = (event.device_id, event.boot_id, event.seq)
                if key in seen_keys:
                    intra_dup_count += 1
                else:
                    seen_keys.add(key)
                    unique_telemetry.append((event, received_at))
            else:
                assert isinstance(item, AckEvent)
                ordered_acks.append((item, received_at))

        ws_messages: list[tuple[dict[str, object], str]] = []
        inserted_events: list[tuple[TelemetryEvent, datetime]] = []
        db_dup_count = 0
        total_alerts = 0

        try:
            if len(unique_telemetry) == 1:
                ev, rcv = unique_telemetry[0]
                row_id = insert_event_on_conn(conn, ev, rcv, commit=False)
                if row_id is None:
                    db_dup_count += 1
                else:
                    inserted_events.append((ev, rcv))
                    alerts = self._evaluate_alert_transitions(conn, ev, rcv)
                    total_alerts += len(alerts)
                    ws_messages.append(
                        ({"type": "telemetry", "id": row_id, "data": _telemetry_out(row_id, ev, rcv)}, ev.zone)
                    )
                    for alert_row in alerts:
                        ws_messages.append(
                            ({"type": "alert", "id": alert_row["id"], "data": alert_row}, ev.zone)
                        )
            elif unique_telemetry:
                id_map = insert_events_batch_on_conn(conn, unique_telemetry, commit=False)
                for ev, rcv in unique_telemetry:
                    key = (ev.device_id, ev.boot_id, ev.seq)
                    row_id = id_map.get(key)
                    if row_id is None:
                        db_dup_count += 1
                    else:
                        inserted_events.append((ev, rcv))
                        alerts = self._evaluate_alert_transitions(conn, ev, rcv)
                        total_alerts += len(alerts)
                        ws_messages.append(
                            ({"type": "telemetry", "id": row_id, "data": _telemetry_out(row_id, ev, rcv)}, ev.zone)
                        )
                        for alert_row in alerts:
                            ws_messages.append(
                                ({"type": "alert", "id": alert_row["id"], "data": alert_row}, ev.zone)
                            )

            for ack, rcv in ordered_acks:
                updated = apply_ack_on_conn(conn, ack, rcv, commit=False)
                if updated is not None:
                    ws_messages.append(({"type": "command", "data": updated}, ack.zone))

            conn.commit()
        except Exception:
            self._restore_alert_state(alert_snap)
            raise

        # Post-commit bookkeeping, latency measurement, and WebSocket publication.
        committed_at = datetime.now(timezone.utc)
        total_dups = intra_dup_count + db_dup_count
        if inserted_events:
            self._stats.inc("inserted", len(inserted_events))
            latencies = [
                max(0.0, (committed_at - ev.recorded_at.astimezone(timezone.utc)).total_seconds() * 1000.0)
                for ev, _ in inserted_events
            ]
            self._stats.record_commit_latencies(latencies)
        if total_dups:
            self._stats.inc("duplicates", total_dups)
        if total_alerts:
            self._stats.inc("alerts_recorded", total_alerts)
        self._stats.inc("batches_committed")

        for msg, zone in ws_messages:
            self._push_ws(msg, zone=zone)

    def _writer_loop(self) -> None:
        conn: psycopg.Connection | None = None
        pending_batch: list[tuple[str, object, datetime]] = []
        backoff = 0.25
        try:
            while True:
                if not pending_batch:
                    pending_batch = self._collect_batch()
                    if not pending_batch:
                        if self._stop_event.is_set():
                            break
                        continue

                if conn is None:
                    if self._stop_event.is_set():
                        break
                    try:
                        conn = self._db.connect_writer()
                        active, last_pir = load_alert_seed_on_conn(conn)
                        with self._state_lock:
                            self._active_alerts = active
                            self._last_pir = last_pir
                        backoff = 0.25
                    except psycopg.Error as exc:
                        self._stats.inc("db_errors")
                        logger.warning("db writer connect failed: %s", exc.__class__.__name__)
                        self._stop_event.wait(backoff)
                        backoff = min(backoff * 2, 5.0)
                        continue

                try:
                    self._flush_batch(conn, pending_batch)
                except (psycopg.DataError, psycopg.IntegrityError) as exc:
                    logger.warning(
                        "batch integrity/data error (%d items); isolating individually: %s",
                        len(pending_batch),
                        exc.__class__.__name__,
                    )
                    try:
                        conn.rollback()
                    except psycopg.Error:
                        self._close_quietly(conn)
                        conn = None
                        continue
                    # Replay each item individually so one bad row never discards valid rows.
                    remaining = pending_batch
                    pending_batch = []
                    for idx, single in enumerate(remaining):
                        try:
                            self._flush_batch(conn, [single])
                        except (psycopg.DataError, psycopg.IntegrityError) as s_exc:
                            self._stats.inc("rejected")
                            logger.warning("db rejected item kind=%s error=%s", single[0], s_exc.__class__.__name__)
                            try:
                                conn.rollback()
                            except psycopg.Error:
                                self._close_quietly(conn)
                                conn = None
                                pending_batch = remaining[idx + 1 :]
                                break
                        except psycopg.Error:
                            self._stats.inc("db_errors")
                            self._close_quietly(conn)
                            conn = None
                            pending_batch = remaining[idx:]
                            break
                    continue
                except psycopg.Error as exc:
                    self._stats.inc("db_errors")
                    logger.warning("db batch write failed: %s", exc.__class__.__name__)
                    self._close_quietly(conn)
                    conn = None
                    if self._stop_event.is_set():
                        break
                    self._stop_event.wait(backoff)
                    backoff = min(backoff * 2, 5.0)
                    continue

                pending_batch = []
                backoff = 0.25
        finally:
            if conn is not None:
                self._close_quietly(conn)

    def _monitor_loop(self) -> None:
        conn: psycopg.Connection | None = None
        try:
            while not self._stop_event.wait(1.0):
                now = datetime.now(timezone.utc)
                newly_stale: list[tuple[str, str, datetime, float]] = []
                with self._state_lock:
                    for zone, (device_id, last_seen) in self._last_seen.items():
                        age = (now - last_seen).total_seconds()
                        key = (zone, "stale")
                        if age > self._settings.stale_after_seconds and not self._active_alerts.get(key, False):
                            self._active_alerts[key] = True
                            newly_stale.append((zone, device_id, last_seen, age))

                if conn is None:
                    try:
                        conn = self._db.connect_writer()
                    except psycopg.Error:
                        for zone, _, _, _ in newly_stale:
                            with self._state_lock:
                                self._active_alerts[(zone, "stale")] = False
                        continue

                try:
                    for zone, device_id, last_seen, age in newly_stale:
                        alert_row = insert_alert_on_conn(
                            conn,
                            zone=zone,
                            device_id=device_id,
                            alert_type="stale",
                            severity="warning",
                            state="active",
                            message=f"Zone {zone} telemetry stale ({age:.1f}s since last reading)",
                            details={
                                "last_seen_at": last_seen.astimezone(timezone.utc).isoformat(),
                                "age_seconds": round(age, 2),
                            },
                            recorded_at=now,
                        )
                        self._stats.inc("alerts_recorded")
                        self._push_ws({"type": "alert", "id": alert_row["id"], "data": alert_row}, zone=zone)
                        self._push_status({"zone": zone, "stale": True, "age_seconds": round(age, 2)})

                    expired = expire_pending_commands_on_conn(conn)
                    if expired:
                        self._stats.inc("commands_expired", len(expired))
                        for cmd in expired:
                            self._push_ws({"type": "command", "data": cmd}, zone=str(cmd["zone"]))

                    if self._settings.retention_enabled and time.monotonic() >= self._next_retention_at:
                        policy = RetentionPolicy(
                            max_age_days=self._settings.retention_max_age_days,
                            batch_size=self._settings.retention_batch_size,
                            max_batches_per_run=self._settings.retention_max_batches_per_run,
                            dry_run=self._settings.retention_dry_run,
                        )
                        result = run_telemetry_retention(conn, policy)
                        with self._state_lock:
                            self._last_retention_result = result.to_dict()
                        self._next_retention_at = time.monotonic() + self._settings.retention_interval_seconds
                        logger.info(
                            "retention dry_run=%s eligible=%d deleted=%d batches=%d remaining=%d capped=%s",
                            result.dry_run,
                            result.eligible_before,
                            result.deleted_rows,
                            result.batches_executed,
                            result.remaining_eligible,
                            result.capped_by_max_batches,
                        )
                except psycopg.Error as exc:
                    logger.warning("monitor db error: %s", exc.__class__.__name__)
                    for zone, _, _, _ in newly_stale:
                        with self._state_lock:
                            self._active_alerts[(zone, "stale")] = False
                    self._close_quietly(conn)
                    conn = None
        finally:
            if conn is not None:
                self._close_quietly(conn)

    @staticmethod
    def _close_quietly(conn: psycopg.Connection) -> None:
        try:
            conn.close()
        except psycopg.Error:
            pass

    def health_snapshot(self) -> dict[str, object]:
        with self._state_lock:
            last_retention = dict(self._last_retention_result) if self._last_retention_result is not None else None
        return {
            "mqtt_connected": self._mqtt_connected.is_set(),
            "writer_alive": bool(self._writer_thread and self._writer_thread.is_alive()),
            "monitor_alive": bool(self._monitor_thread and self._monitor_thread.is_alive()),
            "ws_clients": self._ws_hub.client_count() if self._ws_hub is not None else 0,
            "queue_depth": self._queue.qsize(),
            "queue_maxsize": self._settings.queue_maxsize,
            "batch_size": self._settings.batch_size,
            "batch_max_wait_ms": self._settings.batch_max_wait_ms,
            "stale_after_seconds": self._settings.stale_after_seconds,
            "retention": {
                "enabled": self._settings.retention_enabled,
                "dry_run": self._settings.retention_dry_run,
                "max_age_days": self._settings.retention_max_age_days,
                "batch_size": self._settings.retention_batch_size,
                "max_batches_per_run": self._settings.retention_max_batches_per_run,
                "interval_seconds": self._settings.retention_interval_seconds,
                "last_run": last_retention,
            },
            "counters": self._stats.snapshot(),
            "commit_latency_ms": self._stats.latency_snapshot(),
        }
