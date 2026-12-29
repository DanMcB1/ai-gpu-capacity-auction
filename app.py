"""Streamlit UI for the GPU compute capacity auction demo."""

from __future__ import annotations

from decimal import Decimal

import altair as alt
import pandas as pd
import streamlit as st

from auction.clearing import (
    DEFAULT_BUYER_FEE_PCT,
    DEFAULT_PROVIDER_FEE_PCT,
    Order,
    Product,
    clear_all,
    curve_points,
    exchange_revenue,
)
from auction.ladder import LADDER, product_deposits
from auction.loader import load_orders
from api import ui as account_ui

st.set_page_config(page_title="GPU Capacity Auction (demo)", page_icon="⚖️", layout="wide")

st.markdown(
    """
<style>
  .block-container { padding-top: 1.3rem; max-width: 1280px; }
  .demo-banner {
    background: #fff6e5; border: 1px solid #e6d2a8; color: #5a4500;
    padding: 0.7rem 1rem; border-radius: 8px; font-size: 0.95rem; margin-bottom: 0.8rem;
  }
  div[data-testid="stMetric"] {
    background: #f3f5f8; border: 1px solid #d5dbe3; border-radius: 8px; padding: 0.5rem 0.8rem;
  }
</style>
""",
    unsafe_allow_html=True,
)


@st.cache_data
def sample_orders() -> list[Order]:
    return load_orders()


if "extra_orders" not in st.session_state:
    st.session_state.extra_orders = []

base = sample_orders()
products = sorted({o.product for o in base}, key=lambda p: p.key)

st.title("GPU Compute Capacity Auction")
st.markdown(
    '<div class="demo-banner"><b>Portfolio demo, not a real exchange.</b> '
    "Every participant, order, and price here is <b>sample data</b>. No real money moves, "
    "no real institution participates. Accounts and verification in this demo are simulated. University and regional data center "
    "sellers are fictional and show how idle academic or regional capacity could be listed.</div>",
    unsafe_allow_html=True,
)
st.caption(
    "Portfolio project #13 · uniform-price double auction · one clearing price per standardized product"
)

# ---------------- Page picker: market view or account pages ----------------
PAGES = ["Market view", "Sign up", "Log in", "My account", "Admin"]
_qp = st.query_params.get("page")
with st.sidebar:
    page = st.radio(
        "Page", PAGES, key="page",
        index=PAGES.index(_qp) if _qp in PAGES else 0,
    )
    account_ui.sidebar_account_box()
    st.divider()

if page != "Market view":
    account_ui.PAGES[page]()
    st.stop()

# ---------------- Sidebar: filters and a what-if order ----------------
with st.sidebar:
    st.header("Order book")
    hide_academic = st.checkbox(
        "Remove university / regional sellers",
        help="See what happens to price and volume if idle academic and regional capacity is not listed.",
    )
    st.divider()
    st.subheader("Exchange fees")
    provider_fee_pct = st.number_input(
        "Provider fee (%)", min_value=0.0, max_value=20.0,
        value=float(DEFAULT_PROVIDER_FEE_PCT), step=0.5, format="%.1f",
        help="Percent of each cleared contract's value, deducted from what sellers receive.",
    )
    buyer_fee_pct = st.number_input(
        "Buyer fee (%)", min_value=0.0, max_value=20.0,
        value=float(DEFAULT_BUYER_FEE_PCT), step=0.5, format="%.1f",
        help="Optional percent of each cleared contract's value, paid on top by buyers.",
    )
    st.caption(
        "Compute Exchange's real Dec 2026 auction charged providers 4% and buyers 0%. "
        "The defaults here (3% provider, 0% buyer) are illustrative."
    )
    st.divider()
    st.subheader("Add a what-if order")
    with st.form("add_order", clear_on_submit=False):
        p_key = st.selectbox("Product", [p.key for p in products])
        side = st.radio("Side", ["bid (buyer max)", "ask (seller min)"])
        price = st.number_input("Limit price (USD/GPU-hr)", min_value=0.01, value=5.00, step=0.05, format="%.2f")
        qty = st.number_input("Quantity (GPUs)", min_value=1, value=8, step=1)
        submitted = st.form_submit_button("Add order")
    if submitted:
        product = next(p for p in products if p.key == p_key)
        n = len(st.session_state.extra_orders) + 1
        try:
            st.session_state.extra_orders.append(
                Order(
                    order_id="W-%03d" % n,
                    side="bid" if side.startswith("bid") else "ask",
                    participant="What-if order (you)",
                    product=product,
                    price=Decimal(str(price)).quantize(Decimal("0.01")),
                    quantity=int(qty),
                    submitted_at="2026-12-02T23:%02d" % n,
                    seller_type="what-if" if side.startswith("ask") else "",
                )
            )
        except ValueError as exc:
            st.error(str(exc))
    if st.session_state.extra_orders:
        st.write("%d what-if order(s) added." % len(st.session_state.extra_orders))
        if st.button("Clear what-if orders"):
            st.session_state.extra_orders = []
            st.rerun()

