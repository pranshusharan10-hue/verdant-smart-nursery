"""Strict topic, Telemetry v1, command, and ack validation."""
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
import json
import math
import re
from uuid import UUID

ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")
MAX_BIGINT = 9_223_372_036_854_775_807
VALID_MODES = frozenset({"auto", "off", "manual"})
VALID_FAULTS = frozenset({"invalid_soil", "stuck_soil", "no_flow", "high_temp", "motion", "mq135_trend"})
VALID_ACK_STATUSES = frozenset({"applied", "rejected", "expired"})
MAX_MANUAL_SECONDS = 16
MAX_BLACKOUT_SECONDS = 60
MAX_CMD_TTL_SECONDS = 60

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

REQUIRED_ACK_FIELDS = frozenset({
    "schema_version",
    "command_id",
    "device_id",
    "zone",
    "status",
    "acked_at",
})


class ValidationError(ValueError):
    """Raised when a topic, telemetry message, command, or ack is invalid."""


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
    meta: dict[str, object] = field(default_factory=dict)


@dataclass(frozen=True)
class AckEvent:
    schema_version: int
    command_id: str
    device_id: str
    zone: str
    status: str
    duplicate: bool
    reason: str | None
    acked_at: datetime
    state: dict[str, object]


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


def _require_short_str(data: dict[str, object], key: str) -> str:
    value = _require_str(data, key)
    if not (1 <= len(value) <= 64) or value != value.strip() or not value.isprintable():
        raise ValidationError(f"invalid {key}")
    return value


def _require_no_extra_keys(obj: dict[str, object], allowed: frozenset[str], label: str) -> None:
    extra = set(obj.keys()).difference(allowed)
    if extra:
        raise ValidationError(f"unexpected {label} fields: {', '.join(sorted(extra))}")


def validate_zone_id(zone: str) -> str:
    if type(zone) is not str or not ID_RE.fullmatch(zone):
        raise ValidationError("invalid zone")
    return zone


def parse_topic_device_id(topic: str, expected_leaf: str = "telemetry") -> str:
    if type(topic) is not str:
        raise ValidationError("topic must be a string")
    parts = topic.split("/")
    if len(parts) != 4 or parts[0] != "nursery" or parts[1] != "v1" or parts[3] != expected_leaf:
        raise ValidationError("unexpected topic format")
    device_id = parts[2]
    if not ID_RE.fullmatch(device_id):
        raise ValidationError("invalid topic device_id")
    return device_id


def parse_utc_timestamp(value: str, label: str = "timestamp") -> datetime:
    if type(value) is not str or ("T" not in value and "t" not in value):
        raise ValidationError(f"{label} must include time component")
    try:
        dt = datetime.fromisoformat(value)
    except ValueError as exc:
        raise ValidationError(f"invalid ISO-8601 {label}") from exc
    if dt.tzinfo is None or dt.utcoffset() != timedelta(0):
        raise ValidationError(f"{label} must be in UTC")
    return dt.astimezone(timezone.utc)


def parse_uuid(value: str, label: str = "boot_id") -> str:
    if type(value) is not str:
        raise ValidationError(f"{label} must be a string")
    try:
        parsed = UUID(value)
    except ValueError as exc:
        raise ValidationError(f"{label} must be a UUID") from exc
    canonical = str(parsed)
    if canonical != value.lower():
        raise ValidationError(f"{label} must use canonical hyphenated UUID format")
    return canonical


def _decode_json_object(payload: bytes, max_payload_bytes: int) -> dict[str, object]:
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
    return data


