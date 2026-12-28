from datetime import date

import pandas as pd

from freshness import INTRO, MAX_PRICE_AGE_DAYS, instrument_warning, obsolete, warning_text

OLD = MAX_PRICE_AGE_DAYS + 1


def _holding(name, platform, age, market_value=100.0, isin=None):
    return {
        "isin": isin or name,
        "instrument_name": name,
        "platform": platform,
        "market_value": market_value,
        "price_age_days": age,
        "price_date": None if age is None else date(2026, 12, 28) - pd.Timedelta(days=age),
    }


def _returns(*holdings):
    return pd.DataFrame([_holding(*h) if isinstance(h, tuple) else h for h in holdings])


def test_a_whole_platform_behind_is_one_line():
    returns = _returns(("Fund A", "Broker", OLD), ("Fund B", "Broker", OLD), ("Fund C", "Robo", 0))
    assert obsolete(returns) == [f"Broker: market values are {OLD} days old"]


def test_different_ages_on_a_platform_show_a_range():
    returns = _returns(("Fund A", "Broker", OLD), ("Fund B", "Broker", OLD + 2))
    assert obsolete(returns) == [f"Broker: market values are {OLD}–{OLD + 2} days old"]


def test_one_holding_behind_names_the_holding():
    returns = _returns(("Fund A", "Broker", OLD), ("Fund B", "Broker", 1))
    assert obsolete(returns) == [f"Fund A (Broker): market value is {OLD} days old"]


def test_the_limit_itself_does_not_warn():
    assert obsolete(_returns(("Fund A", "Broker", MAX_PRICE_AGE_DAYS))) == []


def test_values_at_cost_and_closed_holdings_are_ignored():
    returns = _returns(
        ("Startup", "Crowdfunding", None),
        _holding("Sold Fund", "Broker", OLD, market_value=0.0),
        ("Fund B", "Broker", 1),
    )
    assert obsolete(returns) == []


def test_nothing_to_warn_about_without_holdings():
    assert obsolete(pd.DataFrame()) == []
    assert warning_text([]) == ""


def test_warning_text_lists_the_lines():
    text = warning_text(["Broker: market values are 6 days old"])
    assert text.startswith(INTRO)
    assert text.endswith("\n- Broker: market values are 6 days old")


def test_instrument_warning_gives_age_and_price_date():
    returns = _returns(_holding("Fund A", "Broker", OLD, isin="IE01"), ("Fund B", "Broker", 1))
    assert instrument_warning(returns, "IE01") == (
        f"This market value is {OLD} days old: its price source hasn't updated since 22 Dec 2026."
    )
    assert instrument_warning(returns, "Fund B") is None
    assert instrument_warning(pd.DataFrame(), "IE01") is None
