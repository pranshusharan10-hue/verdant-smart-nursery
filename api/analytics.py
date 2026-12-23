"""Deterministic same-weather irrigation comparison and simulated DB usage analytics."""
from math import pi, sin
from random import Random

import psycopg

from db import Database

# Mirrors simulator/model.py PROFILES verbatim so comparisons match simulator physics.
PROFILES = [
    ("tomato", 35.0, 55.0, 29.0),
    ("aloe", 15.0, 32.0, 23.0),
    ("mint", 48.0, 69.0, 57.0),
    ("orchid", 38.0, 60.0, 45.0),
]

MAX_TICKS_INTERLOCK = 8
WATER_STEP_PCT = 5.1
RAIN_STEP_PCT = 3.0


def _pct_diff(threshold_val: float, fixed_val: float) -> float | None:
    if fixed_val == 0:
        return None
    return round(((threshold_val - fixed_val) / fixed_val) * 100.0, 2)


def _simulate_zone(
    zone: str,
    low: float,
    high: float,
    initial_soil: float,
    *,
    mode: str,
    ticks: int,
    flow_l_per_tick: float,
    rain_probability: float,
    schedule_period_ticks: int,
    schedule_run_ticks: int,
) -> dict[str, object]:
    soil = initial_soil
    pump = False
    run_ticks = 0
    locked = False
    pump_runtime_ticks = 0
    pump_cycles = 0
    ticks_below_target = 0
    soil_sum = 0.0
    soil_min = initial_soil
    soil_max = initial_soil

    for seq in range(1, ticks + 1):
        # Deterministic weather stream shared identically by both controllers.
        rng = Random(f"{zone}/{seq}")
        hour = (7 + seq / 6) % 24
        sun = max(0.0, sin(pi * (hour - 6) / 12))
        rain = rng.random() < rain_probability if rain_probability > 0.0 else False
        temp = 20.0 + 13.0 * sun + rng.uniform(-0.5, 0.5) - 2.0 * rain
        evaporation = 0.12 + 0.025 * (temp - 17.0)
        water = WATER_STEP_PCT if pump else 0.0
        soil = max(0.0, min(100.0, soil + water + RAIN_STEP_PCT * rain - evaporation))
        reading = round(soil, 2)

        prev_pump = pump
        if mode == "threshold":
            if locked:
                pump = False
            elif pump and run_ticks >= MAX_TICKS_INTERLOCK:
                pump = False
                locked = True
            else:
                if reading >= high:
                    pump = False
                elif reading <= low:
                    pump = True
                run_ticks = run_ticks + 1 if pump else 0
        else:
            # Fixed schedule: pump ON for first `schedule_run_ticks` of every `schedule_period_ticks`.
            pos = (seq - 1) % schedule_period_ticks
            pump = pos < schedule_run_ticks

        if pump and not prev_pump:
            pump_cycles += 1
        if pump:
            pump_runtime_ticks += 1
        if reading < low:
            ticks_below_target += 1
        soil_sum += reading
        soil_min = min(soil_min, reading)
        soil_max = max(soil_max, reading)

    volume_l = round(pump_runtime_ticks * flow_l_per_tick, 2)
    return {
        "controller": mode,
        "simulated_volume_l": volume_l,
        "pump_runtime_ticks": pump_runtime_ticks,
        "pump_cycles": pump_cycles,
        "ticks_below_target": ticks_below_target,
        "pct_time_below_target": round((ticks_below_target / ticks) * 100.0, 2),
        "mean_soil_percent": round(soil_sum / ticks, 2),
        "min_soil_percent": round(soil_min, 2),
        "max_soil_percent": round(soil_max, 2),
    }


