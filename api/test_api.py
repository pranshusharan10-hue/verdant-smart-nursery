"""Unit tests for Telemetry v1 validation, bounded handoff, and ingestion."""
from datetime import datetime, timezone
import json
import unittest
from unittest.mock import MagicMock, patch

from analytics import compare_irrigation
from config import Settings
from ws import WsHub
from demo import DemoRunner
from ingest import TelemetryIngestor
from main import create_app
from retention import RetentionPolicy, run_telemetry_retention
from validation import (
    ValidationError,
    validate_ack,
    validate_command_request,
    validate_telemetry,
)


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
    def test_thresholds_must_remain_distinct_after_rounding(self):
        with self.assertRaises(ValidationError):
            validate_command_request(encode({"action": "set_thresholds", "params": {"low": 35.001, "high": 35.002}}))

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
        settings = Settings(mqtt_topic="nursery/v1/+/telemetry", mqtt_ack_topic="nursery/v1/+/ack")
        ingestor = TelemetryIngestor(settings, MagicMock())
        client = MagicMock()
        client.subscribe.return_value = (0, 1)
        reason = MagicMock(is_failure=False)
        ingestor._on_connect(client, None, None, reason, None)
        self.assertEqual(client.subscribe.call_count, 2)
        client.subscribe.assert_any_call("nursery/v1/+/telemetry", qos=1)
        client.subscribe.assert_any_call("nursery/v1/+/ack", qos=1)
        self.assertTrue(ingestor.health_snapshot()["mqtt_connected"])
        ingestor._on_disconnect(client, None, None, MagicMock(), None)
        self.assertFalse(ingestor.health_snapshot()["mqtt_connected"])

    def test_writer_counts_insert_and_duplicate(self):
        fake_db = MagicMock()
        fake_conn = MagicMock()
        fake_db.connect_writer.return_value = fake_conn
        ingestor = TelemetryIngestor(Settings(queue_maxsize=4, batch_size=1), fake_db)
        ingestor.handle_raw_message(TOPIC, encode(sample_payload(seq=1)))
        ingestor.handle_raw_message(TOPIC, encode(sample_payload(seq=1)))

        def fake_insert(_conn, _event, _received_at, **_kwargs):
            if fake_insert.calls == 0:
                fake_insert.calls += 1
                return 42
            ingestor._stop_event.set()
            return None

        fake_insert.calls = 0
        with (
            patch("ingest.load_alert_seed_on_conn", return_value=({}, {})),
            patch("ingest.insert_event_on_conn", side_effect=fake_insert),
        ):
            ingestor._writer_loop()
        counters = ingestor.health_snapshot()["counters"]
        self.assertEqual(counters["inserted"], 1)
        self.assertEqual(counters["duplicates"], 1)
        fake_conn.close.assert_called_once()

    def test_batch_dedupe_and_post_commit_ws_order(self):
        import psycopg
        fake_db = MagicMock()
        fake_conn = MagicMock()
        fake_ws = MagicMock()
        events_log = []
        fake_conn.commit.side_effect = lambda: events_log.append("commit")
        fake_ws.publish.side_effect = lambda msg, zone=None: events_log.append(("ws", msg["type"], msg["id"]))

        ingestor = TelemetryIngestor(Settings(queue_maxsize=16, batch_size=4, batch_max_wait_ms=10), fake_db, ws_hub=fake_ws)
        # Intra-batch duplicate for seq=1 plus distinct seq=2 and cross-batch duplicate seq=3
        ingestor.handle_raw_message(TOPIC, encode(sample_payload(seq=1)))
        ingestor.handle_raw_message(TOPIC, encode(sample_payload(seq=1)))
        ingestor.handle_raw_message(TOPIC, encode(sample_payload(seq=2)))
        ingestor.handle_raw_message(TOPIC, encode(sample_payload(seq=3)))
        batch = ingestor._collect_batch()
        self.assertEqual(len(batch), 4)

        boot_id = "1313d73b-b921-40bf-b400-8b74e753f431"
        with patch(
            "ingest.insert_events_batch_on_conn",
            return_value={
                ("sim-tomato", boot_id, 1): 101,
                ("sim-tomato", boot_id, 2): 102,
                # seq=3 omitted -> DB duplicate
            },
        ):
            ingestor._flush_batch(fake_conn, batch)

        self.assertEqual(events_log[0], "commit")
        self.assertEqual(events_log[1:], [("ws", "telemetry", 101), ("ws", "telemetry", 102)])
        counters = ingestor.health_snapshot()["counters"]
        self.assertEqual(counters["inserted"], 2)
        self.assertEqual(counters["duplicates"], 2)  # 1 intra-batch + 1 DB duplicate
        self.assertEqual(counters["batches_committed"], 1)

        # Rollback on failure must NOT publish WS or increment inserted
        events_log.clear()
        fake_conn.commit.side_effect = psycopg.OperationalError("lost conn")
        with (
            patch("ingest.insert_events_batch_on_conn", return_value={("sim-tomato", boot_id, 4): 104}),
            self.assertRaises(psycopg.OperationalError),
        ):
            ingestor.handle_raw_message(TOPIC, encode(sample_payload(seq=4)))
            ingestor._flush_batch(fake_conn, ingestor._collect_batch())
        self.assertEqual(events_log, [])
        self.assertEqual(ingestor.health_snapshot()["counters"]["inserted"], 2)

    def test_batch_bad_row_isolation_and_shutdown_flush(self):
        import psycopg
        fake_db = MagicMock()
        fake_conn = MagicMock()
        fake_ws = MagicMock()
        fake_db.connect_writer.return_value = fake_conn

        ingestor = TelemetryIngestor(Settings(queue_maxsize=16, batch_size=50, batch_max_wait_ms=200), fake_db, ws_hub=fake_ws)
        # 3 items: seq=1 valid, seq=2 raises DataError, seq=3 valid
        ingestor.handle_raw_message(TOPIC, encode(sample_payload(seq=1)))
        ingestor.handle_raw_message(TOPIC, encode(sample_payload(seq=2)))
        ingestor.handle_raw_message(TOPIC, encode(sample_payload(seq=3)))
        # Signal stop before writer starts -> must flush all 3 immediately without waiting 200ms
        ingestor._stop_event.set()

        def single_insert(_conn, event, _rcv, **_kwargs):
            if event.seq == 2:
                raise psycopg.DataError("bad row")
            return 200 + event.seq

        with (
            patch("ingest.load_alert_seed_on_conn", return_value=({}, {})),
            patch("ingest.insert_events_batch_on_conn", side_effect=psycopg.DataError("batch failed")),
            patch("ingest.insert_event_on_conn", side_effect=single_insert),
        ):
            # Override early break on stop_event when conn is None by running directly on connected state:
            ingestor._stop_event.clear()
            batch = ingestor._collect_batch()
            ingestor._stop_event.set()
            ingestor._queue.put_nowait(batch[0])
            ingestor._queue.put_nowait(batch[1])
            ingestor._queue.put_nowait(batch[2])
            ingestor._stop_event.clear()
            # Trigger graceful stop after both valid rows commit
            commits = [0]
            def commit_then_stop():
                commits[0] += 1
                if commits[0] >= 2:
                    ingestor._stop_event.set()
            fake_conn.commit.side_effect = commit_then_stop
            ingestor._writer_loop()

        counters = ingestor.health_snapshot()["counters"]
        self.assertEqual(counters["inserted"], 2)
        self.assertEqual(counters["rejected"], 1)
        self.assertEqual(fake_ws.publish.call_count, 2)

    def test_partial_batch_low_traffic_and_dropped_bench_counters(self):
        ingestor = TelemetryIngestor(Settings(queue_maxsize=2, batch_size=50, batch_max_wait_ms=15), MagicMock())
        ingestor.handle_raw_message(TOPIC, encode(sample_payload(seq=1)))
        t0 = __import__("time").monotonic()
        batch = ingestor._collect_batch()
        elapsed_ms = (__import__("time").monotonic() - t0) * 1000.0
        self.assertEqual(len(batch), 1)
        self.assertLess(elapsed_ms, 120.0)

        bench_topic = "nursery/v1/bench-0001/telemetry"
        bench_row = sample_payload(device_id="bench-0001", zone="bench-load", seq=1)
        self.assertEqual(ingestor.handle_raw_message(bench_topic, encode(bench_row)), "queued")
        self.assertEqual(ingestor.handle_raw_message(TOPIC, encode(sample_payload(seq=2))), "queued")
        self.assertEqual(ingestor.handle_raw_message(bench_topic, encode(sample_payload(device_id="bench-0001", zone="bench-load", seq=2))), "dropped_full")
        self.assertEqual(ingestor.handle_raw_message(TOPIC, encode(sample_payload(seq=3))), "dropped_full")
        counters = ingestor.health_snapshot()["counters"]
        self.assertEqual(counters["dropped_full"], 2)
        self.assertEqual(counters["dropped_full_bench"], 1)
        self.assertEqual(counters["dropped_full_normal"], 1)

    def test_app_routes_registered(self):
        app = create_app(Settings())
        paths = {route.path for route in app.routes}
        self.assertIn("/health", paths)
        self.assertIn("/api/zones", paths)
        self.assertIn("/api/zones/{zone}/history", paths)
        self.assertIn("/api/alerts", paths)
        self.assertIn("/api/zones/{zone}/commands", paths)
        self.assertIn("/api/zones/{zone}/commands/{command_id}", paths)
        self.assertIn("/api/demo/status", paths)
        self.assertIn("/api/demo/start", paths)
        self.assertIn("/api/demo/restore", paths)
        self.assertIn("/api/analytics/irrigation", paths)
        self.assertIn("/ws", paths)

    def test_command_and_ack_validation(self):
        action, cmd_id, params, ttl = validate_command_request(
            encode({"action": "set_thresholds", "params": {"low": 25, "high": 60}, "ttl_seconds": 12})
        )
        self.assertEqual((action, cmd_id, params, ttl), ("set_thresholds", None, {"low": 25.0, "high": 60.0}, 12))

        for bad in (
            {"action": "set_thresholds", "params": {"low": 60, "high": 60}},
            {"action": "set_thresholds", "params": {"low": 70, "high": 40}},
            {"action": "set_thresholds", "params": {"low": -1, "high": 40}},
            {"action": "set_thresholds", "params": {"low": True, "high": 40}},
            {"action": "manual_water", "params": {"duration_seconds": 17}},
            {"action": "manual_water", "params": {"duration_seconds": 0}},
            {"action": "blackout", "params": {"duration_seconds": 61}},
            {"action": "set_soil", "params": {"soil_percent": 101}},
            {"action": "set_soil", "params": {"soil_percent": -1}},
            {"action": "set_soil", "params": {"soil_percent": True}},
            {"action": "set_fault", "params": {"fault": "bogus", "enabled": True}},
            {"action": "set_fault", "params": {"fault": "none", "enabled": True}},
            {"action": "set_rain", "params": {"enabled": "yes"}},
            {"action": "auto", "params": {"extra": 1}},
            {"action": "unknown", "params": {}},
        ):
            with self.subTest(bad=bad):
                with self.assertRaises(ValidationError):
                    validate_command_request(encode(bad))

        ack_topic = "nursery/v1/sim-tomato/ack"
        ack = validate_ack(
            ack_topic,
            encode({
                "schema_version": 1,
                "command_id": "1313d73b-b921-40bf-b400-8b74e753f431",
                "device_id": "sim-tomato",
                "zone": "tomato",
                "status": "applied",
                "duplicate": False,
                "reason": "mode_auto",
                "acked_at": "2026-12-23T08:00:00+00:00",
                "state": {"mode": "auto"},
            }),
        )
        self.assertEqual(ack.status, "applied")
        with self.assertRaises(ValidationError):
            validate_ack("nursery/v1/sim-aloe/ack", encode({
                "schema_version": 1,
                "command_id": "1313d73b-b921-40bf-b400-8b74e753f431",
                "device_id": "sim-tomato",
                "zone": "tomato",
                "status": "applied",
                "acked_at": "2026-12-23T08:00:00+00:00",
            }))

    def test_additive_telemetry_meta_and_ack_queue(self):
        payload = sample_payload(
            mode="auto",
            locked=False,
            rain=True,
            grow_light_on=True,
            grow_light_reason="daytime_low_light",
            faults=["no_flow"],
            soil_stuck=False,
            high_temp_warning=False,
            mq135_trend_warning=False,
            mq135_baseline=500.0,
            low_threshold=35.0,
            high_threshold=55.0,
            manual_remaining_seconds=0.0,
            recovery_summary={"suppressed_ticks": 3},
        )
        event = validate_telemetry(TOPIC, encode(payload))
        self.assertEqual(event.meta["faults"], ["no_flow"])
        self.assertEqual(event.meta["recovery_summary"], {"suppressed_ticks": 3})

        with self.assertRaises(ValidationError):
            validate_telemetry(TOPIC, encode(sample_payload(faults=["not_a_fault"])))

        ingestor = TelemetryIngestor(Settings(queue_maxsize=4), MagicMock())
        ack_res = ingestor.handle_raw_message(
            "nursery/v1/sim-tomato/ack",
            encode({
                "schema_version": 1,
                "command_id": "1313d73b-b921-40bf-b400-8b74e753f431",
                "device_id": "sim-tomato",
                "zone": "tomato",
                "status": "applied",
                "acked_at": "2026-12-23T08:00:00+00:00",
            }),
        )
        self.assertEqual(ack_res, "queued")
        self.assertEqual(ingestor.health_snapshot()["counters"]["acks_received"], 1)

    def test_idle_restore_cannot_reset_tomato(self):
        runner = DemoRunner(MagicMock(), MagicMock())
        status, started = runner.restore()
        self.assertFalse(started)
        self.assertEqual(status["status"], "idle")

    def test_slow_socket_keeps_close_signal(self):
        hub = WsHub(client_queue_size=1)
        client = hub.register(MagicMock())
        for i in range(4):
            hub._enqueue(client, {"id": i})
        self.assertIsNone(client.queue.get_nowait())
        self.assertTrue(client.queue.empty())

    def test_demo_runner_prevents_overlap(self):
        fake_db = MagicMock()
        fake_ingestor = MagicMock()
        fake_ingestor.health_snapshot.return_value = {"mqtt_connected": True}
        runner = DemoRunner(fake_db, fake_ingestor)
        runner._state["status"] = "running"
        status, started = runner.start()
        self.assertFalse(started)
        self.assertEqual(status["status"], "running")

    def test_irrigation_comparison_deterministic(self):
        a = compare_irrigation(ticks=288, flow_l_per_tick=0.25, schedule_period_ticks=12, schedule_run_ticks=2)
        b = compare_irrigation(ticks=288, flow_l_per_tick=0.25, schedule_period_ticks=12, schedule_run_ticks=2)
        self.assertEqual(a, b)
        self.assertEqual([x["zone"] for x in a], ["tomato", "aloe", "mint", "orchid"])
        for row in a:
            self.assertEqual(row["threshold"]["simulated_volume_l"], round(row["threshold"]["pump_runtime_ticks"] * 0.25, 2))
            self.assertEqual(row["fixed"]["simulated_volume_l"], round(row["fixed"]["pump_runtime_ticks"] * 0.25, 2))


