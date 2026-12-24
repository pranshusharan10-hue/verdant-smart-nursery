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
    known_zones: tuple[str, ...] = ("tomato", "aloe", "mint", "orchid")

    @classmethod
    def from_env(cls) -> "Settings":
        batch_size = _int_env("INGEST_BATCH_SIZE", 50, 1)
        if batch_size > 500:
            raise ValueError("INGEST_BATCH_SIZE must be <= 500")
        batch_wait = _int_env("INGEST_BATCH_MAX_WAIT_MS", 20, 0)
        if batch_wait > 500:
            raise ValueError("INGEST_BATCH_MAX_WAIT_MS must be <= 500")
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
