"""Streamlit pages for accounts: Sign up, Log in, My account, Admin.

Every page talks to the FastAPI backend over HTTP. Demo only.
"""

from __future__ import annotations

import os

import pandas as pd
import requests
import streamlit as st
import streamlit.components.v1 as components

API = os.environ.get("AUCTION_API_URL", "http://127.0.0.1:8013").rstrip("/")
SELLER_ORG_TYPES = ["university", "regional", "neocloud", "cloud", "enterprise", "other"]
TIMEOUT = 10


def call(method: str, path: str, token: str | None = None, **kw):
    headers = {"Authorization": f"Bearer {token}"} if token else {}
    try:
        r = requests.request(method, API + path, headers=headers, timeout=TIMEOUT, **kw)
    except requests.RequestException:
        return 0, {"detail": f"Backend not reachable at {API}. Start it with ./run.sh."}
    try:
        return r.status_code, r.json()
    except ValueError:
        return r.status_code, r.text


def detail(data) -> str:
    if isinstance(data, dict) and "detail" in data:
        d = data["detail"]
        if isinstance(d, list):
            return "; ".join(str(x.get("msg", x)) for x in d)
        return str(d)
    return str(data)


def token() -> str | None:
    return st.session_state.get("token")


def account() -> dict | None:
    return st.session_state.get("account")


def flash(kind: str, msg: str) -> None:
    st.session_state["flash"] = (kind, msg)


def show_flash() -> None:
    if "flash" in st.session_state:
        kind, msg = st.session_state.pop("flash")
        getattr(st, kind)(msg)


def login(email: str, password: str) -> bool:
    code, data = call("POST", "/auth/login", json={"email": email, "password": password})
    if code == 200:
        st.session_state["token"] = data["access_token"]
        st.session_state["account"] = data["account"]
        return True
    st.error(detail(data))
    return False


# ------------------------------------------------------------------ pages

def signup_page() -> None:
    st.subheader("Sign up")
    st.caption(
        "Demo sign-up. Use a made-up email; no email is sent. New accounts start as "
        "**pending** until the demo admin approves them (MOCK business verification)."
    )
    show_flash()
    role = st.radio("I am a", ["buyer", "seller"], horizontal=True, key="signup_role")
    with st.form("signup"):
        org = st.text_input("Organization name")
        email = st.text_input("Email")
        pw = st.text_input("Password (8+ characters)", type="password")
        org_type = st.selectbox("Organization type (sellers)", SELLER_ORG_TYPES) if role == "seller" else None
        ok = st.form_submit_button("Create account")
    if ok:
        body = {"org_name": org, "email": email, "password": pw, "role": role, "org_type": org_type}
        code, data = call("POST", "/auth/signup", json=body)
        if code == 201:
            login(email, pw)
            flash("success", f"Welcome, {data['org_name']}. Your account is pending MOCK verification. "
                              "Open Admin, approve it, then come back to My account to trade.")
            st.rerun()
        else:
            st.error(detail(data))
    with st.expander("Demo logins (sample data)"):
        st.markdown(
            "All seeded sample accounts use the password `demo-password-123`.  \n"
            "Admin: `admin@demo.exchange`"
        )


def login_page() -> None:
    st.subheader("Log in")
    show_flash()
    if account():
        st.info(f"Logged in as {account()['org_name']} ({account()['role']}).")
        return
    with st.form("login"):
        email = st.text_input("Email")
        pw = st.text_input("Password", type="password")
        ok = st.form_submit_button("Log in")
    if ok and login(email, pw):
        flash("success", f"Logged in as {account()['org_name']}.")
        st.rerun()
    st.caption("Demo admin: `admin@demo.exchange` / `demo-password-123`. Sample participants use the same password.")


