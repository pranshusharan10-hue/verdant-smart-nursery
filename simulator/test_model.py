import unittest
import json
from model import zones


class TestModel(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
