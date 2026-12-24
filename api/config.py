"""Environment-backed runtime configuration for the ingestion and control API."""
from dataclasses import dataclass
import os


def _int_env(name: str, default: int, minimum: int) -> int:
    value = int(os.getenv(name, str(default)))
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    return value


def _float_env(name: str, default: float, minimum: float) -> float:
    value = float(os.getenv(name, str(default)))
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    return value


def _bool_env(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    if raw is None:
        return default
    norm = raw.strip().lower()
    if norm in ("1", "true", "yes", "on"):
        return True
    if norm in ("0", "false", "no", "off"):
        return False
    raise ValueError(f"{name} must be a boolean (true/false)")


@dataclass(frozen=True)
class Settings:
    mqtt_host: str = "broker"
    mqtt_port: int = 1883
    mqtt_topic: str = "nursery/v1/+/telemetry"
    mqtt_ack_topic: str = "nursery/v1/+/ack"
    mqtt_keepalive: int = 30
    db_host: str = "db"
    db_port: int = 5432
    db_name: str = "nursery"
    db_user: str = "nursery"
    db_password: str = "nursery_local_demo"
    queue_maxsize: int = 1024
    batch_size: int = 50
    batch_max_wait_ms: int = 20
    db_pool_max_size: int = 8
    max_payload_bytes: int = 16384
    stale_after_seconds: float = 6.0
    cmd_default_ttl_seconds: int = 10
    retention_enabled: bool = False
    retention_dry_run: bool = True
    retention_max_age_days: int = 30
    retention_batch_size: int = 1000
    retention_max_batches_per_run: int = 10
    retention_interval_seconds: int = 3600
    known_zones: tuple[str, ...] = ("tomato", "aloe", "mint", "orchid")

    @classmethod
    def from_env(cls) -> "Settings":
        batch_size = _int_env("INGEST_BATCH_SIZE", 50, 1)
        if batch_size > 500:
            raise ValueError("INGEST_BATCH_SIZE must be <= 500")
        batch_wait = _int_env("INGEST_BATCH_MAX_WAIT_MS", 20, 0)
        if batch_wait > 500:
            raise ValueError("INGEST_BATCH_MAX_WAIT_MS must be <= 500")
        retention_days = _int_env("RETENTION_MAX_AGE_DAYS", 30, 1)
        if retention_days > 3650:
            raise ValueError("RETENTION_MAX_AGE_DAYS must be <= 3650")
        retention_batch = _int_env("RETENTION_BATCH_SIZE", 1000, 1)
        if retention_batch > 50000:
            raise ValueError("RETENTION_BATCH_SIZE must be <= 50000")
        retention_max_batches = _int_env("RETENTION_MAX_BATCHES_PER_RUN", 10, 1)
        if retention_max_batches > 1000:
            raise ValueError("RETENTION_MAX_BATCHES_PER_RUN must be <= 1000")
        return cls(
            mqtt_host=os.getenv("MQTT_HOST", "broker"),
            mqtt_port=_int_env("MQTT_PORT", 1883, 1),
            mqtt_topic=os.getenv("MQTT_TOPIC", "nursery/v1/+/telemetry"),
            mqtt_ack_topic=os.getenv("MQTT_ACK_TOPIC", "nursery/v1/+/ack"),
            mqtt_keepalive=_int_env("MQTT_KEEPALIVE", 30, 5),
            db_host=os.getenv("DB_HOST", "db"),
            db_port=_int_env("DB_PORT", 5432, 1),
            db_name=os.getenv("DB_NAME", "nursery"),
            db_user=os.getenv("DB_USER", "nursery"),
            db_password=os.getenv("DB_PASSWORD", "nursery_local_demo"),
            queue_maxsize=_int_env("INGEST_QUEUE_MAXSIZE", 1024, 1),
            batch_size=batch_size,
            batch_max_wait_ms=batch_wait,
            db_pool_max_size=_int_env("DB_POOL_MAX_SIZE", 8, 2),
            max_payload_bytes=_int_env("MAX_PAYLOAD_BYTES", 16384, 256),
            stale_after_seconds=_float_env("STALE_AFTER_SECONDS", 6.0, 1.0),
            cmd_default_ttl_seconds=_int_env("CMD_DEFAULT_TTL_SECONDS", 10, 1),
            retention_enabled=_bool_env("RETENTION_ENABLED", False),
            retention_dry_run=_bool_env("RETENTION_DRY_RUN", True),
            retention_max_age_days=retention_days,
            retention_batch_size=retention_batch,
            retention_max_batches_per_run=retention_max_batches,
            retention_interval_seconds=_int_env("RETENTION_INTERVAL_SECONDS", 3600, 60),
        )

    def db_kwargs(self) -> dict[str, object]:
        return {
            "host": self.db_host,
            "port": self.db_port,
            "dbname": self.db_name,
            "user": self.db_user,
            "password": self.db_password,
            "connect_timeout": 5,
        }