def _product_form(role: str) -> None:
    code, data = call("GET", "/products")
    if code != 200:
        st.error(detail(data))
        return
    f = data["fields"]
    side = "ask" if role == "seller" else "bid"
    label = "Post an ask (your minimum price)" if side == "ask" else "Post a bid (your maximum price)"
    st.markdown(f"#### {label}")
    with st.form("post_order", clear_on_submit=False):
        c1, c2, c3, c4 = st.columns(4)
        gpu = c1.selectbox("GPU type", f["gpu"])
        region = c2.selectbox("Region", f["region"])
        term = c3.selectbox("Term", f["term"])
        node = c4.selectbox("Node size", f["node_size"], format_func=lambda n: f"{n}x")
        c5, c6 = st.columns(2)
        price = c5.number_input("Price (USD/GPU-hr)", min_value=0.01, value=5.00, step=0.05, format="%.2f")
        qty = c6.number_input("Quantity (GPUs)", min_value=1, value=int(node), step=int(node))
        ok = st.form_submit_button("Post order")
    if ok:
        body = {"gpu": gpu, "region": region, "term": term, "node_size": int(node),
                "price": f"{price:.2f}", "quantity": int(qty)}
        code, data = call("POST", f"/orders/{side}s", token(), json=body)
        if code == 201:
            flash("success", f"Order {data['order_ref']} posted: {data['side']} {data['quantity']} GPUs of "
                             f"{data['product']} at ${data['price']}/GPU-hr.")
            st.rerun()
        else:
            st.error(detail(data))


def _orders_table(orders: list[dict]) -> None:
    st.markdown("#### My orders")
    if not orders:
        st.write("No orders yet.")
        return
    st.dataframe(pd.DataFrame([{
        "Order": o["order_ref"], "Side": o["side"], "Product": o["product"], "Price": float(o["price"]),
        "GPUs": o["quantity"], "Filled": o["filled"], "Remaining": o["remaining"], "Status": o["status"],
    } for o in orders]), hide_index=True, width="stretch",
        column_config={"Price": st.column_config.NumberColumn(format="$%.2f")})
    live = [o for o in orders if o["status"] in ("open", "partial", "unfilled") and o["remaining"] > 0]
    if live:
        c1, c2 = st.columns([3, 1])
        ref = c1.selectbox("Cancel an open order", [o["order_ref"] for o in live])
        if c2.button("Cancel order"):
            code, data = call("POST", f"/orders/{ref}/cancel", token())
            flash("success" if code == 200 else "error",
                  f"Order {ref} cancelled." if code == 200 else detail(data))
            st.rerun()


def _fills_table() -> None:
    code, fills = call("GET", "/fills/mine", token())
    st.markdown("#### My fills and deposits")
    if code != 200:
        st.error(detail(fills))
        return
    if not fills:
        st.write("No auction results yet. An admin runs the auction from the Admin page.")
        return
    st.dataframe(pd.DataFrame([{
        "Run": f["run_id"], "Order": f["order_ref"], "Product": f["product"], "Side": f["side"],
        "GPUs in run": f["quantity"], "Filled": f["filled"], "Unfilled": f["unfilled"], "Status": f["status"],
        "Clearing price": float(f["clearing_price"]) if f["clearing_price"] else None,
        "Buyer deposit": float(f["deposit"]),
    } for f in fills]), hide_index=True, width="stretch", column_config={
        "Clearing price": st.column_config.NumberColumn(format="$%.2f"),
        "Buyer deposit": st.column_config.NumberColumn(format="$%,.2f"),
    })
    st.caption("Buyer deposit = filled GPUs x clearing price x term hours x the ladder deposit % for the term. Sample math only.")