def _extract_optional_meta(data: dict[str, object]) -> dict[str, object]:
    meta: dict[str, object] = {}
    if "mode" in data:
        mode = _require_str(data, "mode")
        if mode not in VALID_MODES:
            raise ValidationError("invalid mode")
        meta["mode"] = mode
    for bool_key in ("locked", "rain", "grow_light_on", "soil_stuck", "high_temp_warning", "mq135_trend_warning"):
        if bool_key in data:
            meta[bool_key] = _require_bool(data, bool_key)
    if "grow_light_reason" in data:
        meta["grow_light_reason"] = _require_short_str(data, "grow_light_reason")
    if "faults" in data:
        faults = data["faults"]
        if type(faults) is not list or any(type(item) is not str or item not in VALID_FAULTS for item in faults):
            raise ValidationError("invalid faults list")
        meta["faults"] = sorted(set(faults))
    if "mq135_baseline" in data:
        meta["mq135_baseline"] = _require_finite_number(data, "mq135_baseline")
    for pct_key in ("low_threshold", "high_threshold"):
        if pct_key in data:
            val = _require_finite_number(data, pct_key)
            if not 0.0 <= val <= 100.0:
                raise ValidationError(f"{pct_key} out of range")
            meta[pct_key] = val
    if "manual_remaining_seconds" in data:
        rem = _require_finite_number(data, "manual_remaining_seconds")
        if rem < 0.0:
            raise ValidationError("manual_remaining_seconds must be >= 0")
        meta["manual_remaining_seconds"] = rem
    if "recovery_summary" in data:
        rec = data["recovery_summary"]
        if rec is not None and type(rec) is not dict:
            raise ValidationError("recovery_summary must be an object or null")
        if rec is not None:
            meta["recovery_summary"] = rec
    return meta


def validate_telemetry(topic: str, payload: bytes, max_payload_bytes: int = 16384) -> TelemetryEvent:
    topic_device_id = parse_topic_device_id(topic, "telemetry")
    data = _decode_json_object(payload, max_payload_bytes)

    missing = REQUIRED_FIELDS.difference(data.keys())
    if missing:
        raise ValidationError(f"missing required fields: {', '.join(sorted(missing))}")

    schema_version = _require_int(data, "schema_version")
    if schema_version != 1:
        raise ValidationError("unsupported schema_version")

    device_id = _require_str(data, "device_id")
    if not ID_RE.fullmatch(device_id) or device_id != topic_device_id:
        raise ValidationError("device_id must match topic")

    zone = validate_zone_id(_require_str(data, "zone"))
    boot_id = parse_uuid(_require_str(data, "boot_id"), "boot_id")

    seq = _require_int(data, "seq")
    if seq < 1 or seq > MAX_BIGINT:
        raise ValidationError("seq out of range")

    source = _require_str(data, "source")
    if source != "simulated":
        raise ValidationError("source must be 'simulated'")

    recorded_at = parse_utc_timestamp(_require_str(data, "timestamp"), "timestamp")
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
    reason = _require_short_str(data, "reason")
    meta = _extract_optional_meta(data)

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
        meta=meta,
    )


def validate_ack(topic: str, payload: bytes, max_payload_bytes: int = 16384) -> AckEvent:
    topic_device_id = parse_topic_device_id(topic, "ack")
    data = _decode_json_object(payload, max_payload_bytes)
    missing = REQUIRED_ACK_FIELDS.difference(data.keys())
    if missing:
        raise ValidationError(f"missing ack fields: {', '.join(sorted(missing))}")
    if _require_int(data, "schema_version") != 1:
        raise ValidationError("unsupported ack schema_version")
    command_id = parse_uuid(_require_str(data, "command_id"), "command_id")
    device_id = _require_str(data, "device_id")
    if not ID_RE.fullmatch(device_id) or device_id != topic_device_id:
        raise ValidationError("ack device_id must match topic")
    zone = validate_zone_id(_require_str(data, "zone"))
    status = _require_str(data, "status")
    if status not in VALID_ACK_STATUSES:
        raise ValidationError("invalid ack status")
    duplicate = _require_bool(data, "duplicate") if "duplicate" in data else False
    reason_raw = data.get("reason")
    reason = None if reason_raw is None else _require_short_str(data, "reason")
    acked_at = parse_utc_timestamp(_require_str(data, "acked_at"), "acked_at")
    state_raw = data.get("state", {})
    if type(state_raw) is not dict:
        raise ValidationError("ack state must be an object")
    return AckEvent(
        schema_version=1,
        command_id=command_id,
        device_id=device_id,
        zone=zone,
        status=status,
        duplicate=duplicate,
        reason=reason,
        acked_at=acked_at,
        state=state_raw,
    )


