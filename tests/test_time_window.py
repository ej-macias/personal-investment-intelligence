from datetime import date

import pandas as pd
import pytest
from streamlit.testing.v1 import AppTest

import data
import time_window


@pytest.mark.parametrize(
    "window, last_day, expected",
    [
        ("1 month", date(2026, 11, 29), date(2026, 10, 29)),
        ("1 month", date(2026, 3, 31), date(2026, 2, 28)),
        ("6 months", date(2026, 8, 31), date(2026, 2, 28)),
        ("1 year", date(2024, 2, 29), date(2023, 2, 28)),
        ("All", date(2026, 11, 29), None),
    ],
)
def test_windows_use_calendar_months(window, last_day, expected):
    assert time_window.start_date(window, last_day) == expected


def test_clip_includes_the_first_day():
    days = [date(2026, 1, 1), date(2026, 1, 2), date(2026, 1, 3)]
    frame = pd.DataFrame({"date_day": days})
    assert time_window.clip(frame, days[1])["date_day"].tolist() == days[1:]
    assert len(time_window.clip(frame, None)) == 3


def test_clip_accepts_an_empty_frame():
    assert time_window.clip(pd.DataFrame(), date(2026, 1, 1)).empty


def _two_pages():
    import streamlit as st

    import time_window

    page = st.radio("Page", ["first", "second", "no filter"])
    if page != "no filter":
        st.title(page)
        st.text(str(time_window.picker()))


@pytest.fixture
def app(monkeypatch):
    monkeypatch.setattr(data, "summary", lambda: {"date_day": date(2026, 11, 29)})
    return AppTest.from_function(_two_pages).run()


def test_starts_with_one_year(app):
    assert not app.exception
    assert app.text[0].value == "2025-11-29"


def test_choice_survives_a_page_without_the_filter(app):
    app.button_group[0].set_value("1 month").run()
    assert app.text[0].value == "2026-10-29"
    app.radio[0].set_value("no filter").run()
    app.radio[0].set_value("second").run()
    assert not app.exception
    assert app.text[0].value == "2026-10-29"


def test_clearing_the_choice_keeps_it(app):
    app.button_group[0].set_value("6 months").run()
    app.button_group[0].set_value(None).run()
    assert not app.exception
    assert app.text[0].value == "2026-05-29"
    assert app.session_state[time_window.WIDGET] == "6 months"
