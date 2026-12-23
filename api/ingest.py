"""Paho MQTT v2 subscriber with bounded queue handoff to a single DB writer."""
from datetime import datetime, timezone
import logging
import queue
import threading
from uuid import uuid4

import paho.mqtt.client as mqtt
import psycopg

from config import Settings
from db import Database, insert_event_on_conn
from validation import TelemetryEvent, ValidationError, validate_telemetry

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
        }

    def inc(self, key: str, amount: int = 1) -> None:
        with self._lock:
            self._counts[key] += amount

    def snapshot(self) -> dict[str, int]:
        with self._lock:
            return dict(self._counts)


class TelemetryIngestor:
    def __init__(self, settings: Settings, db: Database) -> None:
        self._settings = settings
        self._db = db
        self._stats = IngestStats()
        self._queue: queue.Queue[tuple[TelemetryEvent, datetime]] = queue.Queue(
            maxsize=settings.queue_maxsize
        )
        self._stop_event = threading.Event()
        self._mqtt_connected = threading.Event()
        self._writer_thread: threading.Thread | None = None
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
        self._writer_thread = threading.Thread(
            target=self._writer_loop,
            name="telemetry-db-writer",
            daemon=True,
        )
        self._writer_thread.start()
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

    def handle_raw_message(
        self,
        topic: str,
        payload: bytes,
        received_at: datetime | None = None,
    ) -> str:
        stamp = received_at or datetime.now(timezone.utc)
        self._stats.inc("received")
        try:
            event = validate_telemetry(topic, payload, self._settings.max_payload_bytes)
        except ValidationError as exc:
            self._stats.inc("rejected")
            safe_topic = topic[:128] if isinstance(topic, str) else "<invalid>"
            logger.warning("rejected topic=%s reason=%s", safe_topic, exc)
            return "rejected"
        try:
            self._queue.put_nowait((event, stamp))
        except queue.Full:
            self._stats.inc("dropped_full")
            logger.warning("dropped event: bounded queue full (%d)", self._settings.queue_maxsize)
            return "dropped_full"
        return "queued"

    def _on_connect(self, client, userdata, flags, reason_code, properties) -> None:
        if reason_code.is_failure:
            self._mqtt_connected.clear()
            logger.warning("mqtt connect failed: %s", reason_code)
            return
        result, _ = client.subscribe(self._settings.mqtt_topic, qos=1)
        if result == mqtt.MQTT_ERR_SUCCESS:
            self._mqtt_connected.set()
            logger.info("mqtt connected and subscribed: %s", self._settings.mqtt_topic)
        else:
            self._mqtt_connected.clear()
            logger.warning("mqtt subscribe failed rc=%s", result)

    def _on_disconnect(self, client, userdata, disconnect_flags, reason_code, properties) -> None:
        self._mqtt_connected.clear()
        logger.warning("mqtt disconnected: %s", reason_code)

    def _on_message(self, client, userdata, msg) -> None:
        self.handle_raw_message(msg.topic, msg.payload)

    def _writer_loop(self) -> None:
        conn: psycopg.Connection | None = None
        pending: tuple[TelemetryEvent, datetime] | None = None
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
                        backoff = 0.25
                    except psycopg.Error as exc:
                        self._stats.inc("db_errors")
                        logger.warning("db writer connect failed: %s", exc.__class__.__name__)
                        self._stop_event.wait(backoff)
                        backoff = min(backoff * 2, 5.0)
                        continue

                event, received_at = pending
                try:
                    inserted = insert_event_on_conn(conn, event, received_at)
                except (psycopg.DataError, psycopg.IntegrityError) as exc:
                    self._stats.inc("rejected")
                    logger.warning("db rejected event device=%s seq=%d error=%s",
                                   event.device_id, event.seq, exc.__class__.__name__)
                    try:
                        conn.rollback()
                    except psycopg.Error:
                        self._close_quietly(conn)
                        conn = None
                    pending = None
                    continue
                except psycopg.Error as exc:
                    self._stats.inc("db_errors")
                    logger.warning("db write failed: %s", exc.__class__.__name__)
                    self._close_quietly(conn)
                    conn = None
                    if self._stop_event.is_set():
                        break
                    self._stop_event.wait(backoff)
                    backoff = min(backoff * 2, 5.0)
                    continue

                self._stats.inc("inserted" if inserted else "duplicates")
                pending = None
                backoff = 0.25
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
            "queue_depth": self._queue.qsize(),
            "queue_maxsize": self._settings.queue_maxsize,
            "counters": self._stats.snapshot(),
        }
