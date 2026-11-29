"""The look shared by every line chart: lines, hover guide and latest values."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

import altair as alt
import pandas as pd

from allocation_chart import BACKGROUNDS
from chart_colors import GRID, INK, MUTED, TWO_LINES

HEIGHT = 320
# Up to about three months the dates need the day; beyond that, month and year are enough.
MAX_DAYS_WITH_DAY_LABELS = 93


@dataclass(frozen=True)
class Format:
    """How a chart writes its values, in labels and tooltips (text) and on the axis."""

    text: Callable[[float], str]
    axis: dict[str, Any] = field(default_factory=dict)


def _euros(decimals: int) -> Format:
    return Format(
        text=lambda value: f"{'-' if value < 0 else ''}€{abs(value):,.{decimals}f}",
        axis={
            "labelExpr": "(datum.value < 0 ? '-€' : '€') + "
            f"format(abs(datum.value), ',.{decimals}f')",
            "tickMinStep": 10**-decimals,
        },
    )


MONEY = _euros(0)
PRICE = _euros(2)
RETURN = Format(
    text=lambda value: f"{value:+.1%}",
    axis={
        "labelExpr": "datum.value === 0 ? '0%' : format(datum.value, '+.1~%')",
        "tickMinStep": 0.001,
    },
)


def prepare(frame: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    """Dates and numbers ready to draw, without the days where every value is missing."""
    if frame.empty:
        return pd.DataFrame(columns=["date_day", *columns])
    rows = frame[["date_day", *columns]].assign(
        date_day=pd.to_datetime(frame["date_day"]),
        **{column: pd.to_numeric(frame[column]) for column in columns},
    )
    return rows.dropna(subset=columns, how="all").sort_values("date_day", ignore_index=True)


def has_values(frame: pd.DataFrame, columns: list[str]) -> bool:
    return not prepare(frame, columns).empty


def _domain(values: pd.Series, include_zero: bool) -> list[float]:
    """The range of the values plus some room for the labels, so the movements fill the chart."""
    low, high = float(values.min()), float(values.max())
    if include_zero:
        low, high = min(low, 0.0), max(high, 0.0)
    room = (high - low) * 0.12 or abs(high) * 0.01 or 0.01
    # Amounts that are never negative do not need a negative axis.
    floor = 0.0 if low >= 0 and not include_zero else float("-inf")
    return [max(low - room, floor), high + room]


def _date_axis(days: pd.Series) -> alt.Axis:
    span = (days.max() - days.min()).days
    tick_count: int | alt.TimeIntervalStep = 6
    if span < 6:
        # Automatic ticks would fall within a day and repeat its label.
        tick_count = alt.TimeIntervalStep(interval="day", step=1)
    elif span > MAX_DAYS_WITH_DAY_LABELS:
        # Whole months, so no label repeats, and about six of them.
        months = span / 30
        step = next((step for step in (1, 2, 3, 6) if months / step <= 8), 12)
        tick_count = alt.TimeIntervalStep(interval="month", step=step)
    return alt.Axis(
        title=None,
        grid=False,
        format="%-d %b" if span <= MAX_DAYS_WITH_DAY_LABELS else "%b %Y",
        tickCount=tick_count,
        labelOverlap=True,
        labelFlush=True,
    )


def layers(
    frame: pd.DataFrame,
    series: dict[str, str],
    value_format: Format,
    scale: alt.Scale,
    theme: str = "light",
) -> list[alt.Chart]:
    """The layers of a line chart. `series` maps one or two columns to their names, main first."""
    mode = theme if theme in TWO_LINES else "light"
    rows = prepare(frame, list(series))
    names = list(series.values())

    x = alt.X("date_day:T", axis=_date_axis(rows["date_day"]))
    axis = {
        "title": None,
        "grid": True,
        "gridColor": GRID[mode],
        "domain": False,
        "ticks": False,
        "tickCount": 5,
    }
    y = alt.Y("value:Q", scale=scale, axis=alt.Axis(**(axis | value_format.axis)))
    legend = alt.Legend(
        title=None, orient="top", symbolType="stroke", symbolStrokeWidth=3, labelLimit=260
    )
    color = alt.Color(
        "series:N",
        sort=None,
        scale=alt.Scale(domain=names, range=TWO_LINES[mode][: len(names)]),
        legend=legend if len(names) > 1 else None,
    )
    dot = {"filled": True, "size": 80, "opacity": 1, "stroke": BACKGROUNDS[mode], "strokeWidth": 2}

    long = rows.rename(columns=series).melt("date_day", names, "series", "value")
    lines = (
        alt.Chart(long)
        .mark_line(strokeWidth=2, strokeJoin="round", strokeCap="round")
        .encode(x=x, y=y, color=color)
    )

    # A fixed name keeps the chart the same between reruns, so it is not drawn again.
    hover = alt.selection_point(
        name="hover",
        fields=["date_day"],
        nearest=True,
        on="pointerover",
        clear="pointerout",
        empty=False,
    )
    texts = {f"text_{index}": column for index, column in enumerate(series)}
    readout = rows[["date_day"]].assign(
        day=[f"{day.day} {day:%b %Y}" for day in rows["date_day"]],
        **{
            text: ["–" if pd.isna(value) else value_format.text(value) for value in rows[column]]
            for text, column in texts.items()
        },
    )
    guide = (
        alt.Chart(readout)
        .mark_rule(color=MUTED, strokeWidth=1)
        .encode(
            x=x,
            opacity=alt.condition(hover, alt.value(1), alt.value(0)),
            tooltip=[
                alt.Tooltip("day:N", title="Date"),
                *(alt.Tooltip(f"{text}:N", title=series[column]) for text, column in texts.items()),
            ],
        )
        .add_params(hover)
    )
    hover_dots = (
        alt.Chart(long.dropna(subset=["value"]))
        .mark_point(**dot)
        .encode(x=x, y=y, color=color)
        .transform_filter(hover)
    )

    latest = long.dropna(subset=["value"]).groupby("series", sort=False).tail(1)
    latest = latest.sort_values("value", ascending=False).assign(
        label=lambda ends: ends["value"].map(value_format.text)
    )
    latest_dots = alt.Chart(latest).mark_point(**dot).encode(x=x, y=y, color=color)
    # Right of the dots, where no line runs through them; the plot shrinks to make room. With
    # two, the higher value sits a little up and the lower one a little down, so they never
    # collide.
    offsets = (0,) if len(latest) == 1 else (-8, 8)
    labels = [
        alt.Chart(latest.iloc[[position]])
        .mark_text(
            align="left",
            baseline="middle",
            dx=10,
            dy=dy,
            fontSize=13,
            fontWeight="bold",
            color=INK[mode],
        )
        .encode(x=x, y=y, text="label:N")
        for position, dy in enumerate(offsets)
    ]
    return [lines, hover_dots, latest_dots, *labels, guide]


def line_chart(
    frame: pd.DataFrame,
    series: dict[str, str],
    value_format: Format,
    theme: str = "light",
    include_zero: bool = False,
) -> alt.LayerChart:
    """A line chart fitted to its values. `include_zero` keeps 0 in view and marks it."""
    values = prepare(frame, list(series))[list(series)].stack()
    scale = alt.Scale(domain=_domain(values, include_zero), nice=True, zero=False)
    chart_layers = layers(frame, series, value_format, scale, theme)
    if include_zero:
        baseline = (
            alt.Chart(pd.DataFrame([{"value": 0}]))
            .mark_rule(color=MUTED, strokeWidth=1)
            .encode(y=alt.Y("value:Q", scale=scale))
        )
        chart_layers.insert(0, baseline)
    return alt.layer(*chart_layers).properties(height=HEIGHT)
