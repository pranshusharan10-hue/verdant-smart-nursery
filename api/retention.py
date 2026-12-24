"""Configurable telemetry retention with dry-run mode and bounded delete batches.

Automatic deletion is disabled by default (RETENTION_ENABLED=false and
RETENTION_DRY_RUN=true). Run interactively via:
    python -m retention --dry-run
    python -m retention --execute --max-age-days 30 --batch-size 1000 --max-batches 10
"""
import argparse
from dataclasses import asdict, dataclass
from datetime import datetime, timedelta, timezone
import json
import logging
import sys
import time

import psycopg

from config import Settings

logger = logging.getLogger("nursery.retention")

ELIGIBLE_STATS_SQL = """
SELECT COUNT(*), MIN(recorded_at), MAX(recorded_at)
FROM telemetry
WHERE recorded_at < %s
"""

ELIGIBLE_COUNT_SQL = """
SELECT COUNT(*)
FROM telemetry
WHERE recorded_at < %s
"""

DELETE_BATCH_SQL = """
WITH doomed AS (
    SELECT id
    FROM telemetry
    WHERE recorded_at < %s
    ORDER BY recorded_at ASC, id ASC
    LIMIT %s
)
DELETE FROM telemetry t
USING doomed d
WHERE t.id = d.id
"""


@dataclass(frozen=True)
class RetentionPolicy:
    max_age_days: int = 30
    batch_size: int = 1000
    max_batches_per_run: int = 10
    dry_run: bool = True

    def __post_init__(self) -> None:
        if self.max_age_days < 1 or self.max_age_days > 3650:
            raise ValueError("max_age_days must be between 1 and 3650")
        if self.batch_size < 1 or self.batch_size > 50000:
            raise ValueError("batch_size must be between 1 and 50000")
        if self.max_batches_per_run < 1 or self.max_batches_per_run > 1000:
            raise ValueError("max_batches_per_run must be between 1 and 1000")


@dataclass(frozen=True)
class RetentionResult:
    dry_run: bool
    max_age_days: int
    batch_size: int
    max_batches_per_run: int
    cutoff_at: str
    eligible_before: int
    deleted_rows: int
    batches_executed: int
    remaining_eligible: int
    capped_by_max_batches: bool
    oldest_eligible_at: str | None
    newest_eligible_at: str | None
    duration_ms: float

    def to_dict(self) -> dict[str, object]:
        return asdict(self)


def _utc_iso(value: datetime | None) -> str | None:
    if value is None:
        return None
    return value.astimezone(timezone.utc).isoformat()


def run_telemetry_retention(
    conn: psycopg.Connection,
    policy: RetentionPolicy,
    *,
    now: datetime | None = None,
) -> RetentionResult:
    """Inspect or delete telemetry rows strictly older than policy.max_age_days.

    Commits after each bounded batch so writers and readers are not stalled by
    a single long-running transaction. Never executes DELETE when dry_run=True.
    """
    t0 = time.perf_counter()
    ref_now = (now or datetime.now(timezone.utc)).astimezone(timezone.utc)
    cutoff = ref_now - timedelta(days=policy.max_age_days)

    with conn.cursor() as cur:
        cur.execute(ELIGIBLE_STATS_SQL, (cutoff,))
        row = cur.fetchone()
    conn.commit()

    eligible_before = int(row[0]) if row else 0
    oldest_at = row[1] if row else None
    newest_at = row[2] if row else None

    if policy.dry_run or eligible_before == 0:
        duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)
        return RetentionResult(
            dry_run=policy.dry_run,
            max_age_days=policy.max_age_days,
            batch_size=policy.batch_size,
            max_batches_per_run=policy.max_batches_per_run,
            cutoff_at=cutoff.isoformat(),
            eligible_before=eligible_before,
            deleted_rows=0,
            batches_executed=0,
            remaining_eligible=eligible_before,
            capped_by_max_batches=False,
            oldest_eligible_at=_utc_iso(oldest_at),
            newest_eligible_at=_utc_iso(newest_at),
            duration_ms=duration_ms,
        )

    deleted_total = 0
    batches_executed = 0
    for _ in range(policy.max_batches_per_run):
        with conn.cursor() as cur:
            cur.execute(DELETE_BATCH_SQL, (cutoff, policy.batch_size))
            deleted = max(0, int(cur.rowcount or 0))
        conn.commit()
        if deleted == 0:
            break
        deleted_total += deleted
        batches_executed += 1
        if deleted < policy.batch_size:
            break

    with conn.cursor() as cur:
        cur.execute(ELIGIBLE_COUNT_SQL, (cutoff,))
        rem_row = cur.fetchone()
    conn.commit()
    remaining = int(rem_row[0]) if rem_row else 0
    capped = remaining > 0 and batches_executed >= policy.max_batches_per_run
    duration_ms = round((time.perf_counter() - t0) * 1000.0, 2)

    return RetentionResult(
        dry_run=False,
        max_age_days=policy.max_age_days,
        batch_size=policy.batch_size,
        max_batches_per_run=policy.max_batches_per_run,
        cutoff_at=cutoff.isoformat(),
        eligible_before=eligible_before,
        deleted_rows=deleted_total,
        batches_executed=batches_executed,
        remaining_eligible=remaining,
        capped_by_max_batches=capped,
        oldest_eligible_at=_utc_iso(oldest_at),
        newest_eligible_at=_utc_iso(newest_at),
        duration_ms=duration_ms,
    )


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Bounded telemetry retention cleanup (dry-run by default).",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--dry-run",
        action="store_true",
        help="Count eligible rows without deleting (default).",
    )
    mode.add_argument(
        "--execute",
        action="store_true",
        help="Delete eligible rows in bounded batches.",
    )
    parser.add_argument("--max-age-days", type=int, default=None, help="Override RETENTION_MAX_AGE_DAYS.")
    parser.add_argument("--batch-size", type=int, default=None, help="Override RETENTION_BATCH_SIZE.")
    parser.add_argument("--max-batches", type=int, default=None, help="Override RETENTION_MAX_BATCHES_PER_RUN.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_arg_parser()
    args = parser.parse_args(argv)
    settings = Settings.from_env()
    policy = RetentionPolicy(
        max_age_days=args.max_age_days if args.max_age_days is not None else settings.retention_max_age_days,
        batch_size=args.batch_size if args.batch_size is not None else settings.retention_batch_size,
        max_batches_per_run=args.max_batches if args.max_batches is not None else settings.retention_max_batches_per_run,
        dry_run=not args.execute,
    )
    mode_label = "DRY-RUN" if policy.dry_run else "EXECUTE"
    with psycopg.connect(**settings.db_kwargs()) as conn:
        result = run_telemetry_retention(conn, policy)
    print(json.dumps({"mode": mode_label, **result.to_dict()}, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