orders = list(base)
if hide_academic:
    orders = [o for o in orders if o.seller_type not in ("university", "regional")]
orders += st.session_state.extra_orders

results = clear_all(orders)
if not results:
    st.warning("The order book is empty.")
    st.stop()

# ---------------- Market summary ----------------
st.subheader("Clearing results by product")
rows = []
for r in results:
    rows.append(
        {
            "Product": r.product.key,
            "Status": "Cleared" if r.cleared else "No cross",
            "Clearing price (USD/GPU-hr)": float(r.clearing_price) if r.cleared else None,
            "Traded (GPUs)": r.traded_qty,
            "Unfilled bid GPUs": sum(f.unfilled for f in r.bids),
            "Unfilled ask GPUs": sum(f.unfilled for f in r.asks),
            "Est. contract value (USD)": float(r.notional),
        }
    )
summary = pd.DataFrame(rows)
cleared = [r for r in results if r.cleared]
m1, m2, m3, m4 = st.columns(4)
m1.metric("Products in book", len(results))
m2.metric("Products cleared", len(cleared))
m3.metric("GPUs traded", sum(r.traded_qty for r in results))
m4.metric("Est. contract value", "$%s" % format(sum(r.notional for r in results), ",.0f"))
st.dataframe(
    summary,
    hide_index=True,
    width="stretch",
    column_config={
        "Clearing price (USD/GPU-hr)": st.column_config.NumberColumn(format="$%.2f"),
        "Est. contract value (USD)": st.column_config.NumberColumn(format="$%,.0f"),
    },
)
st.caption(
    "Estimated contract value = traded GPUs × clearing price × contract hours "
    "(spot = 1 hour, 1-month = 730 hours, 12-month = 8,784 hours). Sample math only."
)

# ---------------- Exchange revenue ----------------
revenue = exchange_revenue(results, Decimal(str(provider_fee_pct)), Decimal(str(buyer_fee_pct)))

st.divider()
st.subheader("Exchange revenue")
e1, e2, e3, e4 = st.columns(4)
e1.metric(
    "Exchange revenue (this auction)",
    "$%s" % format(revenue.exchange_revenue, ",.2f"),
    help="Provider fees + buyer fees across all cleared products.",
)
e2.metric("Cleared contract value", "$%s" % format(revenue.contract_value, ",.0f"))
e3.metric(
    "Net payout to sellers",
    "$%s" % format(revenue.seller_net, ",.0f"),
    help="Cleared contract value minus provider fees.",
)
e4.metric(
    "Buyers pay in total",
    "$%s" % format(revenue.buyer_total, ",.0f"),
    help="Cleared contract value plus buyer fees.",
)
rev_rows = []
filled_by_product = {r.product: r.traded_qty for r in results}
for pr in revenue.products:
    rev_rows.append(
        {
            "Product": pr.product.key,
            "GPUs filled": filled_by_product[pr.product],
            "Contract value (USD)": float(pr.contract_value),
            "Provider fee (USD)": float(pr.provider_fee),
            "Buyer fee (USD)": float(pr.buyer_fee),
            "Exchange revenue (USD)": float(pr.exchange_revenue),
            "Net to sellers (USD)": float(pr.seller_net),
        }
    )
