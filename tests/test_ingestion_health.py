from contextlib import contextmanager
from datetime import UTC, date, datetime

import pytest

from invest_intel.ingestion import health, run

TODAY = date(2026, 12, 28)


def _now() -> datetime:
    """Now in UTC without a zone, as health.runs returns it, so the test passes near midnight."""
    return datetime.now(UTC).replace(tzinfo=None)


def _at(day: int, hour: int = 5) -> datetime:
    return datetime(2026, 12, day, hour)


def test_no_runs_or_a_working_last_run_is_not_failing():
    assert health.failing_days([], TODAY) == 0
    assert health.failing_days([(_at(27), False), (_at(28), True)], TODAY) == 0


def test_counts_the_calendar_days_of_the_current_streak():
    runs = [(_at(25), True), (_at(26), False), (_at(27), False), (_at(28), False)]
    assert health.failing_days(runs[:2], date(2026, 12, 26)) == 1
    assert health.failing_days(runs[:3], date(2026, 12, 27)) == 2
    assert health.failing_days(runs, TODAY) == 3


def test_reruns_on_the_same_day_add_nothing():
    runs = [(_at(27), True), (_at(28, 5), False), (_at(28, 9), False), (_at(28, 12), False)]
    assert health.failing_days(runs, TODAY) == 1


def test_a_rerun_that_works_ends_the_streak_and_a_later_failure_starts_again():
    runs = [(_at(26), False), (_at(27, 5), False), (_at(27, 9), True), (_at(28), False)]
    assert health.failing_days(runs, TODAY) == 1


def test_with_no_success_recorded_the_streak_starts_at_the_first_failure():
    assert health.failing_days([(_at(28), False)], TODAY) == 1
    assert health.failing_days([(_at(26), False), (_at(28), False)], TODAY) == 3


def test_alert_days_comes_from_the_environment(monkeypatch):
    monkeypatch.delenv("INGESTION_ALERT_DAYS", raising=False)
    assert health.alert_days() == health.DEFAULT_ALERT_DAYS
    monkeypatch.setenv("INGESTION_ALERT_DAYS", "5")
    assert health.alert_days() == 5


@pytest.fixture
def pipeline(monkeypatch):
    """run.main with every source stubbed: the robo-advisor fails, the rest load nothing."""
    monkeypatch.setenv("APP_ENV", "prod")
    monkeypatch.delenv("INGESTION_ALERT_DAYS", raising=False)

    class Conn:
        def rollback(self):
            pass

    @contextmanager
    def connect():
        yield Conn()

    def refuse():
        raise PermissionError("token for ES0000000001 refused")

    recorded = []
    monkeypatch.setattr(run.db, "connect", connect)
    monkeypatch.setattr(run.bronze, "ensure_tables", lambda conn: None)
    monkeypatch.setattr(run.airtable, "fetch", lambda: {})
    monkeypatch.setattr(run.eodhd, "fetch", lambda conn: ({}, 0))
    monkeypatch.setattr(run.robo_advisor, "fetch", refuse)
    monkeypatch.setattr(
        run.health, "record", lambda conn, run_id, source, ok: recorded.append((source, ok))
    )
    return recorded


def test_a_first_failure_passes_with_a_warning(pipeline, monkeypatch, capsys):
    monkeypatch.setattr(run.health, "runs", lambda conn, source: [(_now(), False)])
    assert run.main([]) == 0
    assert ("robo_advisor", False) in pipeline and ("airtable", True) in pipeline
    out = capsys.readouterr().out
    assert "::warning::robo_advisor failed, day 1 of 3 before alerting" in out
    assert "ES0000000001" not in out


def test_failing_for_the_alert_days_fails_the_run(pipeline, monkeypatch, caplog):
    monkeypatch.setenv("INGESTION_ALERT_DAYS", "1")
    monkeypatch.setattr(run.health, "runs", lambda conn, source: [(_now(), False)])
    assert run.main([]) == 1
    assert "robo_advisor has failed for 1 day(s) in a row" in caplog.text
    assert "ES0000000001" not in caplog.text