def _titles() -> None:
    st.markdown("#### My Compute Capacity Titles")
    st.caption("One title per matched transfer, like a vehicle title. DEMO - NOT A LEGAL DOCUMENT.")
    code, titles = call("GET", "/titles/mine", token())
    if code != 200:
        st.error(detail(titles))
        return
    if not titles:
        st.write("No titles yet. Titles are issued when an auction fills your orders.")
        return
    st.dataframe(pd.DataFrame([{
        "Title": t["title_number"], "Product": t["product"], "GPUs": t["gpus"],
        "Seller": t.get("seller"), "Buyer": t.get("buyer"), "Current holder": t["current_holder"],
        "You are": t["your_role"], "Contract value": float(t["contract_value"]),
    } for t in titles]), hide_index=True, width="stretch",
        column_config={"Contract value": st.column_config.NumberColumn(format="$%,.2f")})
    num = st.selectbox("Choose a title", [t["title_number"] for t in titles])
    t = next(x for x in titles if x["title_number"] == num)
    c1, c2 = st.columns(2)
    if c1.button("View document"):
        st.session_state["show_doc"] = num
    if c2.button("Verify"):
        code, v = call("GET", f"/titles/{num}/verify")
        if code == 200 and v["valid"]:
            st.success(f"{num}: VALID. Hash chain intact across {v['ledger_entries_checked']} ledger entries.")
        else:
            st.error(f"{num}: INVALID. " + "; ".join(v.get("problems", [detail(v)])))
    if st.session_state.get("show_doc") == num:
        try:
            r = requests.get(f"{API}/titles/{num}/document", headers={"Authorization": f"Bearer {token()}"}, timeout=TIMEOUT)
            components.html(r.text, height=1050, scrolling=True)
            st.markdown(f"[Open printable document in a new tab]({API}/titles/{num}/document)")
        except requests.RequestException:
            st.error("Backend not reachable.")
    if t["you_are_holder"] and account()["role"] == "buyer":
        with st.expander(f"Transfer / resell {num}"):
            code, buyers = call("GET", "/buyers", token())
            buyers = buyers if code == 200 else []
            if not buyers:
                st.write("No other verified buyers to transfer to.")
            else:
                labels = {f"{b['org_name']} ({b['email']})": b["id"] for b in buyers}
                with st.form("transfer"):
                    to = st.selectbox("Transfer to (verified buyer)", list(labels))
                    price = st.text_input("Resale price, USD (optional)")
                    ok = st.form_submit_button("Transfer title")
                if ok:
                    code, data = call("POST", f"/titles/{num}/transfer", token(),
                                      json={"to_account_id": labels[to], "price": price or None})
                    flash("success" if code == 200 else "error",
                          f"{num} transferred to {to}." if code == 200 else detail(data))
                    st.rerun()


def account_page() -> None:
    st.subheader("My account")
    show_flash()
    acct = account()
    if not acct:
        st.info("Log in or sign up first.")
        return
    code, fresh = call("GET", "/me", token())
    if code == 200:
        acct = st.session_state["account"] = fresh
    c1, c2, c3 = st.columns(3)
    c1.metric("Organization", acct["org_name"])
    c2.metric("Role", acct["role"] + (f" · {acct['org_type']}" if acct["org_type"] else ""))
    c3.metric("Verification (MOCK)", acct["kyb_status"])
    if acct["role"] == "admin":
        st.info("You are the demo admin. Use the Admin page to approve accounts and run the auction.")
        return
    if acct["kyb_status"] != "verified":
        st.warning("Your account is **pending MOCK verification**. You can look around, but trading opens "
                   "after the demo admin approves you on the Admin page.")
    else:
        _product_form(acct["role"])
    st.divider()
    code, orders = call("GET", "/orders/mine", token())
    _orders_table(orders if code == 200 else [])
    st.divider()
    _fills_table()
    st.divider()
    _titles()


