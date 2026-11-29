"""Colors shared by the line charts."""

import streamlit as st

# Blue for the main line, orange for what it is compared with.
TWO_LINES = {"light": ["#2a78d6", "#eb6834"], "dark": ["#3987e5", "#d95926"]}
INK = {"light": "#0b0b0b", "dark": "#f0efec"}
GRID = {"light": "#e1e0d9", "dark": "#2c2c2a"}
MUTED = "#898781"


def theme() -> str:
    """The app's current theme, falling back to light while it is not known yet."""
    current = st.context.theme.type
    return current if current in TWO_LINES else "light"
