"""Accelerated teaching model. All values and thresholds are illustrative."""
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from math import isfinite, pi, sin
import os
from random import Random
from uuid import UUID

PROFILES = [
    # zone, dry threshold, wet threshold, initial soil moisture
    ("tomato", 35, 55, 29),
    ("aloe", 15, 32, 23),
    ("mint", 48, 69, 57),
    ("orchid", 38, 60, 45),
]

VALID_FAULTS = frozenset({"invalid_soil", "stuck_soil", "no_flow", "high_temp", "motion", "mq135_trend"})
VALID_MODES = frozenset({"auto", "off", "manual"})
MAX_MANUAL_SECONDS = 16
MAX_BLACKOUT_SECONDS = 60
DAY_START_HOUR = 6.0
DAY_END_HOUR = 20.0
GROW_LIGHT_LDR_ON = 1800
HIGH_TEMP_ON_C = 30.0
HIGH_TEMP_OFF_C = 29.0
MQ135_TREND_ON = float(os.getenv("MQ135_TREND_ON", "25.0"))
MQ135_TREND_OFF = float(os.getenv("MQ135_TREND_OFF", "15.0"))
MQ135_ACTIVATE_TICKS = max(1, int(os.getenv("MQ135_ACTIVATE_TICKS", "3")))
MQ135_CLEAR_TICKS = max(1, int(os.getenv("MQ135_CLEAR_TICKS", "3")))
MQ135_WINDOW_SIZE = max(3, int(os.getenv("MQ135_WINDOW_SIZE", "12")))
STUCK_TICKS_THRESHOLD = 4
MAX_CMD_CACHE = 512


def _parse_utc(value: str) -> datetime | None:
    if type(value) is not str or ("T" not in value and "t" not in value):
        return None
    try:
        dt = datetime.fromisoformat(value)
    except ValueError:
        return None
    if dt.tzinfo is None or dt.utcoffset() != timedelta(0):
        return None
    return dt.astimezone(timezone.utc)


def _is_canonical_uuid(value: object) -> bool:
    if type(value) is not str:
        return False
    try:
        return str(UUID(value)) == value.lower()
    except ValueError:
        return False


