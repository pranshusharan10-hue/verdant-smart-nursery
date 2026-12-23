"""Strict topic and Telemetry v1 payload validation (CONTRACT.md)."""
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
import json
import math
import re
from uuid import UUID

ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
MAX_BIGINT = 9_223_372_036_854_775_807
REQUIRED_FIELDS = frozenset({
    "schema_version",
    "device_id",
    "zone",
    "boot_id",
    "seq",
    "source",
    "timestamp",
    "temperature_c",
    "humidity_percent",
    "ldr_raw",
    "mq135_raw",
    "pir_state",
    "soil_percent",
    "pump_on",
    "reason",
})


class ValidationError(ValueError):
    """Raised when an MQTT topic or telemetry payload violates Telemetry v1."""


@dataclass(frozen=True)
class TelemetryEvent:
    schema_version: int
    device_id: str
    zone: str
    boot_id: str
    seq: int
    source: str
    recorded_at: datetime
    temperature_c: float
    humidity_percent: float
    ldr_raw: int
    mq135_raw: int
    pir_state: bool
    soil_percent: float | None
    pump_on: bool
    reason: str


def _reject_constant(token: str) -> None:
    raise ValidationError(f"non-finite JSON constant: {token}")


def _no_duplicate_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    obj: dict[str, object] = {}
    for key, value in pairs:
        if key in obj:
            raise ValidationError(f"duplicate JSON key: {key}")
        obj[key] = value
    return obj


def _require_int(data: dict[str, object], key: str) -> int:
    value = data[key]
    if type(value) is not int:
        raise ValidationError(f"{key} must be an integer")
    return value


def _require_finite_number(data: dict[str, object], key: str) -> float:
    value = data[key]
    if type(value) not in (int, float) or not math.isfinite(value):
        raise ValidationError(f"{key} must be a finite number")
    return float(value)


def _require_bool(data: dict[str, object], key: str) -> bool:
    value = data[key]
    if type(value) is not bool:
        raise ValidationError(f"{key} must be a boolean")
    return value


def _require_str(data: dict[str, object], key: str) -> str:
    value = data[key]
    if type(value) is not str:
        raise ValidationError(f"{key} must be a string")
    return value


def parse_topic_device_id(topic: str) -> str:
    if type(topic) is not str:
        raise ValidationError("topic must be a string")
    parts = topic.split("/")
    if len(parts) != 4 or parts[0] != "nursery" or parts[1] != "v1" or parts[3] != "telemetry":
        raise ValidationError("unexpected topic format")
    device_id = parts[2]
    if not ID_RE.fullmatch(device_id):
        raise ValidationError("invalid topic device_id")
    return device_id


def _parse_utc_timestamp(value: str) -> datetime:
    if "T" not in value and "t" not in value:
        raise ValidationError("timestamp must include time component")
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValidationError("invalid ISO-8601 timestamp") from exc
    if dt.tzinfo is None or dt.utcoffset() != timedelta(0):
        raise ValidationError("timestamp must be in UTC")
    return dt.astimezone(timezone.utc)


def _parse_uuid(value: str) -> str:
    try:
        parsed = UUID(value)
    except ValueError as exc:
        raise ValidationError("boot_id must be a UUID") from exc
    canonical = str(parsed)
    if canonical != value.lower():
        raise ValidationError("boot_id must use canonical hyphenated UUID format")
    return canonical


def validate_telemetry(topic: str, payload: bytes, max_payload_bytes: int = 16384) -> TelemetryEvent:
    topic_device_id = parse_topic_device_id(topic)
    if not isinstance(payload, (bytes, bytearray)):
        raise ValidationError("payload must be bytes")
    if len(payload) == 0 or len(payload) > max_payload_bytes:
        raise ValidationError("payload size out of bounds")
    try:
        text = payload.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValidationError("payload must be valid UTF-8") from exc
    try:
        data = json.loads(
            text,
            parse_constant=_reject_constant,
            object_pairs_hook=_no_duplicate_keys,
        )
    except json.JSONDecodeError as exc:
        raise ValidationError("payload must be valid JSON") from exc
    if not isinstance(data, dict):
        raise ValidationError("payload root must be a JSON object")

    missing = REQUIRED_FIELDS.difference(data.keys())
    if missing:
        raise ValidationError(f"missing required fields: {', '.join(sorted(missing))}")

    schema_version = _require_int(data, "schema_version")
    if schema_version != 1:
        raise ValidationError("unsupported schema_version")

    device_id = _require_str(data, "device_id")
    if not ID_RE.fullmatch(device_id) or device_id != topic_device_id:
        raise ValidationError("device_id must match topic")

    zone = _require_str(data, "zone")
    if not ID_RE.fullmatch(zone):
        raise ValidationError("invalid zone")

    boot_id = _parse_uuid(_require_str(data, "boot_id"))

    seq = _require_int(data, "seq")
    if seq < 1 or seq > MAX_BIGINT:
        raise ValidationError("seq out of range")

    source = _require_str(data, "source")
    if source != "simulated":
        raise ValidationError("source must be 'simulated'")

    recorded_at = _parse_utc_timestamp(_require_str(data, "timestamp"))
    temperature_c = _require_finite_number(data, "temperature_c")

    humidity_percent = _require_finite_number(data, "humidity_percent")
    if not 0.0 <= humidity_percent <= 100.0:
        raise ValidationError("humidity_percent out of range")

    ldr_raw = _require_int(data, "ldr_raw")
    if not 0 <= ldr_raw <= 4095:
        raise ValidationError("ldr_raw out of range")

    mq135_raw = _require_int(data, "mq135_raw")
    if not 0 <= mq135_raw <= 4095:
        raise ValidationError("mq135_raw out of range")

    pir_state = _require_bool(data, "pir_state")

    soil_raw = data["soil_percent"]
    if soil_raw is None:
        soil_percent = None
    else:
        soil_percent = _require_finite_number(data, "soil_percent")
        if not 0.0 <= soil_percent <= 100.0:
            raise ValidationError("soil_percent out of range")

    pump_on = _require_bool(data, "pump_on")

    reason = _require_str(data, "reason")
    if not (1 <= len(reason) <= 64) or reason != reason.strip() or not reason.isprintable():
        raise ValidationError("invalid reason")

    return TelemetryEvent(
        schema_version=schema_version,
        device_id=device_id,
        zone=zone,
        boot_id=boot_id,
        seq=seq,
        source=source,
        recorded_at=recorded_at,
        temperature_c=temperature_c,
        humidity_percent=humidity_percent,
        ldr_raw=ldr_raw,
        mq135_raw=mq135_raw,
        pir_state=pir_state,
        soil_percent=soil_percent,
        pump_on=pump_on,
        reason=reason,
    )