st.dataframe(
    pd.DataFrame(rev_rows),
    hide_index=True,
    width="stretch",
    column_config={
        "Product": st.column_config.TextColumn(width="medium"),
        **{
            c: st.column_config.NumberColumn(format="$%,.2f")
            for c in (
                "Contract value (USD)", "Provider fee (USD)", "Buyer fee (USD)",
                "Exchange revenue (USD)", "Net to sellers (USD)",
            )
        },
    },
)
st.caption(
    "Contract value = clearing price × GPUs filled × term hours "
    "(spot = 1 illustrative hour, 1-month = 730 hours, 12-month = 8,784 hours). "
    "Exchange revenue = %s%% provider fee + %s%% buyer fee of each cleared contract. "
    "A product with no cross earns $0. Fees are illustrative; no real money moves."
    % (revenue.provider_fee_pct.normalize(), revenue.buyer_fee_pct.normalize())
)

# ---------------- Contract-length ladder ----------------
st.divider()
st.subheader("Contract-length ladder")
st.markdown(
    "Like electricity markets, the shorter the contract, the faster and more often the auction runs. "
    "Short spot capacity clears every few minutes with no deposit; long contracts are auctioned rarely, "
    "months ahead, with a deposit that grows with the commitment."
)
def _md(text: str) -> str:
    return text.replace("|", "/")


_ladder_md = [
    "| Contract length | Auction cadence | Bidding window | Delivery lead time | Interruptible? | Buyer deposit | Basis |",
    "| --- | --- | --- | --- | --- | --- | --- |",
]
for row in LADDER:
    _ladder_md.append(
        "| " + " | ".join(
            _md(v) for v in (
                row.contract_length,
                row.auction_cadence,
                row.bidding_window,
                row.delivery_lead_time,
                row.interruptible,
                "%d%%" % row.deposit_pct,
                "Illustrative" if row.illustrative else "Mirrors Compute Exchange",
            )
        ) + " |"
    )
st.markdown("\n".join(_ladder_md))
ladder_chart = pd.DataFrame(
    {
        "Contract length": [row.contract_length for row in LADDER],
        "Buyer deposit %": [float(row.deposit_pct) for row in LADDER],
        "order": list(range(len(LADDER))),
    }
)
st.altair_chart(
    alt.Chart(ladder_chart)
    .mark_bar(color="#1e3a5f")
    .encode(
        x=alt.X("Contract length:N", sort=alt.SortField("order"), title=None,
               axis=alt.Axis(labelAngle=-25)),
        y=alt.Y("Buyer deposit %:Q", title="Buyer deposit (% of contract)"),
        tooltip=["Contract length", "Buyer deposit %"],
    )
    .properties(height=230),
    width="stretch",
)
st.caption(
    "Only the 12-month row mirrors a real event: Compute Exchange's Dec 2, 2026 six-hour auction for "
    "12-month contracts starting April 1, 2027, where buyers put down 20% of contract value "
    "([Blockspace](https://blockspace.media/insight/compute-exchange-nvidia-gpu-auction/), "
    "[Compute Exchange](https://www.compute.exchange/blogs/how-the-gtc-dc-capacity-auction-works)). "
    "Every other row, including its deposit, is an illustrative design choice."
)

deposits = product_deposits(results)
st.markdown("**Buyer deposits for this sample auction**")
st.dataframe(
    pd.DataFrame(
        [
            {
                "Product": d.product_key,
                "Ladder row": d.ladder_row,
                "Contract value (USD)": float(d.contract_value),
                "Buyer deposit %": float(d.deposit_pct),
                "Buyer deposit (USD)": float(d.deposit),
            }
            for d in deposits
        ]
    ),
    hide_index=True,
    width="stretch",
    column_config={
        "Contract value (USD)": st.column_config.NumberColumn(format="$%,.2f"),
        "Buyer deposit %": st.column_config.NumberColumn(format="%.0f%%"),
        "Buyer deposit (USD)": st.column_config.NumberColumn(format="$%,.2f"),
    },
)
st.caption(
    "Buyer deposit = contract value × the deposit %% of the product's ladder row "
    "(spot = 0%%, 1-month = 10%%, 12-month = 20%%). Total buyer deposits: $%s. "
    "A deposit is held as security, not exchange revenue. Sample math only."
    % format(sum((d.deposit for d in deposits), Decimal("0")), ",.2f")
)

