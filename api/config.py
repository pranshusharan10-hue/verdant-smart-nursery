"""Environment-backed runtime configuration for the ingestion API."""
from dataclasses import dataclass
import os


def _int_env(name: str, default: int, minimum: int) -> int:
    value = int(os.getenv(name, str(default)))
    if value < minimum:
        raise ValueError(f"{name} must be >= {minimum}")
    return value


@dataclass(frozen=True)
class Settings:
    mqtt_host: str = "broker"
    mqtt_port: int = 1883
    mqtt_topic: str = "nursery/v1/+/telemetry"
    mqtt_keepalive: int = 30
    db_host: str = "db"
    db_port: int = 5432
    db_name: str = "nursery"
    db_user: str = "nursery"
    db_password: str = "nursery_local_demo"
    queue_maxsize: int = 1024
    max_payload_bytes: int = 16384

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            mqtt_host=os.getenv("MQTT_HOST", "broker"),
            mqtt_port=_int_env("MQTT_PORT", 1883, 1),
            mqtt_topic=os.getenv("MQTT_TOPIC", "nursery/v1/+/telemetry"),
            mqtt_keepalive=_int_env("MQTT_KEEPALIVE", 30, 5),
            db_host=os.getenv("DB_HOST", "db"),
            db_port=_int_env("DB_PORT", 5432, 1),
            db_name=os.getenv("DB_NAME", "nursery"),
            db_user=os.getenv("DB_USER", "nursery"),
            db_password=os.getenv("DB_PASSWORD", "nursery_local_demo"),
            queue_maxsize=_int_env("INGEST_QUEUE_MAXSIZE", 1024, 1),
            max_payload_bytes=_int_env("MAX_PAYLOAD_BYTES", 16384, 256),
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
