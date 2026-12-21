"""Filter the holdings table and group it by one dimension, for the Investment explorer.

Plain pandas, no Streamlit, so the arithmetic is tested on its own.
"""

from __future__ import annotations

import pandas as pd

IN_PROFIT = "In profit"
AT_A_LOSS = "At a loss"
BREAK_EVEN = "Break-even"
UNCLASSIFIED = "Unclassified"
NOT_SET = "Not set"

# Label shown in the page -> column of the prepared table.
DIMENSIONS = {
    "Asset class": "asset_class",
    "Type": "instrument_type",
    "Platform": "platform",
    "Region": "region",
    "Liquidity": "liquidity",
    "Risk": "risk_level",
    "Profit or loss": "profit_or_loss",
}

_SUMMED = ["market_value", "total_gain", "net_invested", "total_bought"]

# The app runs on UTC servers; times are shown where the owner lives.
LOCAL_TIME = "Europe/Madrid"


def last_updated(history: pd.DataFrame) -> str | None:
    """When the price behind a holding's latest value was loaded, in local time.

    None when no day has a loaded price, such as a position still valued at cost.
    """
    if "price_loaded_at" not in history:
        return None
    loaded = pd.to_datetime(history["price_loaded_at"], utc=True).dropna()
    if loaded.empty:
        return None
    moment = loaded.max().tz_convert(LOCAL_TIME)
    return f"{moment.day} {moment:%b %Y, %H:%M %Z}"


def profit_or_loss(gain: float) -> str:
    """Whether a holding has made money so far. Rounded to the cent, so €0.004 is even."""
    cents = round(gain * 100) if pd.notna(gain) else 0
    if cents > 0:
        return IN_PROFIT
    if cents < 0:
        return AT_A_LOSS
    return BREAK_EVEN


def euros(amount: float) -> str:
    """Whole euros with the sign in front: -€50, not €-50."""
    return f"{'-' if round(amount) < 0 else ''}€{abs(amount):,.0f}"


def _risk_label(risk: object) -> str:
    return NOT_SET if pd.isna(risk) else str(int(risk))


def prepare(returns: pd.DataFrame) -> pd.DataFrame:
    """Add profit_or_loss and give every dimension a label, so no holding falls out of a filter."""
    prepared = returns.copy()
    prepared["profit_or_loss"] = prepared["total_gain"].map(profit_or_loss)
    prepared["risk_level"] = prepared["risk_level"].map(_risk_label)
    for column in DIMENSIONS.values():
        if column not in ("risk_level", "profit_or_loss"):
            prepared[column] = prepared[column].fillna(UNCLASSIFIED).replace("", UNCLASSIFIED)
    return prepared


def options(holdings: pd.DataFrame, column: str) -> list[str]:
    """The values present in a column, in a stable order."""
    return sorted(holdings[column].unique())


def filter_holdings(holdings: pd.DataFrame, selections: dict[str, list[str]]) -> pd.DataFrame:
    """Keep the rows matching every selection; an empty selection does not filter."""
    keep = pd.Series(True, index=holdings.index)
    for column, values in selections.items():
        if values:
            keep &= holdings[column].isin(values)
    return holdings[keep]


def group_holdings(holdings: pd.DataFrame, column: str) -> pd.DataFrame:
    """One row per value of column: holdings counted, money summed, return on the money put in.

    The return is the group's gain over the group's money bought, the same definition as a
    single holding's, not an average of the holdings' returns.
    """
    grouped = (
        holdings.groupby(column, dropna=False)
        .agg(holdings=("isin", "size"), **{name: (name, "sum") for name in _SUMMED})
        .reset_index()
        .rename(columns={column: "group"})
    )
    bought = grouped["total_bought"].where(grouped["total_bought"] != 0)
    grouped["return_pct"] = grouped["total_gain"] / bought
    total = grouped["market_value"].sum()
    grouped["share"] = grouped["market_value"] / total if total else float("nan")
    return grouped.sort_values("market_value", ascending=False, ignore_index=True)
