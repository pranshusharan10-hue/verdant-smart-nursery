"""Run one process with four logical devices sharing an MQTT connection."""
from datetime import datetime, timezone
import json
import os
import queue
import threading
import time
from uuid import uuid4

import paho.mqtt.client as mqtt
from model import zones

TICK_SECONDS = float(os.getenv("TICK_SECONDS", "2.0"))
CMD_TOPIC = "nursery/v1/+/command"


def _parse_cmd_device(topic: str) -> str | None:
    parts = topic.split("/")
    if len(parts) == 4 and parts[0] == "nursery" and parts[1] == "v1" and parts[3] == "command":
        return parts[2]
    return None


def main():
    boot_id = str(uuid4())
    devices = zones()
    by_device = {z.device_id: z for z in devices}
    cmd_queue: queue.Queue[tuple[str, bytes]] = queue.Queue(maxsize=128)
    wakeup = threading.Event()

    client = mqtt.Client(
        mqtt.CallbackAPIVersion.VERSION2,
        client_id="nursery-" + boot_id[:8],
        clean_session=True,
    )
    client.max_queued_messages_set(128)
    client.reconnect_delay_set(1, 15)

    def on_connect(cli, _userdata, _flags, reason_code, _properties):
        if not reason_code.is_failure:
            cli.subscribe(CMD_TOPIC, qos=1)
            print("subscribed", CMD_TOPIC)

    def on_message(_cli, _userdata, msg):
        try:
            cmd_queue.put_nowait((msg.topic, msg.payload))
            wakeup.set()
        except queue.Full:
            print("command_queue_full", msg.topic)

    client.on_connect = on_connect
    client.on_message = on_message
    client.connect_async(os.getenv("MQTT_HOST", "broker"), 1883, 30)
    client.loop_start()

    def process_commands():
        while True:
            try:
                topic, payload = cmd_queue.get_nowait()
            except queue.Empty:
                break
            device_id = _parse_cmd_device(topic)
            zone = by_device.get(device_id) if device_id else None
            if zone is None or len(payload) > 8192:
                continue
            try:
                cmd = json.loads(payload.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                continue
            if not isinstance(cmd, dict):
                continue
            ack = zone.handle_command(
                cmd,
                now_utc=datetime.now(timezone.utc),
                now_mono=time.monotonic(),
            )
            if ack is None:
                print("cmd_suppressed_blackout", zone.name, cmd.get("command_id"))
                continue
            ack_topic = f"nursery/v1/{zone.device_id}/ack"
            if client.is_connected():
                client.publish(ack_topic, json.dumps(ack, allow_nan=False), qos=1, retain=False)
            print("cmd_ack", zone.name, ack["status"], ack.get("reason"), "dup=" + str(ack.get("duplicate")))

    try:
        seq = 1
        next_tick = time.monotonic()
        while True:
            now_mono = time.monotonic()
            if now_mono >= next_tick:
                for zone in devices:
                    tick_mono = time.monotonic()
                    was_blacked_out = zone.is_blacked_out(tick_mono)
                    row = zone.tick(seq, boot_id, now_mono=tick_mono)
                    still_blacked_out = zone.is_blacked_out(tick_mono)
                    if was_blacked_out and still_blacked_out:
                        if seq == 1 or seq % 5 == 0:
                            print(seq, zone.name, row["reason"], "blackout")
                        continue
                    topic = f"nursery/v1/{row['device_id']}/telemetry"
                    status = "offline"
                    if client.is_connected():
                        result = client.publish(
                            topic,
                            json.dumps(row, allow_nan=False),
                            qos=1,
                            retain=False,
                        )
                        status = "queued" if result.rc == mqtt.MQTT_ERR_SUCCESS else "queue_error"
                    if seq == 1 or seq % 5 == 0 or row["recovery_summary"] is not None:
                        print(seq, zone.name, row["reason"], status)
                seq += 1
                next_tick = max(next_tick + TICK_SECONDS, time.monotonic())
            process_commands()
            wait_s = max(0.0, min(0.25, next_tick - time.monotonic()))
            wakeup.wait(wait_s)
            wakeup.clear()
            process_commands()
    finally:
        client.disconnect()
        client.loop_stop()


if __name__ == "__main__":
    main()
