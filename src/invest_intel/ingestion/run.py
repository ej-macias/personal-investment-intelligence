"""Ingestion entry point: `python -m invest_intel.ingestion.run [--source <name> ...]`.

Sources: airtable, robo_advisor and eodhd; all three when --source is omitted.

Logs contain row counts only. GitHub Actions logs are public on a public repository, so
nothing here may print payloads, account numbers, request URLs or raw exception messages.

A source that fails is only an error (exit 1, so GitHub emails the owner) once it has failed for
INGESTION_ALERT_DAYS days in a row; before that the run passes with a warning in the log.
"""

from __future__ import annotations

import argparse
import logging
import sys
import uuid
from datetime import UTC, datetime

import httpx

from invest_intel import config, db
from invest_intel.ingestion import airtable, bronze, eodhd, health, robo_advisor
from invest_intel.ingestion.errors import SourceHTTPError

log = logging.getLogger("ingestion")

# Airtable first: EODHD reads the symbols to fetch from the instruments it loads.
SOURCES = ("airtable", "robo_advisor", "eodhd")


def _describe(exc: Exception) -> str:
    if isinstance(exc, SourceHTTPError):
        return str(exc)
    if isinstance(exc, httpx.HTTPStatusError):
        return f"HTTP {exc.response.status_code}"
    return type(exc).__name__


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", nargs="+", choices=SOURCES, default=list(SOURCES))
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)

    if config.is_demo():
        log.error("APP_ENV=demo never calls the source APIs. Use invest_intel.synthetic.generate.")
        return 2

    run_id = uuid.uuid4().hex
    failed: list[str] = []
    alerts: list[str] = []
    threshold = health.alert_days()
    with db.connect() as conn:
        bronze.ensure_tables(conn)
        for source in (s for s in SOURCES if s in args.source):
            try:
                not_found = 0
                if source == "airtable":
                    tables = airtable.fetch()
                elif source == "robo_advisor":
                    tables = robo_advisor.fetch()
                else:
                    tables, not_found = eodhd.fetch(conn)
                for table, rows in tables.items():
                    inserted = bronze.load(conn, table, rows, run_id)
                    log.info("%s: %d fetched, %d new or changed", table, len(rows), inserted)
                if not_found:
                    # The rows above are committed; only the run's status turns red. A count,
                    # not the symbols: a ticker in a public log would reveal a holding.
                    failed.append(source)
                    log.error(
                        "%s: %d symbol(s) not found (HTTP 404); check eodhd_symbol in Airtable",
                        source,
                        not_found,
                    )
            except Exception as exc:  # noqa: BLE001 - one source failing must not block the rest
                conn.rollback()
                failed.append(source)
                log.error("%s failed: %s", source, _describe(exc))
            health.record(conn, run_id, source, ok=source not in failed)

        today = datetime.now(UTC).date()
        for source in failed:
            days = health.failing_days(health.runs(conn, source), today)
            if days >= threshold:
                alerts.append(source)
                log.error("%s has failed for %d day(s) in a row", source, days)
            else:
                # A GitHub annotation: shown on the run, without failing it.
                print(
                    f"::warning::{source} failed, day {days} of {threshold} before alerting",
                    flush=True,
                )
    return 1 if alerts else 0


if __name__ == "__main__":
    sys.exit(main())
