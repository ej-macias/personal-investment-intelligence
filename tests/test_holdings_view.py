import pandas as pd
import pytest

from holdings_view import (
    AT_A_LOSS,
    BREAK_EVEN,
    IN_PROFIT,
    NOT_SET,
    UNCLASSIFIED,
    euros,
    filter_holdings,
    group_holdings,
    last_updated,
    prepare,
    profit_or_loss,
)


def _returns() -> pd.DataFrame:
    return pd.DataFrame(
        {
            "isin": ["A", "B", "C", "D"],
            "asset_class": ["Equity", "Equity", "Crypto", None],
            "instrument_type": ["ETF", "ETF", "Crypto", "Pension plan"],
            "platform": ["Broker", "Robo-advisor", "Crypto wallet", "Robo-advisor"],
            "region": ["Global", "Europe", "Global", ""],
            "liquidity": ["Immediate", "Immediate", "Immediate", "Restricted"],
            "risk_level": [4, 4, 7, None],
            "market_value": [1100.0, 950.0, 300.0, 500.0],
            "total_gain": [100.0, -50.0, 100.0, 0.0],
            "net_invested": [1000.0, 1000.0, 200.0, 500.0],
            "total_bought": [1000.0, 1000.0, 200.0, 500.0],
        }
    )


def test_profit_or_loss_labels():
    assert profit_or_loss(12.5) == IN_PROFIT
    assert profit_or_loss(-0.02) == AT_A_LOSS
    assert profit_or_loss(0.004) == BREAK_EVEN


def test_missing_classifications_get_a_label():
    holdings = prepare(_returns())
    row = holdings.set_index("isin").loc["D"]
    assert row["asset_class"] == UNCLASSIFIED
    assert row["region"] == UNCLASSIFIED
    assert row["risk_level"] == NOT_SET
    assert holdings.set_index("isin").loc["A", "risk_level"] == "4"


def test_empty_selections_keep_every_holding():
    holdings = prepare(_returns())
    assert len(filter_holdings(holdings, {"region": [], "platform": []})) == 4


def test_selections_combine_across_dimensions():
    holdings = prepare(_returns())
    kept = filter_holdings(
        holdings, {"instrument_type": ["ETF", "Crypto"], "profit_or_loss": [IN_PROFIT]}
    )
    assert list(kept["isin"]) == ["A", "C"]


def test_group_return_is_gain_over_money_bought():
    grouped = group_holdings(prepare(_returns()), "instrument_type").set_index("group")
    # ETF: (100 - 50) / 2000, not the average of +10% and -5%.
    assert grouped.loc["ETF", "return_pct"] == pytest.approx(0.025)
    assert grouped.loc["ETF", "holdings"] == 2
    assert grouped.loc["ETF", "market_value"] == pytest.approx(2050.0)


def test_group_shares_add_up_and_largest_comes_first():
    grouped = group_holdings(prepare(_returns()), "liquidity")
    assert grouped["share"].sum() == pytest.approx(1.0)
    assert grouped["group"].iloc[0] == "Immediate"


def test_group_with_nothing_bought_has_no_return():
    returns = _returns()
    returns["total_bought"] = 0.0
    grouped = group_holdings(prepare(returns), "platform")
    assert grouped["return_pct"].isna().all()


def test_euros_puts_the_sign_first():
    assert euros(-50.4) == "-€50"
    assert euros(1234.5) == "€1,234"
    assert euros(-0.2) == "€0"


def test_last_updated_shows_the_latest_load_in_local_time():
    history = pd.DataFrame(
        {
            "date_day": ["2026-12-19", "2026-12-20", "2026-12-21"],
            "price_loaded_at": [
                pd.Timestamp("2026-12-19 06:15", tz="UTC"),
                pd.Timestamp("2026-12-21 06:15", tz="UTC"),
                None,
            ],
        }
    )
    assert last_updated(history) == "21 Dec 2026, 07:15 CET"


def test_last_updated_is_none_without_a_loaded_price():
    assert last_updated(pd.DataFrame({"price_loaded_at": [None, None]})) is None
    assert last_updated(pd.DataFrame()) is None
