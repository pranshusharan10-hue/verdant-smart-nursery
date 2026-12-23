"""Paho MQTT v2 subscriber/publisher with bounded DB writer, alerts, and WS push."""
from datetime import datetime, timezone
import json
import logging
import queue
import threading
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
    load_alert_seed_on_conn,
)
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
            "db_errors": 0,
            "acks_received": 0,
            "alerts_recorded": 0,
            "commands_published": 0,
            "commands_expired": 0,
        }

    def inc(self, key: str, amount: int = 1) -> None:
        with self._lock:
            self._counts[key] += amount

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self._counts)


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
            logger.info("mqtt connected and subscribed: %s, %s",
                        self._settings.mqtt_topic, self._settings.mqtt_ack_topic)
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

    def _revert_alert_flags(self, zone: str, emitted: list[dict[str, object]]) -> None:
        if not emitted:
            return
        with self._state_lock:
            for item in emitted:
                if item["state"] == "active":
                    self._active_alerts[(zone, str(item["alert_type"]))] = False
                elif item["state"] == "cleared":
                    self._active_alerts[(zone, str(item["alert_type"]))] = True

    def _writer_loop(self) -> None:
        conn: psycopg.Connection | None = None
        pending: tuple[str, object, datetime] | None = None
        backoff = 0.25
        try:
            while True:
                if pending is None:
                    try:
                        pending = self._queue.get(timeout=0.25)
                    except queue.Empty:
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

                kind, item, received_at = pending
                emitted_alerts: list[dict[str, object]] = []
                try:
                    if kind == "telemetry":
                        event = item
                        assert isinstance(event, TelemetryEvent)
                        row_id = insert_event_on_conn(conn, event, received_at, commit=False)
                        if row_id is None:
                            conn.commit()
                            self._stats.inc("duplicates")
                        else:
                            emitted_alerts = self._evaluate_alert_transitions(conn, event, received_at)
                            conn.commit()
                            self._stats.inc("inserted")
                            if emitted_alerts:
                                self._stats.inc("alerts_recorded", len(emitted_alerts))
                            payload_out: dict[str, object] = {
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
                            self._push_ws(
                                {"type": "telemetry", "id": row_id, "data": payload_out},
                                zone=event.zone,
                            )
                            for alert_row in emitted_alerts:
                                self._push_ws(
                                    {"type": "alert", "id": alert_row["id"], "data": alert_row},
                                    zone=event.zone,
                                )
                    else:
                        ack = item
                        assert isinstance(ack, AckEvent)
                        updated = apply_ack_on_conn(conn, ack, received_at)
                        if updated is not None:
                            self._push_ws(
                                {"type": "command", "data": updated},
                                zone=ack.zone,
                            )
                except (psycopg.DataError, psycopg.IntegrityError) as exc:
                    if kind == "telemetry" and isinstance(item, TelemetryEvent):
                        self._revert_alert_flags(item.zone, emitted_alerts)
                    self._stats.inc("rejected")
                    logger.warning("db rejected item kind=%s error=%s", kind, exc.__class__.__name__)
                    try:
                        conn.rollback()
                    except psycopg.Error:
                        self._close_quietly(conn)
                        conn = None
                    pending = None
                    continue
                except psycopg.Error as exc:
                    if kind == "telemetry" and isinstance(item, TelemetryEvent):
                        self._revert_alert_flags(item.zone, emitted_alerts)
                    self._stats.inc("db_errors")
                    logger.warning("db write failed: %s", exc.__class__.__name__)
                    self._close_quietly(conn)
                    conn = None
                    if self._stop_event.is_set():
                        break
                    self._stop_event.wait(backoff)
                    backoff = min(backoff * 2, 5.0)
                    continue

                pending = None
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
        return {
            "mqtt_connected": self._mqtt_connected.is_set(),
            "writer_alive": bool(self._writer_thread and self._writer_thread.is_alive()),
            "monitor_alive": bool(self._monitor_thread and self._monitor_thread.is_alive()),
            "ws_clients": self._ws_hub.client_count() if self._ws_hub is not None else 0,
            "queue_depth": self._queue.qsize(),
            "queue_maxsize": self._settings.queue_maxsize,
            "stale_after_seconds": self._settings.stale_after_seconds,
            "counters": self._stats.snapshot(),
        }
