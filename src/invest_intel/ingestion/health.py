"""How long each source has been failing, so one bad day does not set off an alert.

Every run records, per source, whether it worked, in raw.ingestion_runs (entity = source,
record_key = run id, payload {"ok": true|false}). A source alerts once its current run of
failures spans INGESTION_ALERT_DAYS calendar days. Scheduled and manual runs both count, by day:
a failed rerun on the same day adds nothing, and a run that works from either ends the streak.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import date, datetime

import psycopg

from invest_intel import config
from invest_intel.ingestion import bronze

TABLE = "ingestion_runs"
DEFAULT_ALERT_DAYS = 3


def alert_days() -> int:
    return max(1, int(config.env("INGESTION_ALERT_DAYS", str(DEFAULT_ALERT_DAYS))))


def failing_days(runs: Iterable[tuple[datetime, bool]], today: date) -> int:
    """Calendar days the current failure streak spans, today included; 0 if the last run worked.

    `runs` are (when it ran, whether it worked). With no success recorded at all, the streak
    starts at the first failure recorded.
    """
    ordered = sorted(runs)
    if not ordered or ordered[-1][1]:
        return 0
    successes = [when for when, ok in ordered if ok]
    streak = [when for when, ok in ordered if not ok and (not successes or when > successes[-1])]
    return (today - streak[0].date()).days + 1


def record(conn: psycopg.Connection, run_id: str, source: str, ok: bool) -> None:
    bronze.load(conn, TABLE, [(source, run_id, {"ok": ok})], run_id)


def runs(conn: psycopg.Connection, source: str) -> list[tuple[datetime, bool]]:
    """Each recorded run of a source: when it ran (UTC) and whether it worked."""
    rows = conn.execute(
        """
        select loaded_at at time zone 'UTC', (payload ->> 'ok')::boolean
        from raw.ingestion_runs
        where entity = %s
        """,
        (source,),
    ).fetchall()
    return [(when, ok) for when, ok in rows]
