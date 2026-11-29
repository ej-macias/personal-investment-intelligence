"""The time window filter shared by the pages with line charts."""

from __future__ import annotations

from datetime import date

import pandas as pd
import streamlit as st

import data

WINDOWS = {
    "1 month": pd.DateOffset(months=1),
    "6 months": pd.DateOffset(months=6),
    "1 year": pd.DateOffset(years=1),
    "All": None,
}
DEFAULT = "1 year"
# Streamlit forgets a widget's value when another page opens, so the choice is kept apart.
SAVED = "time_window"
WIDGET = "time_window_picker"


def start_date(window: str, last_day: date) -> date | None:
    """First day of the window ending on `last_day`. None means the complete history."""
    offset = WINDOWS[window]
    return None if offset is None else (pd.Timestamp(last_day) + -offset).date()


def clip(frame: pd.DataFrame, start: date | None) -> pd.DataFrame:
    """The rows from `start` on, including that day."""
    if start is None or frame.empty:
        return frame
    return frame[pd.to_datetime(frame["date_day"]) >= pd.Timestamp(start)]


def _save() -> None:
    # Clicking the selected option clears it: put it back, so one is always selected.
    if st.session_state[WIDGET] is None:
        st.session_state[WIDGET] = st.session_state[SAVED]
    else:
        st.session_state[SAVED] = st.session_state[WIDGET]


def picker() -> date | None:
    """Draw the filter and return the first day to show, counting back from the latest data."""
    st.session_state.setdefault(SAVED, DEFAULT)
    st.session_state[WIDGET] = st.session_state[SAVED]
    window = st.segmented_control("Time window", list(WINDOWS), key=WIDGET, on_change=_save)
    return start_date(window or DEFAULT, data.summary().get("date_day") or date.today())
