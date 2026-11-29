import pandas as pd
import pytest

import line_charts
import risk_charts
from chart_colors import TWO_LINES

SERIES = {"market_value": "Market value", "net_invested": "Money invested"}


def _frame(days: int = 10, **columns) -> pd.DataFrame:
    dates = pd.date_range("2026-01-01", periods=days).date
    values = columns or {
        "market_value": [1000.0 + day for day in range(days)],
        "net_invested": [900.0] * days,
    }
    return pd.DataFrame({"date_day": dates, **values})


def _layers(chart, mark: str) -> list[dict]:
    return [layer for layer in chart.to_dict()["layer"] if layer["mark"]["type"] == mark]


def _line(chart) -> dict:
    return _layers(chart, "line")[0]["encoding"]


def _labels(chart) -> list[str]:
    spec = chart.to_dict()
    return [spec["datasets"][layer["data"]["name"]][0]["label"] for layer in _layers(chart, "text")]


@pytest.mark.parametrize("theme", ["light", "dark"])
def test_colors_and_names_are_fixed(theme):
    chart = line_charts.line_chart(_frame(), SERIES, line_charts.MONEY, theme)
    color = _line(chart)["color"]
    assert color["scale"] == {"domain": list(SERIES.values()), "range": TWO_LINES[theme]}
    assert color["legend"]["orient"] == "top"


def test_a_single_line_has_no_legend():
    frame = _frame(close_price=[12.0] * 10)
    chart = line_charts.line_chart(frame, {"close_price": "Price"}, line_charts.PRICE)
    assert _line(chart)["color"]["legend"] is None
    assert _labels(chart) == ["€12.00"]


def test_money_axis_fits_the_values():
    chart = line_charts.line_chart(_frame(), SERIES, line_charts.MONEY)
    low, high = _line(chart)["y"]["scale"]["domain"]
    assert 800 < low < 900 and 1009 < high < 1100


def test_return_axis_includes_and_marks_zero():
    frame = _frame(portfolio_return=[0.05 + day / 100 for day in range(10)])
    chart = line_charts.line_chart(
        frame, {"portfolio_return": "Portfolio"}, line_charts.RETURN, include_zero=True
    )
    low, high = _line(chart)["y"]["scale"]["domain"]
    assert low < 0 < high
    assert len(_layers(chart, "rule")) == 2
    assert "'0%'" in _line(chart)["y"]["axis"]["labelExpr"]


@pytest.mark.parametrize("days, expected", [(1, "%-d %b"), (94, "%-d %b"), (95, "%b %Y")])
def test_date_labels_follow_the_days_shown(days, expected):
    chart = line_charts.line_chart(_frame(days), SERIES, line_charts.MONEY)
    assert _line(chart)["x"]["axis"]["format"] == expected


@pytest.mark.parametrize(
    "days, expected",
    [
        (3, {"interval": "day", "step": 1}),
        (31, 6),
        (184, {"interval": "month", "step": 1}),
        (366, {"interval": "month", "step": 2}),
        (1300, {"interval": "month", "step": 6}),
        (4000, {"interval": "month", "step": 12}),
    ],
)
def test_date_labels_do_not_repeat(days, expected):
    axis = line_charts._date_axis(pd.Series(pd.date_range("2016-01-01", periods=days)))
    assert axis.to_dict()["tickCount"] == expected


@pytest.mark.parametrize("value", [0.0, 100.0])
def test_flat_and_one_point_data_have_a_range(value):
    for days in (1, 10):
        frame = _frame(days, close_price=[value] * days)
        chart = line_charts.line_chart(frame, {"close_price": "Price"}, line_charts.PRICE)
        low, high = _line(chart)["y"]["scale"]["domain"]
        assert low <= value < high


def test_missing_values_leave_a_gap_and_the_last_available_value_is_labelled():
    frame = _frame(
        4, market_value=[100.0, None, 120.0, None], net_invested=[90.0, 90.0, 90.0, 95.0]
    )
    chart = line_charts.line_chart(frame, SERIES, line_charts.MONEY)
    spec = chart.to_dict()
    drawn = spec["datasets"][_layers(chart, "line")[0]["data"]["name"]]
    assert [row["value"] for row in drawn if row["series"] == "Market value"][1] is None
    guide = _layers(chart, "rule")[0]
    readout = spec["datasets"][guide["data"]["name"]]
    assert readout[1]["text_0"] == "–"
    assert readout[1]["text_1"] == "€90"
    assert _labels(chart) == ["€120", "€95"]


def test_values_that_are_all_missing_are_detected():
    assert not line_charts.has_values(_frame(3, close_price=[None] * 3), ["close_price"])
    assert not line_charts.has_values(pd.DataFrame(), ["close_price"])


def test_value_formats():
    assert line_charts.MONEY.text(-1234.4) == "-€1,234"
    assert line_charts.PRICE.text(12.5) == "€12.50"
    assert line_charts.RETURN.text(0.042) == "+4.2%"


@pytest.mark.parametrize("risk, bands", [({"risk_min": 3, "risk_max": 4}, 1), ({}, 0)])
def test_risk_keeps_its_scale_and_optional_range(risk, bands):
    chart = risk_charts.over_time(_frame(avg_risk=[3.42] * 10), risk)
    assert _line(chart)["y"]["scale"]["domain"] == [1, 7]
    assert len(_layers(chart, "rect")) == bands
    assert _labels(chart) == ["3.42"]