class TestRetention(unittest.TestCase):
    def test_defaults_off_and_env_validation(self):
        with patch.dict("os.environ", {}, clear=True):
            cfg = Settings.from_env()
        self.assertFalse(cfg.retention_enabled)
        self.assertTrue(cfg.retention_dry_run)
        self.assertEqual(cfg.retention_max_age_days, 30)
        self.assertEqual(cfg.retention_batch_size, 1000)
        self.assertEqual(cfg.retention_max_batches_per_run, 10)
        self.assertEqual(cfg.retention_interval_seconds, 3600)

        with patch.dict("os.environ", {"RETENTION_ENABLED": "maybe"}, clear=True):
            with self.assertRaises(ValueError):
                Settings.from_env()
        with patch.dict("os.environ", {"RETENTION_MAX_AGE_DAYS": "0"}, clear=True):
            with self.assertRaises(ValueError):
                Settings.from_env()
        with self.assertRaises(ValueError):
            RetentionPolicy(max_age_days=3651)
        with self.assertRaises(ValueError):
            RetentionPolicy(batch_size=0)
        with self.assertRaises(ValueError):
            RetentionPolicy(max_batches_per_run=1001)

    def test_dry_run_never_executes_delete(self):
        conn = MagicMock()
        cur = MagicMock()
        conn.cursor.return_value.__enter__.return_value = cur
        oldest = datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc)
        newest = datetime(2026, 11, 20, 0, 0, tzinfo=timezone.utc)
        cur.fetchone.return_value = (12, oldest, newest)

        now = datetime(2026, 12, 24, 0, 0, tzinfo=timezone.utc)
        result = run_telemetry_retention(
            conn,
            RetentionPolicy(max_age_days=30, batch_size=5, max_batches_per_run=2, dry_run=True),
            now=now,
        )
        self.assertTrue(result.dry_run)
        self.assertEqual(result.eligible_before, 12)
        self.assertEqual(result.deleted_rows, 0)
        self.assertEqual(result.batches_executed, 0)
        self.assertEqual(result.remaining_eligible, 12)
        self.assertFalse(result.capped_by_max_batches)
        self.assertEqual(cur.execute.call_count, 1)
        self.assertNotIn("DELETE", cur.execute.call_args[0][0].upper())

    def test_execute_respects_batch_and_max_batches_cap(self):
        conn = MagicMock()
        cur = MagicMock()
        conn.cursor.return_value.__enter__.return_value = cur
        oldest = datetime(2026, 10, 1, 0, 0, tzinfo=timezone.utc)
        newest = datetime(2026, 11, 15, 0, 0, tzinfo=timezone.utc)
        cur.fetchone.side_effect = [(7, oldest, newest), (3,)]
        cur.rowcount = 2

        now = datetime(2026, 12, 24, 0, 0, tzinfo=timezone.utc)
        result = run_telemetry_retention(
            conn,
            RetentionPolicy(max_age_days=30, batch_size=2, max_batches_per_run=2, dry_run=False),
            now=now,
        )
        self.assertFalse(result.dry_run)
        self.assertEqual(result.eligible_before, 7)
        self.assertEqual(result.deleted_rows, 4)
        self.assertEqual(result.batches_executed, 2)
        self.assertEqual(result.remaining_eligible, 3)
        self.assertTrue(result.capped_by_max_batches)
        self.assertEqual(conn.commit.call_count, 4)  # stats + 2 batches + remaining count

    def test_retention_cli_defaults_to_dry_run(self):
        from retention import build_arg_parser
        args = build_arg_parser().parse_args([])
        self.assertFalse(args.execute)
        args_exec = build_arg_parser().parse_args(["--execute", "--max-age-days", "7", "--batch-size", "50", "--max-batches", "3"])
        self.assertTrue(args_exec.execute)
        self.assertEqual((args_exec.max_age_days, args_exec.batch_size, args_exec.max_batches), (7, 50, 3))

    def test_health_exposes_retention_disabled_by_default(self):
        ingestor = TelemetryIngestor(Settings(), MagicMock())
        snap = ingestor.health_snapshot()
        self.assertFalse(snap["retention"]["enabled"])
        self.assertTrue(snap["retention"]["dry_run"])
        self.assertEqual(snap["retention"]["max_age_days"], 30)
        self.assertIsNone(snap["retention"]["last_run"])


if __name__ == "__main__":
    unittest.main()
