import streamlit as st

import chart_colors
import data
import line_charts
import time_window

st.title("Investment explorer")

returns = data.returns()
if returns.empty:
    st.info("No holdings yet.")
    st.stop()

st.dataframe(
    returns[
        [
            "instrument_name",
            "asset_class",
            "instrument_type",
            "platform",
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
        "market_value": st.column_config.NumberColumn("Value", format="€%.0f"),
        "total_gain": st.column_config.NumberColumn("Gain", format="€%.0f"),
        "return_pct": st.column_config.NumberColumn("Return", format="percent"),
        "yearly_fee": st.column_config.NumberColumn("Yearly fee", format="€%.0f"),
    },
)
if returns["yearly_fee"].notna().any():
    st.caption(
        f"Yearly fund fees: €{returns['yearly_fee'].sum():,.0f} at today's values, "
        "for the funds whose fee (ter) is recorded in Airtable."
    )

names = returns.drop_duplicates("isin").set_index("isin")["instrument_name"].fillna("").to_dict()
isin = st.selectbox("Instrument", list(names), format_func=lambda i: names[i] or i)

history = time_window.clip(data.position_history(isin), time_window.picker())

st.subheader("Value vs. money invested")
VALUES = {"market_value": "Market value", "net_invested": "Money invested"}
if line_charts.has_values(history, list(VALUES)):
    st.altair_chart(
        line_charts.line_chart(history, VALUES, line_charts.MONEY, chart_colors.theme())
    )
    st.caption("The euro axis may not start at zero.")
else:
    st.info("No values in this time window.")

st.subheader("Price")
if line_charts.has_values(history, ["close_price"]):
    st.altair_chart(
        line_charts.line_chart(
            history, {"close_price": "Price"}, line_charts.PRICE, chart_colors.theme()
        )
    )
    st.caption("The euro axis may not start at zero.")
else:
    st.info("No prices in this time window.")

st.subheader("Transactions")
st.dataframe(
    data.transactions(isin)[
        ["trade_date", "transaction_type", "quantity", "price", "amount", "account_id"]
    ],
    hide_index=True,
)
