import streamlit as st

import chart_colors
import data
import freshness
import holdings_view
import line_charts
import time_window

st.title("Investment explorer")

returns = data.returns()
if returns.empty:
    st.info("No holdings yet.")
    st.stop()
if warning := freshness.warning_text(freshness.obsolete(returns)):
    st.warning(warning)

holdings = holdings_view.prepare(returns)
MONEY = "€%.0f"

with st.expander("Filter"):
    selections = {
        column: st.multiselect(label, holdings_view.options(holdings, column), placeholder="All")
        for label, column in holdings_view.DIMENSIONS.items()
    }
shown = holdings_view.filter_holdings(holdings, selections)
st.caption(
    f"{len(shown)} of {len(holdings)} holdings · €{shown['market_value'].sum():,.0f} value · "
    f"{holdings_view.euros(shown['total_gain'].sum())} gain"
)
if shown.empty:
    st.info("No holdings match these filters.")
    st.stop()

group_by = (
    st.segmented_control("Group by", ["None", *holdings_view.DIMENSIONS], default="None") or "None"
)

if group_by == "None":
    st.dataframe(
        shown[
            [
                "instrument_name",
                "asset_class",
                "instrument_type",
                "platform",
                "region",
                "liquidity",
                "risk_level",
                "market_value",
                "total_gain",
                "return_pct",
                "yearly_fee",
            ]
        ],
        hide_index=True,
        column_config={
            "instrument_name": "Instrument",
            "asset_class": "Asset class",
            "instrument_type": "Type",
            "platform": "Platform",
            "region": "Region",
            "liquidity": "Liquidity",
            "risk_level": "Risk",
            "market_value": st.column_config.NumberColumn("Value", format=MONEY),
            "total_gain": st.column_config.NumberColumn("Gain", format=MONEY),
            "return_pct": st.column_config.NumberColumn("Return", format="percent"),
            "yearly_fee": st.column_config.NumberColumn("Yearly fee", format=MONEY),
        },
    )
else:
    grouped = holdings_view.group_holdings(shown, holdings_view.DIMENSIONS[group_by])
    st.dataframe(
        grouped[["group", "holdings", "market_value", "share", "total_gain", "return_pct"]],
        hide_index=True,
        column_config={
            "group": group_by,
            "holdings": st.column_config.NumberColumn("Holdings", format="%d"),
            "market_value": st.column_config.NumberColumn("Value", format=MONEY),
            "share": st.column_config.NumberColumn("Share", format="percent"),
            "total_gain": st.column_config.NumberColumn("Gain", format=MONEY),
            "return_pct": st.column_config.NumberColumn("Return", format="percent"),
        },
    )
    st.caption("Return: the group's gain over the money put into it.")
if shown["yearly_fee"].notna().any():
    st.caption(
        f"Yearly fund fees: €{shown['yearly_fee'].sum():,.0f} at today's values, "
        "for the funds whose fee (ter) is recorded in Airtable."
    )

names = shown.drop_duplicates("isin").set_index("isin")["instrument_name"].fillna("").to_dict()
isin = st.selectbox("Instrument", list(names), format_func=lambda i: names[i] or i)

full_history = data.position_history(isin)
# From the whole history, so the time window does not change it.
updated = holdings_view.last_updated(full_history)
axis_note = "The euro axis may not start at zero."
chart_caption = f"Last updated {updated} · {axis_note}" if updated else axis_note
history = time_window.clip(full_history, time_window.picker())
if instrument_warning := freshness.instrument_warning(returns, isin):
    st.warning(instrument_warning)

st.subheader("Value vs. money invested")
VALUES = {"market_value": "Market value", "net_invested": "Money invested"}
if line_charts.has_values(history, list(VALUES)):
    st.altair_chart(
        line_charts.line_chart(history, VALUES, line_charts.MONEY, chart_colors.theme())
    )
    st.caption(chart_caption)
else:
    st.info("No values in this time window.")

st.subheader("Price")
if line_charts.has_values(history, ["close_price"]):
    st.altair_chart(
        line_charts.line_chart(
            history, {"close_price": "Price"}, line_charts.PRICE, chart_colors.theme()
        )
    )
    st.caption(chart_caption)
else:
    st.info("No prices in this time window.")

st.subheader("Transactions")
st.dataframe(
    data.transactions(isin)[
        ["trade_date", "transaction_type", "quantity", "price", "amount", "account_id"]
    ],
    hide_index=True,
)
