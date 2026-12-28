"""Which market values rest on an old price, for the warnings on the pages.

When a price source fails, the pipeline still rebuilds and every holding keeps its last known
price, so the pages show a value that may be days old. These lines say which ones.

Plain pandas, no Streamlit, so the rules are tested on their own.
"""

from __future__ import annotations

import pandas as pd

# Beyond a weekend plus a holiday or a fund's late price: older than this, a source is behind.
MAX_PRICE_AGE_DAYS = 5

INTRO = "Some market values are out of date, because a price source hasn't updated:"


def _days(ages: pd.Series) -> str:
    low, high = int(ages.min()), int(ages.max())
    return f"{low} days" if low == high else f"{low}–{high} days"


def obsolete(returns: pd.DataFrame) -> list[str]:
    """One line per platform whose values are all old, otherwise one per old holding.

    Only open holdings with a price count: one valued at cost has no price to be late.
    """
    if returns.empty or "price_age_days" not in returns:
        return []
    priced = returns[(returns["market_value"] > 0) & returns["price_age_days"].notna()]
    priced = priced.assign(
        price_age_days=priced["price_age_days"].astype(int),
        platform=priced["platform"].fillna("Unknown platform"),
        name=priced["instrument_name"].fillna(priced["isin"]),
    )
    lines = []
    for platform, holdings in priced.groupby("platform", sort=True):
        old = holdings[holdings["price_age_days"] > MAX_PRICE_AGE_DAYS]
        if old.empty:
            continue
        if len(old) == len(holdings):
            lines.append(f"{platform}: market values are {_days(old['price_age_days'])} old")
            continue
        # The same instrument in two accounts of one platform is one holding here.
        for name, rows in old.groupby("name", sort=True):
            lines.append(
                f"{name} ({platform}): market value is {_days(rows['price_age_days'])} old"
            )
    return lines


def warning_text(lines: list[str]) -> str:
    """The lines as one markdown message, empty when there is nothing to warn about."""
    if not lines:
        return ""
    return "\n".join([INTRO, "", *(f"- {line}" for line in lines)])


def instrument_warning(returns: pd.DataFrame, isin: str) -> str | None:
    """A warning for one instrument whose value rests on an old price, else None."""
    if returns.empty or "price_age_days" not in returns:
        return None
    rows = returns[(returns["isin"] == isin) & (returns["market_value"] > 0)]
    age = rows["price_age_days"].max()
    if pd.isna(age) or age <= MAX_PRICE_AGE_DAYS:
        return None
    return (
        f"This market value is {int(age)} days old: its price source hasn't updated since "
        f"{pd.Timestamp(rows['price_date'].min()):%-d %b %Y}."
    )
