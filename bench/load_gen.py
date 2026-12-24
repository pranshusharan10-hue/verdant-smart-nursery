"""Isolated MQTT load generator running inside verdant-bench network (shared clock)."""
import argparse
from datetime import datetime, timezone
import json
import os
import threading
import time
from uuid import uuid4

import paho.mqtt.client as mqtt


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--host", default=os.getenv("MQTT_HOST", "broker"))
    ap.add_argument("--port", type=int, default=1883)
    ap.add_argument("--devices", type=int, required=True)
    ap.add_argument("--connections", type=int, default=10)
    ap.add_argument("--duration", type=float, required=True)
    ap.add_argument("--interval", type=float, default=2.0)
    ap.add_argument("--boot-id", default=str(uuid4()))
    ap.add_argument("--out", default="")
    args = ap.parse_args()

    n_devices = max(1, args.devices)
    n_conns = max(1, min(args.connections, n_devices))
    interval = args.interval
    ticks_per_device = max(1, int(round(args.duration / interval)))
    expected = n_devices * ticks_per_device

    lock = threading.Lock()
    stats = {
        "sent": 0,
        "acked": 0,
        "queue_errors": 0,
        "connect_failures": 0,
    }
    connected_events = [threading.Event() for _ in range(n_conns)]
    clients: list[mqtt.Client] = []

    def make_client(idx: int) -> mqtt.Client:
        cli = mqtt.Client(
            mqtt.CallbackAPIVersion.VERSION2,
            client_id=f"bench-{args.boot_id[:6]}-{idx}",
            clean_session=True,
        )
        cli.max_queued_messages_set(4096)
        cli.max_inflight_messages_set(256)
        cli.reconnect_delay_set(1, 5)

        def on_connect(_c, _u, _f, rc, _p):
            if rc.is_failure:
                with lock:
                    stats["connect_failures"] += 1
            else:
                connected_events[idx].set()

        def on_publish(_c, _u, _mid, _rc, _p):
            with lock:
                stats["acked"] += 1

        cli.on_connect = on_connect
        cli.on_publish = on_publish
        cli.connect_async(args.host, args.port, 30)
        cli.loop_start()
        return cli

    for i in range(n_conns):
        clients.append(make_client(i))

    # Wait up to 15s for all pooled MQTT clients to connect.
    connect_deadline = time.monotonic() + 15.0
    for ev in connected_events:
        rem = max(0.1, connect_deadline - time.monotonic())
        ev.wait(rem)
    active_conns = sum(1 for ev in connected_events if ev.is_set())

    # Pre-assign staggered offsets across [0, interval) so traffic is smooth.
    start_mono = time.monotonic()
    sent_ts_first: str | None = None
    sent_ts_last: str | None = None
    step_s = interval / n_devices

    try:
        for seq in range(1, ticks_per_device + 1):
            round_start = start_mono + (seq - 1) * interval
            for d in range(n_devices):
                target = round_start + d * step_s
                now_m = time.monotonic()
                if target > now_m:
                    time.sleep(target - now_m)
                device_id = f"bench-{d + 1:04d}"
                now_iso = datetime.now(timezone.utc).isoformat()
                if sent_ts_first is None:
                    sent_ts_first = now_iso
                sent_ts_last = now_iso
                payload = json.dumps({
                    "schema_version": 1,
                    "device_id": device_id,
                    "zone": "bench-load",
                    "boot_id": args.boot_id,
                    "seq": seq,
                    "source": "simulated",
                    "timestamp": now_iso,
                    "temperature_c": 23.0 + (d % 5) * 0.2,
                    "humidity_percent": 60.0 + (d % 10) * 0.5,
                    "ldr_raw": 1900,
                    "mq135_raw": 500,
                    "pir_state": False,
                    "soil_percent": 45.0,
                    "pump_on": False,
                    "reason": "idle",
                    "mode": "auto",
                    "locked": False,
                    "rain": False,
                    "grow_light_on": False,
                    "grow_light_reason": "daytime_bright",
                    "faults": [],
                    "soil_stuck": False,
                    "high_temp_warning": False,
                    "mq135_trend_warning": False,
                    "mq135_baseline": 500.0,
                    "low_threshold": 35.0,
                    "high_threshold": 55.0,
                    "manual_remaining_seconds": 0.0,
                    "recovery_summary": None,
                }, separators=(",", ":"))
                topic = f"nursery/v1/{device_id}/telemetry"
                res = clients[d % n_conns].publish(topic, payload, qos=1, retain=False)
                with lock:
                    stats["sent"] += 1
                    if res.rc != mqtt.MQTT_ERR_SUCCESS:
                        stats["queue_errors"] += 1

        publish_elapsed_s = time.monotonic() - start_mono
        # Allow up to 10s for final QoS 1 PUBACK callbacks to arrive.
        ack_deadline = time.monotonic() + 10.0
        while time.monotonic() < ack_deadline:
            with lock:
                if stats["acked"] >= stats["sent"] - stats["queue_errors"]:
                    break
            time.sleep(0.1)
    finally:
        for cli in clients:
            try:
                cli.disconnect()
                cli.loop_stop()
            except Exception:
                pass

    out = {
        "boot_id": args.boot_id,
        "logical_devices": n_devices,
        "mqtt_connections_requested": n_conns,
        "mqtt_connections_connected": active_conns,
        "interval_s": interval,
        "ticks_per_device": ticks_per_device,
        "duration_target_s": args.duration,
        "publish_elapsed_s": round(publish_elapsed_s, 3),
        "offered_rate_mps": round(n_devices / interval, 2),
        "expected_messages": expected,
        "sent_messages": stats["sent"],
        "acked_messages": stats["acked"],
        "queue_errors": stats["queue_errors"],
        "connect_failures": stats["connect_failures"],
        "first_sent_at": sent_ts_first,
        "last_sent_at": sent_ts_last,
    }
    encoded = json.dumps(out)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as fh:
            fh.write(encoded)
    print(encoded)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