def compare_irrigation(
    *,
    ticks: int = 288,
    flow_l_per_tick: float = 0.25,
    rain_probability: float = 0.0,
    schedule_period_ticks: int = 12,
    schedule_run_ticks: int = 2,
) -> list[dict[str, object]]:
    results: list[dict[str, object]] = []
    for zone, low, high, initial_soil in PROFILES:
        thresh = _simulate_zone(
            zone, low, high, initial_soil,
            mode="threshold",
            ticks=ticks,
            flow_l_per_tick=flow_l_per_tick,
            rain_probability=rain_probability,
            schedule_period_ticks=schedule_period_ticks,
            schedule_run_ticks=schedule_run_ticks,
        )
        fixed = _simulate_zone(
            zone, low, high, initial_soil,
            mode="fixed",
            ticks=ticks,
            flow_l_per_tick=flow_l_per_tick,
            rain_probability=rain_probability,
            schedule_period_ticks=schedule_period_ticks,
            schedule_run_ticks=schedule_run_ticks,
        )
        t_vol = float(thresh["simulated_volume_l"])
        f_vol = float(fixed["simulated_volume_l"])
        t_run = int(thresh["pump_runtime_ticks"])
        f_run = int(fixed["pump_runtime_ticks"])
        t_below = int(thresh["ticks_below_target"])
        f_below = int(fixed["ticks_below_target"])
        results.append({
            "zone": zone,
            "low_threshold": low,
            "high_threshold": high,
            "initial_soil_percent": initial_soil,
            "threshold": thresh,
            "fixed": fixed,
            "delta": {
                "volume_l": round(t_vol - f_vol, 2),
                "volume_percent_diff": _pct_diff(t_vol, f_vol),
                "runtime_ticks": t_run - f_run,
                "runtime_percent_diff": _pct_diff(float(t_run), float(f_run)),
                "ticks_below_target": t_below - f_below,
                "below_target_percent_diff": _pct_diff(float(t_below), float(f_below)),
            },
        })
    return results


def fetch_simulated_usage(db: Database, flow_l_per_tick: float) -> dict[str, dict[str, object]]:
    sql = """
    WITH ordered AS (
        SELECT
            zone,
            pump_on,
            soil_percent,
            LAG(pump_on) OVER (PARTITION BY device_id, boot_id ORDER BY seq) AS prev_pump
        FROM telemetry
        WHERE device_id NOT LIKE 'bench-%%'
          AND zone IN ('tomato', 'aloe', 'mint', 'orchid')
    )
    SELECT
        zone,
        COUNT(*) AS total_readings,
        COUNT(*) FILTER (WHERE pump_on) AS pump_on_ticks,
        COUNT(*) FILTER (WHERE pump_on AND COALESCE(prev_pump, FALSE) = FALSE) AS pump_cycles,
        COUNT(*) FILTER (WHERE soil_percent IS NULL) AS invalid_soil_readings
    FROM ordered
    GROUP BY zone
    ORDER BY zone
    """
    usage: dict[str, dict[str, object]] = {}
    with db._pool.connection(timeout=3.0) as conn:
        with conn.cursor() as cur:
            cur.execute(sql)
            for row in cur.fetchall():
                on_ticks = int(row[2])
                usage[str(row[0])] = {
                    "total_readings": int(row[1]),
                    "pump_on_ticks": on_ticks,
                    "pump_cycles": int(row[3]),
                    "invalid_soil_readings": int(row[4]),
                    "simulated_volume_l": round(on_ticks * flow_l_per_tick, 2),
                }
    return usage


def build_irrigation_analytics(
    db: Database | None,
    *,
    ticks: int = 288,
    flow_l_per_tick: float = 0.25,
    rain_probability: float = 0.0,
    schedule_period_ticks: int = 12,
    schedule_run_ticks: int = 2,
) -> dict[str, object]:
    comparisons = compare_irrigation(
        ticks=ticks,
        flow_l_per_tick=flow_l_per_tick,
        rain_probability=rain_probability,
        schedule_period_ticks=schedule_period_ticks,
        schedule_run_ticks=schedule_run_ticks,
    )
    usage: dict[str, dict[str, object]] = {}
    if db is not None:
        try:
            usage = fetch_simulated_usage(db, flow_l_per_tick)
        except psycopg.Error:
            usage = {}
    for item in comparisons:
        z = str(item["zone"])
        item["persisted_simulated_usage"] = usage.get(z, {
            "total_readings": 0,
            "pump_on_ticks": 0,
            "pump_cycles": 0,
            "invalid_soil_readings": 0,
            "simulated_volume_l": 0.0,
        })
    return {
        "source": "simulated",
        "disclaimer": "Assumed software flow and weather model only; not physical water savings or field validation.",
        "assumptions": {
            "seed_scheme": "Random(f'{zone}/{seq}')",
            "ticks": ticks,
            "simulated_days": round(ticks / 144.0, 2),
            "flow_l_per_tick": flow_l_per_tick,
            "rain_probability": rain_probability,
            "schedule_period_ticks": schedule_period_ticks,
            "schedule_run_ticks": schedule_run_ticks,
            "water_step_percent_per_tick": WATER_STEP_PCT,
            "rain_step_percent_per_tick": RAIN_STEP_PCT,
            "max_ticks_interlock": MAX_TICKS_INTERLOCK,
        },
        "zones": comparisons,
    }