def _is_finite_num(value: object) -> bool:
    return type(value) in (int, float) and isfinite(value)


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
    max_pump_seconds: float = 16.0
    mode: str = "auto"
    rain: bool = False
    faults: set[str] = field(default_factory=set)
    grow_light_on: bool = False
    grow_light_reason: str = "night_off"
    high_temp_warning: bool = False
    mq135_trend_warning: bool = False
    mq135_on_delta: float = MQ135_TREND_ON
    mq135_off_delta: float = MQ135_TREND_OFF
    mq135_activate_ticks: int = MQ135_ACTIVATE_TICKS
    mq135_clear_ticks: int = MQ135_CLEAR_TICKS
    _pump_started_mono: float | None = None
    _manual_deadline_mono: float | None = None
    _stuck_value: float | None = None
    _last_reading: float | None = None
    _stuck_ticks: int = 0
    _mq135_window: deque[int] = field(default_factory=lambda: deque(maxlen=MQ135_WINDOW_SIZE))
    _mq135_above_ticks: int = 0
    _mq135_below_ticks: int = 0
    _blackout_until_mono: float | None = None
    _blackout_started_at: str | None = None
    _blackout_suppressed_ticks: int = 0
    _blackout_suppressed_commands: int = 0
    _blackout_decisions: list[str] = field(default_factory=list)
    _blackout_cutoff_at: str | None = None
    _blackout_cutoff_reason: str | None = None
    _blackout_cutoff_elapsed_s: float | None = None
    _last_cutoff_at: str | None = None
    _last_cutoff_reason: str | None = None
    _last_cutoff_elapsed_s: float | None = None
    _pending_recovery: dict[str, object] | None = None
    _cmd_cache: OrderedDict[str, dict[str, object]] = field(default_factory=OrderedDict)

    @property
    def device_id(self) -> str:
        return "sim-" + self.name

    def is_blacked_out(self, now_mono: float | None) -> bool:
        return (
            now_mono is not None
            and self._blackout_until_mono is not None
            and now_mono < self._blackout_until_mono
        )

    def _clear_pump_timers(self) -> None:
        self._pump_started_mono = None
        self._manual_deadline_mono = None
        if self.mode == "manual":
            self.mode = "auto"

    def _check_pump_deadline(self, now_mono: float | None) -> bool:
        if not self.pump or now_mono is None:
            return False
        if self._pump_started_mono is None:
            self._pump_started_mono = now_mono
            return False
        return (now_mono - self._pump_started_mono) >= self.max_pump_seconds

    def decide(self, measured, *, now_mono: float | None = None):
        """Local interlock. A timeout requires explicit recovery."""
        if self.locked:
            self.pump = False
            self._clear_pump_timers()
            return "timeout_lock"
        if measured is None or not 0 <= measured <= 100:
            self.pump = False
            self.run_ticks = 0
            self._clear_pump_timers()
            return "invalid_soil"
        if self.pump and (self.run_ticks >= self.max_ticks or self._check_pump_deadline(now_mono)):
            self.pump = False
            self.locked = True
            self._clear_pump_timers()
            return "timeout_lock"
        if self.mode == "off":
            self.pump = False
            self.run_ticks = 0
            self._pump_started_mono = None
            return "manual_off"
        if self.mode == "manual":
            if (
                self._manual_deadline_mono is not None
                and now_mono is not None
                and now_mono >= self._manual_deadline_mono
            ):
                self.pump = False
                self.run_ticks = 0
                self._clear_pump_timers()
                return "idle"
            self.pump = True
            if now_mono is not None and self._pump_started_mono is None:
                self._pump_started_mono = now_mono
            self.run_ticks += 1
            return "manual_watering"
        if measured >= self.high:
            self.pump = False
        elif measured <= self.low:
            self.pump = True
        if self.pump:
            if now_mono is not None and self._pump_started_mono is None:
                self._pump_started_mono = now_mono
            self.run_ticks += 1
            return "watering"
        self.run_ticks = 0
        self._pump_started_mono = None
        return "idle"

    def _active_fault_set(self, fault: str) -> set[str]:
        active = set(self.faults)
        if fault == "invalid":
            active.add("invalid_soil")
        elif fault in VALID_FAULTS:
            active.add(fault)
        return active

    def _measure_soil(self, active_faults: set[str]) -> tuple[float | None, bool]:
        if "invalid_soil" in active_faults:
            self._last_reading = None
            self._stuck_ticks = 0
            return None, False
        actual = round(self.soil, 2)
        if "stuck_soil" in active_faults:
            if self._stuck_value is None:
                self._stuck_value = actual
            reading = self._stuck_value
        else:
            self._stuck_value = None
            reading = actual
        if (
            self._last_reading is not None
            and reading == self._last_reading
            and 0 < reading < 100
        ):
            self._stuck_ticks += 1
        else:
            self._stuck_ticks = 1
        self._last_reading = reading
        return reading, self._stuck_ticks >= STUCK_TICKS_THRESHOLD

    def _update_light(self, hour: float, ldr_raw: int) -> None:
        if DAY_START_HOUR <= hour < DAY_END_HOUR:
            if ldr_raw < GROW_LIGHT_LDR_ON:
                self.grow_light_on = True
                self.grow_light_reason = "daytime_low_light"
            else:
                self.grow_light_on = False
                self.grow_light_reason = "daytime_bright"
        else:
            self.grow_light_on = False
            self.grow_light_reason = "night_off"

    def _update_warnings(self, temp: float, mq135_raw: int) -> float:
        if temp >= HIGH_TEMP_ON_C:
            self.high_temp_warning = True
        elif temp < HIGH_TEMP_OFF_C:
            self.high_temp_warning = False

        if self._mq135_window:
            baseline = sum(self._mq135_window) / len(self._mq135_window)
        else:
            baseline = float(mq135_raw)
        delta = mq135_raw - baseline
        if len(self._mq135_window) < 3:
            self._mq135_window.append(mq135_raw)
        elif not self.mq135_trend_warning:
            if delta >= self.mq135_on_delta:
                self._mq135_above_ticks += 1
                self._mq135_below_ticks = 0
                # Freeze baseline on candidate abnormal readings so sustained spikes cannot mask themselves.
                if self._mq135_above_ticks >= self.mq135_activate_ticks:
                    self.mq135_trend_warning = True
                    self._mq135_above_ticks = 0
            else:
                self._mq135_above_ticks = 0
                self._mq135_window.append(mq135_raw)
        else:
            # Keep baseline frozen while warning is active until recovery persists.
            if delta <= self.mq135_off_delta:
                self._mq135_below_ticks += 1
                if self._mq135_below_ticks >= self.mq135_clear_ticks:
                    self.mq135_trend_warning = False
                    self._mq135_below_ticks = 0
            else:
                self._mq135_below_ticks = 0
        return round(baseline, 2)

    def _update_blackout(self, now_mono: float | None, now_iso: str, reason: str) -> dict[str, object] | None:
        if self._blackout_until_mono is not None and now_mono is not None:
            if now_mono < self._blackout_until_mono:
                self._blackout_suppressed_ticks += 1
                if len(self._blackout_decisions) < 10 and (
                    not self._blackout_decisions or self._blackout_decisions[-1] != reason
                ):
                    self._blackout_decisions.append(reason)
                return None
            self._pending_recovery = {
                "blackout_started_at": self._blackout_started_at,
                "blackout_ended_at": now_iso,
                "suppressed_ticks": self._blackout_suppressed_ticks,
                "suppressed_commands": self._blackout_suppressed_commands,
                "decisions": list(self._blackout_decisions),
                "locked": self.locked,
                "reason": reason,
                "local_cutoff_at": self._blackout_cutoff_at,
                "local_cutoff_reason": self._blackout_cutoff_reason,
                "local_cutoff_elapsed_seconds": self._blackout_cutoff_elapsed_s,
            }
            self._blackout_until_mono = None
            self._blackout_started_at = None
            self._blackout_suppressed_ticks = 0
            self._blackout_suppressed_commands = 0
            self._blackout_decisions = []
            self._blackout_cutoff_at = None
            self._blackout_cutoff_reason = None
            self._blackout_cutoff_elapsed_s = None
        summary = self._pending_recovery
        self._pending_recovery = None
        return summary

    def tick(self, seq, boot_id, *, fault="", rain=False, timestamp=None, now_mono=None):
        # A tick advances the weather by 10 simulated minutes. The actuator
        # timeout uses ticks plus an optional monotonic hard deadline.
        active_faults = self._active_fault_set(fault)
        effective_rain = bool(rain or self.rain)
        rng = Random(f"{self.name}/{seq}")
        hour = (7 + seq / 6) % 24
        sun = max(0, sin(pi * (hour - 6) / 12))
        temp = 20 + 13 * sun + rng.uniform(-0.5, 0.5) - 2 * effective_rain
        humidity = 78 - 35 * sun + 12 * effective_rain + rng.uniform(-2, 2)
        evaporation = 0.12 + 0.025 * (temp - 17)
        water = 5.1 if self.pump and "no_flow" not in active_faults else 0
        self.soil = max(0, min(100, self.soil + water + 3 * effective_rain - evaporation))
        reading, soil_stuck = self._measure_soil(active_faults)
        was_pump_on = self.pump
        pump_started_before = self._pump_started_mono
        reason = self.decide(reading, now_mono=now_mono)
        ts = timestamp or datetime.now(timezone.utc).isoformat()
        if was_pump_on and not self.pump and reason == "timeout_lock":
            self._last_cutoff_at = ts
            self._last_cutoff_reason = reason
            if now_mono is not None and pump_started_before is not None:
                self._last_cutoff_elapsed_s = round(max(0.0, now_mono - pump_started_before), 2)
            else:
                self._last_cutoff_elapsed_s = None
            if self._blackout_until_mono is not None:
                self._blackout_cutoff_at = ts
                self._blackout_cutoff_reason = reason
                self._blackout_cutoff_elapsed_s = self._last_cutoff_elapsed_s
        ldr_raw = round(3900 * sun * (0.45 if effective_rain else 1))
        mq135_raw = rng.randint(480, 530)
        # Lab overrides affect reported sensor inputs, not the underlying weather.
        # Let a newly started sensor establish its normal baseline first.
        if "mq135_trend" in active_faults and len(self._mq135_window) >= 3:
            mq135_raw = 650
        temp_rounded = 38.0 if "high_temp" in active_faults else round(temp, 2)
        self._update_light(hour, ldr_raw)
        mq135_baseline = self._update_warnings(temp_rounded, mq135_raw)
        recovery_summary = self._update_blackout(now_mono, ts, reason)
        manual_rem = 0.0
        if self.mode == "manual" and self._manual_deadline_mono is not None and now_mono is not None:
            manual_rem = round(max(0.0, self._manual_deadline_mono - now_mono), 2)
        return dict(
            schema_version=1,
            device_id=self.device_id,
            zone=self.name,
            boot_id=boot_id,
            seq=seq,
            source="simulated",
            timestamp=ts,
            temperature_c=temp_rounded,
            humidity_percent=round(humidity, 2),
            ldr_raw=ldr_raw,
            mq135_raw=mq135_raw,
            pir_state="motion" in active_faults or rng.random() < 0.035,
            soil_percent=reading,
            pump_on=self.pump,
            reason=reason,
            mode=self.mode,
            locked=self.locked,
            rain=effective_rain,
            grow_light_on=self.grow_light_on,
            grow_light_reason=self.grow_light_reason,
            faults=sorted(active_faults),
            soil_stuck=soil_stuck,
            high_temp_warning=self.high_temp_warning,
            mq135_trend_warning=self.mq135_trend_warning,
            mq135_baseline=mq135_baseline,
            low_threshold=round(float(self.low), 2),
            high_threshold=round(float(self.high), 2),
            manual_remaining_seconds=manual_rem,
            recovery_summary=recovery_summary,
        )

    def _state_snapshot(self) -> dict[str, object]:
        return {
            "mode": self.mode,
            "pump_on": self.pump,
            "locked": self.locked,
            "rain": self.rain,
            "faults": sorted(self.faults),
            "low_threshold": round(float(self.low), 2),
            "high_threshold": round(float(self.high), 2),
            "blackout": self._blackout_until_mono is not None,
        }

    def _cache_ack(self, command_id: str, ack: dict[str, object]) -> dict[str, object]:
        self._cmd_cache[command_id] = dict(ack)
        if len(self._cmd_cache) > MAX_CMD_CACHE:
            self._cmd_cache.popitem(last=False)
        return dict(ack)

    def handle_command(
        self,
        cmd: dict[str, object],
        *,
        now_utc: datetime | None = None,
        now_mono: float = 0.0,
    ) -> dict[str, object] | None:
        """Apply a validated command. Returns None during blackout suppression."""
        now = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc)
        if self.is_blacked_out(now_mono):
            self._blackout_suppressed_commands += 1
            return None

        cmd_id = cmd.get("command_id")
        if not _is_canonical_uuid(cmd_id):
            return None
        cmd_id_norm = str(UUID(str(cmd_id)))

        if cmd_id_norm in self._cmd_cache:
            cached = dict(self._cmd_cache[cmd_id_norm])
            cached["duplicate"] = True
            return cached

        def make_ack(status: str, reason: str | None = None) -> dict[str, object]:
            return self._cache_ack(
                cmd_id_norm,
                {
                    "schema_version": 1,
                    "command_id": cmd_id_norm,
                    "device_id": self.device_id,
                    "zone": self.name,
                    "status": status,
                    "duplicate": False,
                    "reason": reason,
                    "acked_at": now.isoformat(),
                    "state": self._state_snapshot(),
                },
            )

        if cmd.get("schema_version") != 1 or cmd.get("device_id") != self.device_id or cmd.get("zone") != self.name:
            return make_ack("rejected", "target_mismatch")

        expires_at = _parse_utc(str(cmd.get("expires_at", "")))
        if expires_at is None:
            return make_ack("rejected", "invalid_expiry")
        if expires_at <= now:
            return make_ack("expired", "command_expired")

        action = cmd.get("action")
        params = cmd.get("params")
        if type(params) is not dict:
            return make_ack("rejected", "invalid_params")

        if action == "auto":
            self.mode = "auto"
            self._manual_deadline_mono = None
            return make_ack("applied", "mode_auto")

        if action == "off":
            self.mode = "off"
            self.pump = False
            self.run_ticks = 0
            self._pump_started_mono = None
            self._manual_deadline_mono = None
            return make_ack("applied", "mode_off")

        if action == "manual_water":
            duration = params.get("duration_seconds")
            if type(duration) is not int or not 1 <= duration <= MAX_MANUAL_SECONDS:
                return make_ack("rejected", "invalid_duration")
            if self.locked:
                return make_ack("rejected", "timeout_lock")
            if "invalid_soil" in self.faults:
                return make_ack("rejected", "invalid_soil")
            self.mode = "manual"
            self.pump = True
            if self._pump_started_mono is None:
                self._pump_started_mono = now_mono
            hard_cap = self._pump_started_mono + self.max_pump_seconds
            self._manual_deadline_mono = min(now_mono + float(duration), hard_cap)
            return make_ack("applied", "manual_watering_started")

        if action == "set_thresholds":
            low = params.get("low")
            high = params.get("high")
            if not _is_finite_num(low) or not _is_finite_num(high):
                return make_ack("rejected", "invalid_thresholds")
            low_f, high_f = float(low), float(high)
            if not (0.0 <= low_f < high_f <= 100.0) or round(low_f, 2) >= round(high_f, 2):
                return make_ack("rejected", "invalid_thresholds")
            self.low = round(low_f, 2)
            self.high = round(high_f, 2)
            return make_ack("applied", "thresholds_updated")

        if action == "set_rain":
            enabled = params.get("enabled")
            if type(enabled) is not bool:
                return make_ack("rejected", "invalid_rain")
            self.rain = enabled
            return make_ack("applied", "rain_on" if enabled else "rain_off")

        if action == "set_fault":
            fault_name = params.get("fault")
            if fault_name == "none":
                self.faults.clear()
                self._stuck_value = None
                return make_ack("applied", "faults_cleared")
            enabled = params.get("enabled")
            if not isinstance(fault_name, str) or fault_name not in VALID_FAULTS or type(enabled) is not bool:
                return make_ack("rejected", "invalid_fault")
            if enabled:
                self.faults.add(fault_name)
                if fault_name == "invalid_soil":
                    self.pump = False
                    self.run_ticks = 0
                    self._clear_pump_timers()
            else:
                self.faults.discard(fault_name)
                if fault_name == "stuck_soil":
                    self._stuck_value = None
            return make_ack("applied", f"{fault_name}_{'on' if enabled else 'off'}")

        if action == "blackout":
            duration = params.get("duration_seconds")
            if type(duration) is not int or not 1 <= duration <= MAX_BLACKOUT_SECONDS:
                return make_ack("rejected", "invalid_duration")
            self._blackout_started_at = now.isoformat()
            self._blackout_until_mono = now_mono + float(duration)
            self._blackout_suppressed_ticks = 0
            self._blackout_suppressed_commands = 0
            self._blackout_decisions = []
            self._blackout_cutoff_at = None
            self._blackout_cutoff_reason = None
            self._blackout_cutoff_elapsed_s = None
            return make_ack("applied", "blackout_started")

        if action == "set_soil":
            soil_val = params.get("soil_percent")
            if not _is_finite_num(soil_val):
                return make_ack("rejected", "invalid_soil_percent")
            soil_f = float(soil_val)
            if not 0.0 <= soil_f <= 100.0:
                return make_ack("rejected", "invalid_soil_percent")
            self.soil = round(soil_f, 2)
            self._stuck_value = None
            self._stuck_ticks = 0
            return make_ack("applied", "soil_updated")

        if action == "reset":
            clear_faults = params.get("clear_faults", False)
            if type(clear_faults) is not bool:
                return make_ack("rejected", "invalid_params")
            self.locked = False
            self.pump = False
            self.run_ticks = 0
            self._pump_started_mono = None
            self._manual_deadline_mono = None
            self._last_cutoff_at = None
            self._last_cutoff_reason = None
            self._last_cutoff_elapsed_s = None
            if self.mode == "manual":
                self.mode = "auto"
            if clear_faults:
                self.faults.clear()
                self._stuck_value = None
            return make_ack("applied", "reset_complete")

        return make_ack("rejected", "unknown_action")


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
