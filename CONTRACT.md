# Telemetry v1
Topic `nursery/v1/{device_id}/telemetry` on broker:1883, QoS 1, no retain. UTF-8 JSON, time in UTC. Deduplicate on (device_id, boot_id, seq). boot_id is a UUID per process start. seq starts at 1. Require topic and payload device IDs to match. Store reception time separately. Live simulator emits every 2 seconds and skips disconnected ticks. No promise of replay. One MQTT client multiplexes four logical devices.

Example from model.py
```json
{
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
  "pir_state": false,
  "soil_percent": 28.7,
  "pump_on": true,
  "reason": "watering"
}
```

The soil reading may be null on sensor failure. Percentages span 0–100, raw ADC signals 0–4095. MQ-135 is a relative response. PIR indicates movement. Use strict JSON types and finite values. No-flow, soil, pump and rain are software extensions to the original course project. The time scale and thresholds are illustrative. Eight ticks limit a watering cycle, about 16 real seconds at the default cadence. The tick limit is a simulation rule, never use it as a real equipment safety guarantee. Keep the local latch engaged after timeout until a valid explicit reset.
