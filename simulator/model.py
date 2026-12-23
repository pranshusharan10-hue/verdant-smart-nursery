"""Accelerated teaching model. All values and thresholds are illustrative."""
from dataclasses import dataclass
from math import sin, pi
from random import Random
from datetime import datetime, timezone

PROFILES = [
    # zone, dry threshold, wet threshold, initial soil moisture
    ("tomato", 35, 55, 29),
    ("aloe", 15, 32, 23),
    ("mint", 48, 69, 57),
    ("orchid", 38, 60, 45),
]


@dataclass
class Zone:
    name: str
    low: float
    high: float
    soil: float
    pump: bool = False
    run_ticks: int = 0
    locked: bool = False
    max_ticks: int = 8

    def decide(self, measured):
        """Local interlock. A timeout requires explicit recovery."""
        if self.locked:
            self.pump = False
            return "timeout_lock"
        if measured is None or not 0 <= measured <= 100:
            self.pump = False
            self.run_ticks = 0
            return "invalid_soil"
        if self.pump and self.run_ticks >= self.max_ticks:
            self.pump = False
            self.locked = True
            return "timeout_lock"
        if measured >= self.high:
            self.pump = False
        elif measured <= self.low:
            self.pump = True
        self.run_ticks = self.run_ticks + 1 if self.pump else 0
        return "watering" if self.pump else "idle"

    def tick(self, seq, boot_id, *, fault="", rain=False, timestamp=None):
        # A tick advances the weather by 10 simulated minutes. The actuator
        # timeout uses ticks, independent of the published wall-clock time.
        rng = Random(f"{self.name}/{seq}")
        hour = (7 + seq / 6) % 24
        sun = max(0, sin(pi * (hour - 6) / 12))
        temp = 20 + 13 * sun + rng.uniform(-0.5, 0.5) - 2 * rain
        humidity = 78 - 35 * sun + 12 * rain + rng.uniform(-2, 2)
        evaporation = 0.12 + 0.025 * (temp - 17)
        water = 5.1 if self.pump and fault != "no_flow" else 0
        self.soil = max(0, min(100, self.soil + water + 3 * rain - evaporation))
        reading = None if fault == "invalid" else round(self.soil, 2)
        reason = self.decide(reading)
        return dict(
            schema_version=1, device_id="sim-" + self.name, zone=self.name,
            boot_id=boot_id, seq=seq, source="simulated",
            timestamp=timestamp or datetime.now(timezone.utc).isoformat(),
            temperature_c=round(temp, 2), humidity_percent=round(humidity, 2),
            ldr_raw=round(3900 * sun * (0.45 if rain else 1)),
            mq135_raw=rng.randint(480, 530), pir_state=rng.random() < 0.035,
            soil_percent=reading, pump_on=self.pump, reason=reason,
        )


def zones():
    return [Zone(*row) for row in PROFILES]


if __name__ == "__main__":
    # Intentional fault. The virtual pump receives power but delivers no water.
    zone = zones()[0]
    for n in range(1, 13):
        row = zone.tick(n, "preview", fault="no_flow")
        network = "offline" if 2 <= n <= 10 else "online"
        print(f"{n:2}  {network:7}  soil={row['soil_percent']:5.2f}%  "
              f"pump={str(row['pump_on']):5}  {row['reason']}")
    print("Offline preview only. Network labels describe the scenario. No MQTT connection.")
