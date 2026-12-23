"""Unit tests for Telemetry v1 validation, bounded handoff, and ingestion."""
from datetime import datetime, timezone
import json
import unittest
from unittest.mock import MagicMock, patch

from config import Settings
from ingest import TelemetryIngestor
from main import create_app
from validation import ValidationError, validate_telemetry


def sample_payload(**overrides) -> dict[str, object]:
    row: dict[str, object] = {
        "schema_version": 1,
        "device_id": "sim-tomato",
        "zone": "tomato",
        "boot_id": "1313d73b-b921-40bf-b400-8b74e753f431",
        "seq": 1,
        "source": "simulated",
        "timestamp": "2026-12-23T08:00:00+00:00",
        "temperature_c": 24.22,
        "humidity_percent": 68.7,
        "ldr_raw": 1173,
        "mq135_raw": 495,
        "pir_state": False,
        "soil_percent": 28.7,
        "pump_on": True,
        "reason": "watering",
    }
    row.update(overrides)
    return row


def encode(obj: object) -> bytes:
    return json.dumps(obj).encode("utf-8")


TOPIC = "nursery/v1/sim-tomato/telemetry"


class TestValidation(unittest.TestCase):
    def test_valid_payload(self):
        event = validate_telemetry(TOPIC, encode(sample_payload()))
        self.assertEqual(event.device_id, "sim-tomato")
        self.assertEqual(event.zone, "tomato")
        self.assertEqual(event.seq, 1)
        self.assertEqual(event.recorded_at, datetime(2026, 12, 23, 8, 0, tzinfo=timezone.utc))
        self.assertEqual(event.soil_percent, 28.7)

    def test_valid_null_soil_and_z_timestamp(self):
        payload = sample_payload(soil_percent=None, timestamp="2026-12-23T08:00:00Z")
        event = validate_telemetry(TOPIC, encode(payload))
        self.assertIsNone(event.soil_percent)
        self.assertEqual(event.recorded_at.tzinfo, timezone.utc)

    def test_topic_mismatch_and_bad_topics(self):
        with self.assertRaises(ValidationError):
            validate_telemetry("nursery/v1/sim-aloe/telemetry", encode(sample_payload()))
        for bad_topic in (
            "nursery/v2/sim-tomato/telemetry",
            "nursery/v1/sim-tomato/status",
            "nursery/v1/BAD/telemetry",
            "nursery/v1/sim-tomato/telemetry/extra",
        ):
            with self.assertRaises(ValidationError):
                validate_telemetry(bad_topic, encode(sample_payload()))

    def test_rejects_bad_encoding_json_and_non_finite(self):
        for raw in (
            b"",
            b"\xff\xfe",
            b"not-json",
            b"[]",
            b'{"a":1,"a":2}',
            b'{"temperature_c": NaN}',
            b'{"temperature_c": Infinity}',
            encode(sample_payload(temperature_c=float("nan"))),
            encode(sample_payload(temperature_c=float("inf"))),
        ):
            with self.assertRaises(ValidationError):
                validate_telemetry(TOPIC, raw)

    def test_rejects_oversized_payload(self):
        with self.assertRaises(ValidationError):
            validate_telemetry(TOPIC, encode(sample_payload()), max_payload_bytes=32)

    def test_rejects_missing_or_strict_type_errors(self):
        missing = sample_payload()
        del missing["soil_percent"]
        with self.assertRaises(ValidationError):
            validate_telemetry(TOPIC, encode(missing))

        bad_cases = [
            {"schema_version": 2},
            {"schema_version": True},
            {"schema_version": 1.0},
            {"seq": 0},
            {"seq": True},
            {"seq": 1.0},
            {"source": "hardware"},
            {"boot_id": "not-a-uuid"},
            {"boot_id": "1313d73bb92140bfb4008b74e753f431"},
            {"timestamp": "2026-12-23T08:00:00"},
            {"timestamp": "2026-12-23T08:00:00+05:30"},
            {"timestamp": "2026-12-23"},
            {"temperature_c": True},
            {"temperature_c": "24.2"},
            {"humidity_percent": -0.1},
            {"humidity_percent": 100.1},
            {"soil_percent": -1},
            {"soil_percent": 101},
            {"soil_percent": False},
            {"ldr_raw": -1},
            {"ldr_raw": 4096},
            {"ldr_raw": 100.5},
            {"mq135_raw": -1},
            {"mq135_raw": 4096},
            {"pir_state": 1},
            {"pump_on": "true"},
            {"reason": ""},
            {"reason": " watering"},
            {"zone": "BAD ZONE"},
        ]
        for override in bad_cases:
            with self.subTest(override=override):
                with self.assertRaises(ValidationError):
                    validate_telemetry(TOPIC, encode(sample_payload(**override)))


class TestIngestor(unittest.TestCase):
    def test_bounded_queue_and_malformed_rejection(self):
        settings = Settings(queue_maxsize=2)
        ingestor = TelemetryIngestor(settings, MagicMock())
        self.assertEqual(ingestor.handle_raw_message(TOPIC, b"bad"), "rejected")
        self.assertEqual(ingestor.handle_raw_message(TOPIC, encode(sample_payload(seq=1))), "queued")
        self.assertEqual(ingestor.handle_raw_message(TOPIC, encode(sample_payload(seq=2))), "queued")
        self.assertEqual(ingestor.handle_raw_message(TOPIC, encode(sample_payload(seq=3))), "dropped_full")
        snap = ingestor.health_snapshot()
        self.assertEqual(snap["queue_depth"], 2)
        self.assertEqual(snap["counters"]["received"], 4)
        self.assertEqual(snap["counters"]["rejected"], 1)
        self.assertEqual(snap["counters"]["dropped_full"], 1)

    def test_resubscribes_on_connect(self):
        settings = Settings(mqtt_topic="nursery/v1/+/telemetry")
        ingestor = TelemetryIngestor(settings, MagicMock())
        client = MagicMock()
        client.subscribe.return_value = (0, 1)
        reason = MagicMock(is_failure=False)
        ingestor._on_connect(client, None, None, reason, None)
        client.subscribe.assert_called_once_with("nursery/v1/+/telemetry", qos=1)
        self.assertTrue(ingestor.health_snapshot()["mqtt_connected"])
        ingestor._on_disconnect(client, None, None, MagicMock(), None)
        self.assertFalse(ingestor.health_snapshot()["mqtt_connected"])

    def test_writer_counts_insert_and_duplicate(self):
        fake_db = MagicMock()
        fake_conn = MagicMock()
        fake_db.connect_writer.return_value = fake_conn
        ingestor = TelemetryIngestor(Settings(queue_maxsize=4), fake_db)
        ingestor.handle_raw_message(TOPIC, encode(sample_payload(seq=1)))
        ingestor.handle_raw_message(TOPIC, encode(sample_payload(seq=1)))

        def fake_insert(_conn, _event, _received_at):
            if fake_insert.calls == 0:
                fake_insert.calls += 1
                return True
            ingestor._stop_event.set()
            return False

        fake_insert.calls = 0
        with patch("ingest.insert_event_on_conn", side_effect=fake_insert):
            ingestor._writer_loop()
        counters = ingestor.health_snapshot()["counters"]
        self.assertEqual(counters["inserted"], 1)
        self.assertEqual(counters["duplicates"], 1)
        fake_conn.close.assert_called_once()

    def test_app_routes_registered(self):
        app = create_app(Settings())
        paths = {route.path for route in app.routes}
        self.assertIn("/health", paths)
        self.assertIn("/api/zones", paths)


if __name__ == "__main__":
    unittest.main()
