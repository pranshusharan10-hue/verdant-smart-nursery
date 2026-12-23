"""Run one process with four logical devices sharing an MQTT connection."""
import os
import json
import time
from itertools import count
from uuid import uuid4

import paho.mqtt.client as mqtt
from model import zones


def main():
    boot_id = str(uuid4())
    devices = zones()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2,
                         client_id="nursery-" + boot_id[:8])
    client.max_queued_messages_set(128)
    client.reconnect_delay_set(1, 15)
    client.connect_async(os.getenv("MQTT_HOST", "broker"), 1883, 30)
    client.loop_start()
    try:
        for n in count(1):
            for zone in devices:
                row = zone.tick(n, boot_id)
                topic = f"nursery/v1/{row['device_id']}/telemetry"
                status = "offline"
                if client.is_connected():
                    result = client.publish(topic, json.dumps(row), qos=1, retain=False)
                    status = "queued" if result.rc == mqtt.MQTT_ERR_SUCCESS else "queue_error"
                if n == 1 or n % 5 == 0:
                    print(n, zone.name, row["reason"], status)
            time.sleep(2)
    finally:
        client.disconnect()
        client.loop_stop()


if __name__ == "__main__":
    main()