# ---------------- Per-product view ----------------
st.divider()
choice = st.selectbox("Inspect a product", [r.product.key for r in results], index=1)
res = next(r for r in results if r.product.key == choice)

left, right = st.container(), st.container()


def book_frame(fills, price_label):
    return pd.DataFrame(
        [
            {
                "Order": f.order.order_id,
                "Participant": f.order.participant,
                price_label: float(f.order.price),
                "GPUs": f.order.quantity,
                "Filled": f.filled,
                "Unfilled": f.unfilled,
                "Status": f.status,
            }
            for f in fills
        ]
    )


with left:
    st.markdown("#### Order book · " + choice)
    if res.cleared:
        st.success(
            "Cleared **%d GPUs** at **USD %s/GPU-hr** "
            "(midpoint of marginal bid %s and marginal ask %s)."
            % (res.traded_qty, res.clearing_price, res.marginal_bid, res.marginal_ask)
        )
    else:
        st.info("No cross: the best bid is below the best ask, so nothing trades and there is no clearing price.")
    b_col, a_col = st.container(), st.container()
    with b_col:
        st.markdown("**Bids** (buyers, highest first)")
        st.dataframe(
            book_frame(res.bids, "Max USD/GPU-hr"),
            hide_index=True, width="stretch", height=180,
            column_config={"Max USD/GPU-hr": st.column_config.NumberColumn(format="%.2f")},
        )
    with a_col:
        st.markdown("**Asks** (sellers, lowest first)")
        st.dataframe(
            book_frame(res.asks, "Min USD/GPU-hr"),
            hide_index=True, width="stretch", height=250,
            column_config={"Min USD/GPU-hr": st.column_config.NumberColumn(format="%.2f")},
        )

with right:
    st.markdown("#### Supply and demand")
    demand = pd.DataFrame(curve_points(res.bids))
    supply = pd.DataFrame(curve_points(res.asks))
    layers = []
    if not demand.empty:
        demand["curve"] = "Demand (bids)"
        layers.append(demand)
    if not supply.empty:
        supply["curve"] = "Supply (asks)"
        layers.append(supply)
    if layers:
        curves = pd.concat(layers)
        chart = (
            alt.Chart(curves)
            .mark_line(strokeWidth=3)
            .encode(
                x=alt.X("cum_qty:Q", title="Cumulative GPUs"),
                y=alt.Y("price:Q", title="USD/GPU-hr", scale=alt.Scale(zero=False)),
                color=alt.Color(
                    "curve:N",
                    title=None,
                    scale=alt.Scale(domain=["Demand (bids)", "Supply (asks)"], range=["#1e3a5f", "#c0392b"]),
                    legend=alt.Legend(orient="top"),
                ),
                tooltip=["curve", "cum_qty", "price"],
            )
        )
        if res.cleared:
            rule = (
                alt.Chart(pd.DataFrame({"price": [float(res.clearing_price)]}))
                .mark_rule(strokeDash=[6, 4], color="#2e7d32", strokeWidth=2)
                .encode(y="price:Q")
            )
            vline = (
                alt.Chart(pd.DataFrame({"cum_qty": [res.traded_qty]}))
                .mark_rule(strokeDash=[2, 3], color="#555")
                .encode(x="cum_qty:Q")
            )
            chart = chart + rule + vline
        st.altair_chart(chart.properties(height=300), width="stretch")
        st.caption(
            "Demand steps down from the highest bid; supply steps up from the lowest ask. "
            "The green dashed line is the clearing price; the dotted line is the traded quantity."
        )
    else:
        st.write("No orders for this product.")

with st.expander("How the clearing price is set"):
    st.markdown(
        """
1. Bids are ranked highest price first; asks lowest price first. Same price: earlier order first, then order id.
2. Match while the next bid's limit is at least the next ask's limit. Partial fills are allowed.
3. One price per product: the midpoint of the last matched bid and the last matched ask, rounded to the cent.
4. Unmatched quantity stays in the book as an unfilled remainder.
        """
    )