def admin_page() -> None:
    st.subheader("Admin (demo)")
    show_flash()
    acct = account()
    if not acct or acct["role"] != "admin":
        st.info("Log in as the demo admin: `admin@demo.exchange` / `demo-password-123`.")
        return
    st.markdown("#### Pending accounts (MOCK verification)")
    code, pending = call("GET", "/admin/accounts?status=pending", token())
    if code != 200:
        st.error(detail(pending))
        return
    if not pending:
        st.write("No accounts waiting for approval.")
    for a in pending:
        c1, c2, c3 = st.columns([4, 1, 1])
        c1.write(f"**{a['org_name']}** · {a['email']} · {a['role']}" + (f" · {a['org_type']}" if a["org_type"] else ""))
        if c2.button("Approve", key=f"ap{a['id']}"):
            call("POST", f"/admin/accounts/{a['id']}/approve", token())
            flash("success", f"Approved {a['org_name']} (MOCK).")
            st.rerun()
        if c3.button("Reject", key=f"rj{a['id']}"):
            call("POST", f"/admin/accounts/{a['id']}/reject", token())
            flash("success", f"Rejected {a['org_name']} (MOCK).")
            st.rerun()

    st.divider()
    st.markdown("#### Run the auction now")
    st.caption(
        "Clears every product in the saved order book with the uniform-price rule, records fills, fees, "
        "deposits, and issues a Compute Capacity Title for each match. In production each contract length "
        "would run on its ladder cadence (spot every 5-15 min, 12-month quarterly)."
    )
    c1, c2, c3 = st.columns([1, 1, 1])
    p_fee = c1.number_input("Provider fee %", 0.0, 100.0, 3.0, 0.5)
    b_fee = c2.number_input("Buyer fee %", 0.0, 100.0, 0.0, 0.5)
    if c3.button("Run auction now", type="primary"):
        code, data = call("POST", "/auctions/run", token(),
                          json={"provider_fee_pct": str(p_fee), "buyer_fee_pct": str(b_fee)})
        if code == 201:
            flash("success", f"Auction run #{data['run_id']}: {data['gpus_traded']} GPUs traded, exchange revenue "
                             f"${float(data['exchange_revenue']):,.2f}, {len(data['titles_issued'])} titles issued.")
        else:
            flash("error", detail(data))
        st.rerun()

    code, runs = call("GET", "/auctions")
    if code == 200 and runs:
        st.markdown("#### Past auction runs")
        st.dataframe(pd.DataFrame([{
            "Run": r["run_id"], "Run at (UTC)": r["run_at"][:19].replace("T", " "), "Orders": r["orders_in_book"],
            "GPUs traded": r["gpus_traded"], "Contract value": float(r["contract_value"]),
            "Exchange revenue": float(r["exchange_revenue"]), "Buyer deposits": float(r["buyer_deposits"]),
        } for r in runs]), hide_index=True, width="stretch", column_config={
            c: st.column_config.NumberColumn(format="$%,.2f")
            for c in ("Contract value", "Exchange revenue", "Buyer deposits")})
        rid = st.selectbox("Inspect a run", [r["run_id"] for r in runs])
        code, run = call("GET", f"/auctions/{rid}")
        if code == 200:
            st.dataframe(pd.DataFrame(run["products"]), hide_index=True, width="stretch")
            st.caption("Titles issued: " + (", ".join(run["titles"]) or "none"))

    st.divider()
    st.markdown("#### Public order book (anonymized, from the backend)")
    code, ob = call("GET", "/orderbook")
    if code == 200:
        rows = []
        for b in ob["books"]:
            for side in ("bids", "asks"):
                for r in b[side]:
                    rows.append({"Product": b["product"], "Side": side[:-1], "Price": float(r["price"]), "GPUs": r["gpus"]})
        st.dataframe(pd.DataFrame(rows), hide_index=True, width="stretch", height=250)
        st.caption("Prices and sizes only. Participant names are never shown, matching Compute Exchange's confidentiality.")


PAGES = {"Sign up": signup_page, "Log in": login_page, "My account": account_page, "Admin": admin_page}


def sidebar_account_box() -> None:
    acct = account()
    if acct:
        st.sidebar.success(f"{acct['org_name']} · {acct['role']}")
        if st.sidebar.button("Log out"):
            call("POST", "/auth/logout", token())
            st.session_state.pop("token", None)
            st.session_state.pop("account", None)
            st.rerun()
    else:
        st.sidebar.caption("Not logged in.")