def validate_command_request(
    raw_body: bytes,
    default_ttl_seconds: int = 10,
    max_body_bytes: int = 4096,
) -> tuple[str, str | None, dict[str, object], int]:
    data = _decode_json_object(raw_body, max_body_bytes)
    _require_no_extra_keys(data, frozenset({"action", "params", "command_id", "ttl_seconds"}), "command")
    if "action" not in data:
        raise ValidationError("action is required")
    action = _require_str(data, "action")
    command_id = parse_uuid(_require_str(data, "command_id"), "command_id") if "command_id" in data else None
    ttl_seconds = default_ttl_seconds
    if "ttl_seconds" in data:
        ttl_seconds = _require_int(data, "ttl_seconds")
        if not 1 <= ttl_seconds <= MAX_CMD_TTL_SECONDS:
            raise ValidationError("ttl_seconds must be between 1 and 60")
    params_raw = data.get("params", {})
    if type(params_raw) is not dict:
        raise ValidationError("params must be an object")

    if action in ("auto", "off"):
        _require_no_extra_keys(params_raw, frozenset(), "params")
        return action, command_id, {}, ttl_seconds

    if action == "reset":
        _require_no_extra_keys(params_raw, frozenset({"clear_faults"}), "params")
        clear_faults = _require_bool(params_raw, "clear_faults") if "clear_faults" in params_raw else False
        return action, command_id, {"clear_faults": clear_faults}, ttl_seconds

    if action == "manual_water":
        _require_no_extra_keys(params_raw, frozenset({"duration_seconds"}), "params")
        if "duration_seconds" not in params_raw:
            raise ValidationError("duration_seconds is required")
        duration = _require_int(params_raw, "duration_seconds")
        if not 1 <= duration <= MAX_MANUAL_SECONDS:
            raise ValidationError(f"duration_seconds must be between 1 and {MAX_MANUAL_SECONDS}")
        return action, command_id, {"duration_seconds": duration}, ttl_seconds

    if action == "set_thresholds":
        _require_no_extra_keys(params_raw, frozenset({"low", "high"}), "params")
        if "low" not in params_raw or "high" not in params_raw:
            raise ValidationError("low and high are required")
        low = _require_finite_number(params_raw, "low")
        high = _require_finite_number(params_raw, "high")
        if not (0.0 <= low < high <= 100.0) or round(low, 2) >= round(high, 2):
            raise ValidationError("thresholds must satisfy 0 <= low < high <= 100")
        return action, command_id, {"low": round(low, 2), "high": round(high, 2)}, ttl_seconds

    if action == "set_rain":
        _require_no_extra_keys(params_raw, frozenset({"enabled"}), "params")
        if "enabled" not in params_raw:
            raise ValidationError("enabled is required")
        return action, command_id, {"enabled": _require_bool(params_raw, "enabled")}, ttl_seconds

    if action == "set_fault":
        _require_no_extra_keys(params_raw, frozenset({"fault", "enabled"}), "params")
        if "fault" not in params_raw:
            raise ValidationError("fault is required")
        fault = _require_str(params_raw, "fault")
        if fault == "none":
            if "enabled" in params_raw:
                raise ValidationError("enabled is not used when fault is 'none'")
            return action, command_id, {"fault": "none"}, ttl_seconds
        if fault not in VALID_FAULTS:
            raise ValidationError("invalid fault type")
        if "enabled" not in params_raw:
            raise ValidationError("enabled is required")
        return action, command_id, {"fault": fault, "enabled": _require_bool(params_raw, "enabled")}, ttl_seconds

    if action == "blackout":
        _require_no_extra_keys(params_raw, frozenset({"duration_seconds"}), "params")
        if "duration_seconds" not in params_raw:
            raise ValidationError("duration_seconds is required")
        duration = _require_int(params_raw, "duration_seconds")
        if not 1 <= duration <= MAX_BLACKOUT_SECONDS:
            raise ValidationError(f"duration_seconds must be between 1 and {MAX_BLACKOUT_SECONDS}")
        return action, command_id, {"duration_seconds": duration}, ttl_seconds

    if action == "set_soil":
        _require_no_extra_keys(params_raw, frozenset({"soil_percent"}), "params")
        if "soil_percent" not in params_raw:
            raise ValidationError("soil_percent is required")
        soil = _require_finite_number(params_raw, "soil_percent")
        if not 0.0 <= soil <= 100.0:
            raise ValidationError("soil_percent must be between 0 and 100")
        return action, command_id, {"soil_percent": round(soil, 2)}, ttl_seconds

    raise ValidationError(f"unsupported action: {action}")
