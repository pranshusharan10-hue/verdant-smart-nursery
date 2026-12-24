import unittest
import json
from model import zones


class TestModel(unittest.TestCase):
    def test_lab_sensor_inputs_preserve_trend_rules(self):
        z = zones()[0]
        z.faults.update(["motion", "high_temp", "mq135_trend"])
        rows = [z.tick(i, "lab") for i in range(6)]
        self.assertTrue(all(r["pir_state"] and r["high_temp_warning"] for r in rows))
        self.assertFalse(rows[4]["mq135_trend_warning"])
        self.assertTrue(rows[5]["mq135_trend_warning"])
        z.faults.clear()
        row = z.tick(6, "lab")
        self.assertLess(row["temperature_c"], 38)
        self.assertLess(row["mq135_raw"], 650)

    def test_hysteresis(self):
        z = zones()[0]
        self.assertEqual([z.decide(x) for x in (44, 35, 44, 55, 44)],
                         ["idle", "watering", "watering", "idle", "idle"])

    def test_invalid_stops(self):
        for bad in (None, -1, 101, float("nan")):
            z = zones()[0]
            z.decide(21)
            self.assertEqual(z.decide(bad), "invalid_soil")
            self.assertFalse(z.pump)

    def test_timeout_stays_off(self):
        z = zones()[0]
        rows = [z.tick(i, "test", fault="no_flow") for i in range(12)]
        self.assertEqual([r["pump_on"] for r in rows], [True]*8 + [False]*4)
        self.assertEqual(rows[8]["reason"], "timeout_lock")

    def test_normal_watering_reaches_threshold(self):
        z = zones()[0]
        for i in range(8):
            z.tick(i, "test")
        self.assertFalse(z.pump)
        self.assertFalse(z.locked)
        self.assertGreaterEqual(z.soil, z.high)

    def test_two_days(self):
        for z in zones():
            for i in range(288):
                r = z.tick(i, "test")
                self.assertTrue(0 <= r["humidity_percent"] <= 100)
                self.assertTrue(0 <= r["soil_percent"] <= 100)
                self.assertFalse(z.locked)
                json.dumps(r, allow_nan=False)

    def test_replay(self):
        a, b = zones()[1], zones()[1]
        for i in range(20):
            self.assertEqual(a.tick(i, "id", timestamp="fixed"),
                             b.tick(i, "id", timestamp="fixed"))

    def test_rain(self):
        a, b = zones()[1], zones()[1]
        self.assertGreater(a.tick(1, "id", rain=True)["soil_percent"],
                           b.tick(1, "id")["soil_percent"])

    def test_commands_and_dedupe(self):
        z = zones()[0]
        cmd_id = "11111111-1111-4111-8111-111111111111"
        base = dict(
            schema_version=1,
            command_id=cmd_id,
            device_id="sim-tomato",
            zone="tomato",
            issued_at="2026-12-23T10:00:00+00:00",
            expires_at="2026-12-23T10:00:30+00:00",
        )
        from datetime import datetime, timezone
        now = datetime(2026, 12, 23, 10, 0, 5, tzinfo=timezone.utc)
        ack1 = z.handle_command({**base, "action": "set_thresholds", "params": {"low": 20, "high": 60}}, now_utc=now, now_mono=1.0)
        self.assertEqual(ack1["status"], "applied")
        self.assertFalse(ack1["duplicate"])
        self.assertEqual((z.low, z.high), (20.0, 60.0))

        ack2 = z.handle_command({**base, "action": "set_thresholds", "params": {"low": 10, "high": 90}}, now_utc=now, now_mono=2.0)
        self.assertTrue(ack2["duplicate"])
        self.assertEqual((z.low, z.high), (20.0, 60.0))

        bad = z.handle_command(
            {**base, "command_id": "22222222-2222-4222-8222-222222222222", "action": "set_thresholds", "params": {"low": 70, "high": 50}},
            now_utc=now,
            now_mono=2.0,
        )
        self.assertEqual(bad["status"], "rejected")
        collapsed = z.handle_command(
            {**base, "command_id": "77777777-7777-4777-8777-777777777777",
             "action": "set_thresholds", "params": {"low": 35.001, "high": 35.002}},
            now_utc=now, now_mono=2.0,
        )
        self.assertEqual(collapsed["status"], "rejected")
        self.assertEqual((z.low, z.high), (20, 60))

        expired = z.handle_command(
            {**base, "command_id": "33333333-3333-4333-8333-333333333333", "expires_at": "2026-12-23T10:00:01+00:00", "action": "off", "params": {}},
            now_utc=now,
            now_mono=2.0,
        )
        self.assertEqual(expired["status"], "expired")

    def test_manual_water_deadline_and_interlocks(self):
        from datetime import datetime, timezone
        now = datetime(2026, 12, 23, 10, 0, 5, tzinfo=timezone.utc)
        z = zones()[2]  # mint (moist, won't auto-water)
        cmd = dict(
            schema_version=1,
            command_id="44444444-4444-4444-8444-444444444444",
            device_id="sim-mint",
            zone="mint",
            action="manual_water",
            params={"duration_seconds": 16},
            expires_at="2026-12-23T10:00:30+00:00",
        )
        ack = z.handle_command(cmd, now_utc=now, now_mono=10.0)
        self.assertEqual(ack["status"], "applied")
        self.assertTrue(z.pump)
        # Repeated manual_water must not extend monotonic hard deadline.
        z.handle_command({**cmd, "command_id": "55555555-5555-4555-8555-555555555555"}, now_utc=now, now_mono=20.0)
        row = z.tick(1, "boot", now_mono=26.5)
        self.assertTrue(row["locked"])
        self.assertFalse(row["pump_on"])
        self.assertEqual(row["reason"], "timeout_lock")

        # Cannot bypass lockout with manual_water.
        blocked = z.handle_command({**cmd, "command_id": "66666666-6666-4666-8666-666666666666"}, now_utc=now, now_mono=27.0)
        self.assertEqual(blocked["status"], "rejected")
        self.assertEqual(blocked["reason"], "timeout_lock")

        # Explicit reset clears lockout; invalid_soil still prevents watering.
        z.handle_command({**cmd, "command_id": "77777777-7777-4777-8777-777777777777", "action": "reset", "params": {}}, now_utc=now, now_mono=28.0)
        self.assertFalse(z.locked)
        z.handle_command({**cmd, "command_id": "88888888-8888-4888-8888-888888888888", "action": "set_fault", "params": {"fault": "invalid_soil", "enabled": True}}, now_utc=now, now_mono=29.0)
        blocked_soil = z.handle_command({**cmd, "command_id": "99999999-9999-4999-8999-999999999999"}, now_utc=now, now_mono=30.0)
        self.assertEqual(blocked_soil["status"], "rejected")
        self.assertEqual(blocked_soil["reason"], "invalid_soil")

    def test_stuck_soil_and_blackout_lockout_recovery(self):
        from datetime import datetime, timezone
        now = datetime(2026, 12, 23, 10, 0, 0, tzinfo=timezone.utc)
        z = zones()[0]
        base = dict(schema_version=1, device_id="sim-tomato", zone="tomato", expires_at="2026-12-23T10:01:00+00:00")
        z.handle_command({**base, "command_id": "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa", "action": "set_fault", "params": {"fault": "stuck_soil", "enabled": True}}, now_utc=now, now_mono=0.0)
        rows = [z.tick(i, "b", now_mono=float(i * 2)) for i in range(1, 6)]
        self.assertTrue(rows[-1]["soil_stuck"])
        self.assertEqual(len({r["soil_percent"] for r in rows}), 1)

        # No-flow lockout during blackout survives recovery and emits summary.
        z2 = zones()[0]
        z2.handle_command({**base, "command_id": "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb", "action": "set_fault", "params": {"fault": "no_flow", "enabled": True}}, now_utc=now, now_mono=0.0)
        z2.handle_command({**base, "command_id": "cccccccc-cccc-4ccc-8ccc-cccccccccccc", "action": "blackout", "params": {"duration_seconds": 18}}, now_utc=now, now_mono=0.0)
        suppressed = z2.handle_command({**base, "command_id": "dddddddd-dddd-4ddd-8ddd-dddddddddddd", "action": "off", "params": {}}, now_utc=now, now_mono=2.0)
        self.assertIsNone(suppressed)
        for i in range(1, 9):
            z2.tick(i, "b", now_mono=float(i * 2))
        recovered = z2.tick(9, "b", now_mono=18.0)
        self.assertTrue(recovered["locked"])
        self.assertEqual(recovered["reason"], "timeout_lock")
        self.assertIsNotNone(recovered["recovery_summary"])
        self.assertEqual(recovered["recovery_summary"]["suppressed_commands"], 1)
        self.assertGreater(recovered["recovery_summary"]["suppressed_ticks"], 0)
        self.assertTrue(recovered["recovery_summary"]["locked"])
        self.assertIsNotNone(recovered["recovery_summary"]["local_cutoff_at"])
        self.assertEqual(recovered["recovery_summary"]["local_cutoff_reason"], "timeout_lock")
        self.assertIsNotNone(recovered["recovery_summary"]["local_cutoff_elapsed_seconds"])
        after = z2.tick(10, "b", now_mono=20.0)
        self.assertIsNone(after["recovery_summary"])

    def test_set_soil_and_combined_faults(self):
        from datetime import datetime, timezone
        now = datetime(2026, 12, 23, 10, 0, 0, tzinfo=timezone.utc)
        z = zones()[0]
        base = dict(schema_version=1, device_id="sim-tomato", zone="tomato", expires_at="2026-12-23T10:01:00+00:00")
        bad = z.handle_command({**base, "command_id": "eeeeeeee-eeee-4eee-8eee-eeeeeeeeeeee", "action": "set_soil", "params": {"soil_percent": 105}}, now_utc=now, now_mono=0.0)
        self.assertEqual(bad["status"], "rejected")
        ok = z.handle_command({**base, "command_id": "ffffffff-ffff-4fff-8fff-ffffffffffff", "action": "set_soil", "params": {"soil_percent": 29.0}}, now_utc=now, now_mono=0.0)
        self.assertEqual(ok["status"], "applied")
        self.assertEqual(z.soil, 29.0)
        # Combined stuck_soil + invalid_soil must still halt pump (invalid_soil wins)
        z.handle_command({**base, "command_id": "12121212-1212-4212-8212-121212121212", "action": "set_fault", "params": {"fault": "stuck_soil", "enabled": True}}, now_utc=now, now_mono=1.0)
        z.handle_command({**base, "command_id": "13131313-1313-4313-8313-131313131313", "action": "set_fault", "params": {"fault": "invalid_soil", "enabled": True}}, now_utc=now, now_mono=1.0)
        row = z.tick(1, "b", now_mono=2.0)
        self.assertIsNone(row["soil_percent"])
        self.assertFalse(row["pump_on"])
        self.assertEqual(row["reason"], "invalid_soil")

    def test_grow_light_and_warnings(self):
        z = zones()[0]
        rows = [z.tick(i, "b") for i in range(1, 145)]
        self.assertTrue(any(r["grow_light_on"] for r in rows))
        self.assertTrue(any(r["grow_light_reason"] == "night_off" for r in rows))
        self.assertTrue(any(r["high_temp_warning"] for r in rows))

    def test_mq135_noise_does_not_flap(self):
        z = zones()[0]
        for raw in (500, 502, 498, 500):
            z._update_warnings(22.0, raw)
        # Isolated 1-tick and 2-tick spikes must not activate
        z._update_warnings(22.0, 530)
        self.assertFalse(z.mq135_trend_warning)
        z._update_warnings(22.0, 500)
        z._update_warnings(22.0, 530)
        z._update_warnings(22.0, 530)
        self.assertFalse(z.mq135_trend_warning)
        z._update_warnings(22.0, 500)
        self.assertFalse(z.mq135_trend_warning)

        # Deterministic normal simulation noise across 4 zones x 3600 ticks:
        # no short (<=4.5s) warning/clear cycles and greatly reduced opens vs prior 700.
        opens = 0
        short_cycles = 0
        for sim in zones():
            prev = False
            open_t = None
            for i in range(1, 3601):
                cur = sim.tick(i, "noise")["mq135_trend_warning"]
                if cur and not prev:
                    opens += 1
                    open_t = i
                elif not cur and prev and open_t is not None:
                    if (i - open_t) * 2 <= 4.5:
                        short_cycles += 1
                prev = cur
        self.assertEqual(short_cycles, 0)
        self.assertLessEqual(opens, 25)

    def test_mq135_sustained_anomaly_and_recovery(self):
        z = zones()[0]
        for raw in (500, 500, 500, 500):
            z._update_warnings(22.0, raw)
        # Exactly 3 consecutive readings >= baseline+25 (525) activate
        z._update_warnings(22.0, 525)
        self.assertFalse(z.mq135_trend_warning)
        z._update_warnings(22.0, 525)
        self.assertFalse(z.mq135_trend_warning)
        baseline = z._update_warnings(22.0, 525)
        self.assertTrue(z.mq135_trend_warning)
        self.assertEqual(baseline, 500.0)

        # Baseline must not adapt upward to mask sustained +35 anomaly
        for _ in range(20):
            baseline = z._update_warnings(22.0, 535)
            self.assertTrue(z.mq135_trend_warning)
            self.assertEqual(baseline, 500.0)

        # Hysteresis band (516..524) and brief dips must not clear warning
        z._update_warnings(22.0, 518)
        self.assertTrue(z.mq135_trend_warning)
        z._update_warnings(22.0, 515)
        z._update_warnings(22.0, 515)
        self.assertTrue(z.mq135_trend_warning)
        z._update_warnings(22.0, 520)  # breaks consecutive clear streak
        self.assertTrue(z.mq135_trend_warning)

        # 3 consecutive readings <= baseline+15 (515) clear warning
        z._update_warnings(22.0, 515)
        self.assertTrue(z.mq135_trend_warning)
        z._update_warnings(22.0, 514)
        self.assertTrue(z.mq135_trend_warning)
        z._update_warnings(22.0, 510)
        self.assertFalse(z.mq135_trend_warning)


if __name__ == "__main__":
    unittest.main()
