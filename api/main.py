"""FastAPI backend for the GPU capacity auction demo.

Demo only: mock business verification (KYB), no emails, no payments, SQLite.
Run: uvicorn api.main:app --port 8013
"""

from __future__ import annotations

import html
import re
from contextlib import asynccontextmanager
from decimal import Decimal, InvalidOperation
from typing import Optional

from fastapi import Depends, FastAPI, Header, HTTPException, Query
from fastapi.responses import HTMLResponse
from pydantic import BaseModel, Field
from sqlmodel import Session, select

from api import db
from api import titles as T
from api.models import (
    ROLES,
    SELLER_ORG_TYPES,
    Account,
    AuctionRun,
    BookOrder,
    OrderFill,
    ProductClearing,
    SessionToken,
    Title,
)
from api.security import hash_password, new_token, token_digest, utcnow, verify_password
from auction.clearing import (
    CENT,
    DEFAULT_BUYER_FEE_PCT,
    DEFAULT_PROVIDER_FEE_PCT,
    Order,
    Product,
    clear_all,
    exchange_revenue,
)
from auction.ladder import TERM_TO_ROW, deposit_amount, row_for_term
from auction.loader import load_orders

LIVE_STATUSES = ("open", "partial", "unfilled")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@asynccontextmanager
async def lifespan(app: FastAPI):
    db.init_db()
    yield


app = FastAPI(
    title="GPU Capacity Auction API (demo)",
    description="Portfolio demo backend. Mock verification, no real money, no emails.",
    version="0.2.0",
    lifespan=lifespan,
)


# ---------------------------------------------------------------- helpers

def catalog() -> dict[str, list]:
    """Standard products: values seen in the sample book, plus every ladder term."""
    sample = [o.product for o in load_orders()]
    return {
        "gpu": sorted({p.gpu for p in sample}),
        "region": sorted({p.region for p in sample}),
        "term": sorted(TERM_TO_ROW, key=lambda t: (row_for_term(t).max_term_hours, t)),
        "node_size": sorted({p.node_size for p in sample}),
    }


def product_of(o: BookOrder) -> Product:
    return Product(gpu=o.gpu, region=o.region, term=o.term, node_size=o.node_size)


def remaining(o: BookOrder) -> int:
    return o.quantity - o.filled if o.status in LIVE_STATUSES else 0


def account_public(a: Account) -> dict:
    return {
        "id": a.id, "org_name": a.org_name, "email": a.email, "role": a.role,
        "org_type": a.org_type, "kyb_status": a.kyb_status,
        "kyb_note": "MOCK verification: a demo admin approves accounts by hand.",
        "is_sample": a.is_sample,
    }


def order_private(o: BookOrder) -> dict:
    return {
        "order_ref": o.order_ref, "side": o.side, "product": product_of(o).key,
        "gpu": o.gpu, "region": o.region, "term": o.term, "node_size": o.node_size,
        "price": o.price, "quantity": o.quantity, "filled": o.filled,
        "remaining": remaining(o), "status": o.status, "submitted_at": o.submitted_at,
    }


def current_account(
    session: Session = Depends(db.get_session),
    authorization: Optional[str] = Header(default=None),
) -> Account:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(401, "Log in first: send Authorization: Bearer <token>.")
    token = authorization.split(" ", 1)[1].strip()
    row = session.get(SessionToken, token_digest(token))
    if row is None or row.expires_at < utcnow():
        raise HTTPException(401, "Session expired or invalid. Log in again.")
    acct = session.get(Account, row.account_id)
    if acct is None:
        raise HTTPException(401, "Account no longer exists.")
    return acct


def optional_account(
    session: Session = Depends(db.get_session),
    authorization: Optional[str] = Header(default=None),
) -> Optional[Account]:
    if not authorization:
        return None
    try:
        return current_account(session, authorization)
    except HTTPException:
        return None


def require_admin(acct: Account = Depends(current_account)) -> Account:
    if acct.role != "admin":
        raise HTTPException(403, "Admin only.")
    return acct


def require_trader(acct: Account, side: str) -> None:
    want = "seller" if side == "ask" else "buyer"
    if acct.role != want:
        raise HTTPException(403, f"Only a {want} can post {'an ask' if side == 'ask' else 'a bid'}.")
    if acct.kyb_status != "verified":
        raise HTTPException(403, f"Account verification is {acct.kyb_status} (MOCK KYB). Trading opens after approval.")


# ---------------------------------------------------------------- schemas

class SignupIn(BaseModel):
    org_name: str = Field(min_length=2, max_length=120)
    email: str
    password: str
    role: str
    org_type: Optional[str] = None


class LoginIn(BaseModel):
    email: str
    password: str


class OrderIn(BaseModel):
    gpu: str
    region: str
    term: str
    node_size: int
    price: str
    quantity: int


class RunIn(BaseModel):
    provider_fee_pct: Optional[str] = None
    buyer_fee_pct: Optional[str] = None


class TransferIn(BaseModel):
    to_email: Optional[str] = None
    to_account_id: Optional[int] = None
    price: Optional[str] = None


# ---------------------------------------------------------------- meta

@app.get("/health")
def health():
    return {"status": "ok", "demo": True}


@app.get("/products")
def products():
    sample = sorted({o.product for o in load_orders()}, key=lambda p: p.key)
    return {"fields": catalog(), "sample_products": [
        {"key": p.key, "gpu": p.gpu, "region": p.region, "term": p.term, "node_size": p.node_size}
        for p in sample
    ]}


# ---------------------------------------------------------------- accounts

@app.post("/auth/signup", status_code=201)
def signup(body: SignupIn, session: Session = Depends(db.get_session)):
    email = body.email.strip().lower()
    if not EMAIL_RE.match(email):
        raise HTTPException(422, "Enter a valid email address.")
    if len(body.password) < 8:
        raise HTTPException(422, "Password must be at least 8 characters.")
    role = body.role.strip().lower()
    if role not in ROLES:
        raise HTTPException(422, "Role must be 'buyer' or 'seller'.")
    org_type = (body.org_type or "").strip().lower()
    if role == "seller":
        if org_type not in SELLER_ORG_TYPES:
            raise HTTPException(422, f"Sellers must give an org type: {', '.join(SELLER_ORG_TYPES)}.")
    else:
        org_type = ""
    if session.exec(select(Account).where(Account.email == email)).first():
        raise HTTPException(409, "An account with this email already exists.")
    digest, salt = hash_password(body.password)
    acct = Account(
        org_name=body.org_name.strip(), email=email, password_hash=digest, salt=salt,
        role=role, org_type=org_type, kyb_status="pending", created_at=utcnow(),
    )
    session.add(acct)
    session.commit()
    session.refresh(acct)
    return {**account_public(acct), "message": "Account created. MOCK verification is pending admin approval. No email was sent."}


@app.post("/auth/login")
def login(body: LoginIn, session: Session = Depends(db.get_session)):
    acct = session.exec(select(Account).where(Account.email == body.email.strip().lower())).first()
    if acct is None or not verify_password(body.password, acct.password_hash, acct.salt):
        raise HTTPException(401, "Wrong email or password.")
    token, digest, expires = new_token()
    session.add(SessionToken(token_hash=digest, account_id=acct.id, created_at=utcnow(), expires_at=expires))
    session.commit()
    return {"access_token": token, "token_type": "bearer", "expires_at": expires.isoformat(), "account": account_public(acct)}


@app.post("/auth/logout")
def logout(
    acct: Account = Depends(current_account),
    session: Session = Depends(db.get_session),
    authorization: Optional[str] = Header(default=None),
):
    row = session.get(SessionToken, token_digest(authorization.split(" ", 1)[1].strip()))
    if row:
        session.delete(row)
        session.commit()
    return {"message": "Logged out."}


@app.get("/me")
def me(acct: Account = Depends(current_account)):
    return account_public(acct)


# ---------------------------------------------------------------- admin

@app.get("/admin/accounts")
def admin_accounts(status: Optional[str] = None, _: Account = Depends(require_admin), session: Session = Depends(db.get_session)):
    q = select(Account).order_by(Account.id)
    if status:
        q = q.where(Account.kyb_status == status)
    return [account_public(a) for a in session.exec(q).all()]


def _set_kyb(account_id: int, status: str, session: Session) -> dict:
    acct = session.get(Account, account_id)
    if acct is None or acct.role == "admin":
        raise HTTPException(404, "Account not found.")
    acct.kyb_status = status
    session.add(acct)
    session.commit()
    return {**account_public(acct), "message": f"MOCK verification set to {status}."}


@app.post("/admin/accounts/{account_id}/approve")
def approve(account_id: int, _: Account = Depends(require_admin), session: Session = Depends(db.get_session)):
    return _set_kyb(account_id, "verified", session)


@app.post("/admin/accounts/{account_id}/reject")
def reject(account_id: int, _: Account = Depends(require_admin), session: Session = Depends(db.get_session)):
    return _set_kyb(account_id, "rejected", session)


# ---------------------------------------------------------------- orders

def _post_order(body: OrderIn, side: str, acct: Account, session: Session) -> dict:
    require_trader(acct, side)
    cat = catalog()
    errors = []
    if body.gpu not in cat["gpu"]:
        errors.append(f"gpu must be one of {cat['gpu']}")
    if body.region not in cat["region"]:
        errors.append(f"region must be one of {cat['region']}")
    if body.term not in cat["term"]:
        errors.append(f"term must be one of {cat['term']}")
    if body.node_size not in cat["node_size"]:
        errors.append(f"node_size must be one of {cat['node_size']}")
    try:
        price = Decimal(body.price).quantize(CENT)
    except (InvalidOperation, ValueError):
        price = Decimal("0")
    if price <= 0:
        errors.append("price must be a positive number of USD per GPU-hr")
    if body.quantity <= 0:
        errors.append("quantity must be positive")
    elif body.node_size in cat["node_size"] and body.quantity % body.node_size:
        errors.append(f"quantity must be a multiple of node size {body.node_size}")
    if errors:
        raise HTTPException(422, "; ".join(errors))
    o = BookOrder(
        order_ref="pending", account_id=acct.id, side=side,
        gpu=body.gpu, region=body.region, term=body.term, node_size=body.node_size,
        price=str(price), quantity=body.quantity,
        seller_type=acct.org_type if side == "ask" else "",
        submitted_at=utcnow().isoformat(timespec="microseconds"),
    )
    session.add(o)
    session.flush()
    o.order_ref = f"U-{o.id:04d}"
    session.add(o)
    session.commit()
    session.refresh(o)
    return order_private(o)


@app.post("/orders/asks", status_code=201)
def post_ask(body: OrderIn, acct: Account = Depends(current_account), session: Session = Depends(db.get_session)):
    return _post_order(body, "ask", acct, session)


@app.post("/orders/bids", status_code=201)
def post_bid(body: OrderIn, acct: Account = Depends(current_account), session: Session = Depends(db.get_session)):
    return _post_order(body, "bid", acct, session)


@app.get("/orders/mine")
def my_orders(acct: Account = Depends(current_account), session: Session = Depends(db.get_session)):
    rows = session.exec(select(BookOrder).where(BookOrder.account_id == acct.id).order_by(BookOrder.id)).all()
    return [order_private(o) for o in rows]


@app.post("/orders/{order_ref}/cancel")
def cancel_order(order_ref: str, acct: Account = Depends(current_account), session: Session = Depends(db.get_session)):
    o = session.exec(select(BookOrder).where(BookOrder.order_ref == order_ref)).first()
    if o is None or (o.account_id != acct.id and acct.role != "admin"):
        raise HTTPException(404, "Order not found.")
    if o.status not in LIVE_STATUSES:
        raise HTTPException(409, f"Order is {o.status} and cannot be cancelled.")
    o.status = "cancelled"
    session.add(o)
    session.commit()
    return order_private(o)


@app.get("/orderbook")
def orderbook(product: Optional[str] = None, session: Session = Depends(db.get_session)):
    """Public, anonymized order book: prices and sizes only, no participant identities."""
    rows = session.exec(select(BookOrder).where(BookOrder.status.in_(LIVE_STATUSES))).all()
    out: dict[str, dict] = {}
    for o in rows:
        if remaining(o) <= 0:
            continue
        key = product_of(o).key
        if product and key != product:
            continue
        book = out.setdefault(key, {"product": key, "bids": [], "asks": []})
        book["bids" if o.side == "bid" else "asks"].append({
            "price": o.price, "gpus": remaining(o), "partially_filled": o.filled > 0,
        })
    for book in out.values():
        book["bids"].sort(key=lambda r: -Decimal(r["price"]))
        book["asks"].sort(key=lambda r: Decimal(r["price"]))
    return {"anonymized": True, "books": sorted(out.values(), key=lambda b: b["product"])}


# ---------------------------------------------------------------- auctions

def _pct(value: Optional[str], default: Decimal, name: str) -> Decimal:
    if value is None:
        return default
    try:
        pct = Decimal(value)
    except InvalidOperation:
        raise HTTPException(422, f"{name} must be a number.")
    if pct < 0 or pct > 100:
        raise HTTPException(422, f"{name} must be between 0 and 100.")
    return pct


def _pairwise(res) -> list[tuple]:
    """Split a product's fills into seller-order x buyer-order matches, in priority order."""
    bids = [[f.order, f.filled] for f in res.bids if f.filled > 0]
    asks = [[f.order, f.filled] for f in res.asks if f.filled > 0]
    pairs, i, j = [], 0, 0
    while i < len(bids) and j < len(asks):
        q = min(bids[i][1], asks[j][1])
        pairs.append((bids[i][0], asks[j][0], q))
        bids[i][1] -= q
        asks[j][1] -= q
        if bids[i][1] == 0:
            i += 1
        if asks[j][1] == 0:
            j += 1
    return pairs


@app.post("/auctions/run", status_code=201)
def run_auction(body: Optional[RunIn] = None, _: Account = Depends(require_admin), session: Session = Depends(db.get_session)):
    body = body or RunIn()
    p_pct = _pct(body.provider_fee_pct, DEFAULT_PROVIDER_FEE_PCT, "provider_fee_pct")
    b_pct = _pct(body.buyer_fee_pct, DEFAULT_BUYER_FEE_PCT, "buyer_fee_pct")
    live = [o for o in session.exec(select(BookOrder).where(BookOrder.status.in_(LIVE_STATUSES))).all() if remaining(o) > 0]
    if not live:
        raise HTTPException(409, "The order book is empty.")
    by_ref = {o.order_ref: o for o in live}
    orders = [
        Order(
            order_id=o.order_ref, side=o.side, participant=str(o.account_id), product=product_of(o),
            price=Decimal(o.price), quantity=remaining(o), submitted_at=o.submitted_at, seller_type=o.seller_type,
        )
        for o in live
    ]
    results = clear_all(orders)  # existing uniform-price clearing logic
    revenue = exchange_revenue(results, p_pct, b_pct)  # existing fee logic
    run_at = utcnow()
    run = AuctionRun(
        run_at=run_at, provider_fee_pct=str(p_pct), buyer_fee_pct=str(b_pct), orders_in_book=len(live),
        gpus_traded=sum(r.traded_qty for r in results), contract_value=str(revenue.contract_value),
        provider_fees=str(revenue.provider_fees), buyer_fees=str(revenue.buyer_fees),
        exchange_revenue=str(revenue.exchange_revenue), buyer_deposits="0.00",
    )
    session.add(run)
    session.flush()

    accounts = {a.id: a for a in session.exec(select(Account)).all()}
    total_deposit = Decimal("0")
    titles_issued = []
    for res, rev in zip(results, revenue.products):
        row = row_for_term(res.product.term)
        dep = deposit_amount(res.notional, row.deposit_pct)  # existing ladder deposit logic
        total_deposit += dep
        session.add(ProductClearing(
            run_id=run.id, product_key=res.product.key, gpu=res.product.gpu, region=res.product.region,
            term=res.product.term, node_size=res.product.node_size, cleared=res.cleared,
            clearing_price=str(res.clearing_price) if res.cleared else None, traded_qty=res.traded_qty,
            contract_value=str(rev.contract_value), provider_fee=str(rev.provider_fee),
            buyer_fee=str(rev.buyer_fee), exchange_revenue=str(rev.exchange_revenue),
            deposit_pct=str(row.deposit_pct), buyer_deposit=str(dep),
        ))
        for f in res.bids + res.asks:
            o = by_ref[f.order.order_id]
            o.filled += f.filled
            if o.filled >= o.quantity:
                o.status = "filled"
            elif o.filled > 0:
                o.status = "partial"
            else:
                o.status = "unfilled"
            session.add(o)
            fill_dep = Decimal("0")
            if f.order.side == "bid" and f.filled and res.clearing_price is not None:
                fill_dep = deposit_amount(res.clearing_price * f.filled * res.product.hours, row.deposit_pct)
            session.add(OrderFill(
                run_id=run.id, order_id=o.id, account_id=o.account_id, product_key=res.product.key,
                side=o.side, quantity=f.order.quantity, filled=f.filled, unfilled=f.unfilled,
                status=f.status, clearing_price=str(res.clearing_price) if res.cleared else None,
                deposit=str(fill_dep),
            ))
        if res.cleared:
            for bid, ask, q in _pairwise(res):
                b_order, a_order = by_ref[bid.order_id], by_ref[ask.order_id]
                t = T.issue_title(
                    session, run_id=run.id, run_at=run_at, product=res.product, gpus=q,
                    price=res.clearing_price, provider_fee_pct=p_pct, buyer_fee_pct=b_pct,
                    seller=accounts[a_order.account_id], buyer=accounts[b_order.account_id],
                    seller_ref=a_order.order_ref, buyer_ref=b_order.order_ref,
                )
                titles_issued.append(t.title_number)
    run.buyer_deposits = str(total_deposit)
    session.add(run)
    session.commit()
    return {**run_summary(session, run), "titles_issued": titles_issued}


def run_summary(session: Session, run: AuctionRun) -> dict:
    prods = session.exec(select(ProductClearing).where(ProductClearing.run_id == run.id).order_by(ProductClearing.id)).all()
    return {
        "run_id": run.id, "run_at": run.run_at.isoformat(),
        "provider_fee_pct": run.provider_fee_pct, "buyer_fee_pct": run.buyer_fee_pct,
        "orders_in_book": run.orders_in_book, "gpus_traded": run.gpus_traded,
        "contract_value": run.contract_value, "provider_fees": run.provider_fees,
        "buyer_fees": run.buyer_fees, "exchange_revenue": run.exchange_revenue,
        "buyer_deposits": run.buyer_deposits,
        "products": [{
            "product": p.product_key, "cleared": p.cleared, "clearing_price": p.clearing_price,
            "traded_qty": p.traded_qty, "contract_value": p.contract_value,
            "provider_fee": p.provider_fee, "buyer_fee": p.buyer_fee,
            "exchange_revenue": p.exchange_revenue, "deposit_pct": p.deposit_pct,
            "buyer_deposit": p.buyer_deposit,
        } for p in prods],
    }


@app.get("/auctions")
def list_runs(session: Session = Depends(db.get_session)):
    runs = session.exec(select(AuctionRun).order_by(AuctionRun.id.desc())).all()
    return [{k: v for k, v in run_summary(session, r).items() if k != "products"} for r in runs]


@app.get("/auctions/{run_id}")
def get_run(run_id: int, session: Session = Depends(db.get_session)):
    run = session.get(AuctionRun, run_id)
    if run is None:
        raise HTTPException(404, "Auction run not found.")
    fills = session.exec(select(OrderFill).where(OrderFill.run_id == run_id)).all()
    issued = session.exec(select(Title).where(Title.run_id == run_id).order_by(Title.id)).all()
    return {
        **run_summary(session, run),
        # Anonymized fills: order refs and sizes only.
        "fills": [{"order_ref": session.get(BookOrder, f.order_id).order_ref, "product": f.product_key,
                   "side": f.side, "quantity": f.quantity, "filled": f.filled, "unfilled": f.unfilled,
                   "status": f.status} for f in fills],
        "titles": [t.title_number for t in issued],
    }


@app.get("/fills/mine")
def my_fills(acct: Account = Depends(current_account), session: Session = Depends(db.get_session)):
    fills = session.exec(select(OrderFill).where(OrderFill.account_id == acct.id).order_by(OrderFill.id.desc())).all()
    return [{
        "run_id": f.run_id, "order_ref": session.get(BookOrder, f.order_id).order_ref,
        "product": f.product_key, "side": f.side, "quantity": f.quantity, "filled": f.filled,
        "unfilled": f.unfilled, "status": f.status, "clearing_price": f.clearing_price,
        "deposit": f.deposit,
    } for f in fills]


# ---------------------------------------------------------------- titles

def _title(session: Session, number: str) -> Title:
    t = session.exec(select(Title).where(Title.title_number == number)).first()
    if t is None:
        raise HTTPException(404, "Title not found.")
    return t


def _names(session: Session) -> dict[int, str]:
    return {a.id: a.org_name for a in session.exec(select(Account)).all()}


def _is_party(t: Title, acct: Optional[Account], session: Session) -> bool:
    if acct is None:
        return False
    if acct.role == "admin" or acct.id in (t.seller_account_id, t.buyer_account_id, t.holder_account_id):
        return True
    return any(acct.id in (tr.from_account_id, tr.to_account_id) for tr in T.transfers_for(session, t.title_number))


def title_view(session: Session, t: Title, party: bool) -> dict:
    names = _names(session)
    view = {
        **T.title_fields(t),
        "product": f"{t.gpu} | {t.region} | {t.term} | {t.node_size}x",
        "delivery_dates_note": "Illustrative: delivery start = auction time + ladder lead time; end = start + term hours.",
        "issue_hash": t.issue_hash,
        "current_holder": names[t.holder_account_id] if party else "Anonymous participant",
        "chain_of_custody": T.custody_chain(session, t, names if party else None),
        "anonymized": not party,
        "demo_note": "DEMO - NOT A LEGAL DOCUMENT",
    }
    if party:
        view["seller"] = names[t.seller_account_id]
        view["buyer"] = names[t.buyer_account_id]
    return view


@app.get("/titles/mine")
def my_titles(acct: Account = Depends(current_account), session: Session = Depends(db.get_session)):
    out = []
    for t in session.exec(select(Title).order_by(Title.id)).all():
        if _is_party(t, acct, session):
            v = title_view(session, t, True)
            v["you_are_holder"] = t.holder_account_id == acct.id
            v["your_role"] = (
                "holder" if t.holder_account_id == acct.id
                else "seller" if t.seller_account_id == acct.id
                else "previous holder"
            )
            out.append(v)
    return out


@app.get("/buyers")
def verified_buyers(acct: Account = Depends(current_account), session: Session = Depends(db.get_session)):
    """Verified buyers a holder can transfer a title to (org name and email)."""
    rows = session.exec(select(Account).where(Account.role == "buyer", Account.kyb_status == "verified")).all()
    return [{"id": a.id, "org_name": a.org_name, "email": a.email} for a in rows if a.id != acct.id]


@app.get("/titles/{number}")
def get_title(number: str, acct: Optional[Account] = Depends(optional_account), session: Session = Depends(db.get_session)):
    t = _title(session, number)
    return title_view(session, t, _is_party(t, acct, session))


@app.get("/titles/{number}/verify")
def verify(number: str, session: Session = Depends(db.get_session)):
    return T.verify_title(session, _title(session, number))


@app.post("/titles/{number}/transfer")
def transfer(number: str, body: TransferIn, acct: Account = Depends(current_account), session: Session = Depends(db.get_session)):
    t = _title(session, number)
    if acct.role != "buyer" or t.holder_account_id != acct.id:
        raise HTTPException(403, "Only the current holder can transfer this title.")
    if acct.kyb_status != "verified":
        raise HTTPException(403, "Account is not verified (MOCK KYB).")
    to = None
    if body.to_account_id is not None:
        to = session.get(Account, body.to_account_id)
    elif body.to_email:
        to = session.exec(select(Account).where(Account.email == body.to_email.strip().lower())).first()
    if to is None:
        raise HTTPException(404, "Recipient not found.")
    if to.id == acct.id:
        raise HTTPException(422, "You already hold this title.")
    if to.role != "buyer" or to.kyb_status != "verified":
        raise HTTPException(422, "Titles can only be transferred to a verified buyer.")
    price = None
    if body.price not in (None, ""):
        try:
            price = Decimal(body.price)
        except InvalidOperation:
            raise HTTPException(422, "price must be a number.")
        if price < 0:
            raise HTTPException(422, "price cannot be negative.")
    T.record_transfer(session, t, to, price, utcnow())
    session.commit()
    session.refresh(t)
    return title_view(session, t, True)


@app.get("/titles/{number}/document", response_class=HTMLResponse)
def document(
    number: str,
    acct: Optional[Account] = Depends(optional_account),
    session: Session = Depends(db.get_session),
    token: Optional[str] = Query(default=None, include_in_schema=False),
):
    t = _title(session, number)
    if acct is None and token:
        acct = optional_account(session, "Bearer " + token)
    return HTMLResponse(render_document(session, t, _is_party(t, acct, session)))


def render_document(session: Session, t: Title, party: bool) -> str:
    e = html.escape
    names = _names(session)
    v = T.verify_title(session, t)
    seller = names[t.seller_account_id] if party else "Anonymous seller"
    buyer = names[t.buyer_account_id] if party else "Anonymous buyer"
    holder = names[t.holder_account_id] if party else "Anonymous participant"
    rows = "".join(
        f"<tr><td>{c['step']}</td><td>{e(c['event'])}</td><td>{e(c['from'])}</td><td>{e(c['to'])}</td>"
        f"<td>{e(c['at'].replace('T', ' '))} UTC</td><td>{('$' + c['price']) if c['price'] else '&mdash;'}</td></tr>"
        for c in T.custody_chain(session, t, names if party else None)
    )
    stamp = "VERIFIED" if v["valid"] else "INVALID"
    copy = "Party copy: names shown" if party else "Public copy: parties anonymized"

    def fmt(s: str) -> str:
        return e(s.replace("T", " "))

    return f"""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Compute Capacity Title {e(t.title_number)}</title>
<style>
  @page {{ size: letter; margin: 0.5in; }}
  body {{ font-family: Georgia, 'Times New Roman', serif; background: #e9edf2; margin: 0; padding: 24px; color: #1c2430; }}
  .cert {{ position: relative; max-width: 760px; margin: 0 auto; background: #fffdf7; border: 10px double #1e3a5f;
           padding: 28px 36px; overflow: hidden; box-shadow: 0 2px 10px rgba(0,0,0,.15); }}
  .wm {{ position: absolute; top: 42%; left: 50%; transform: translate(-50%,-50%) rotate(-28deg);
         font: bold 54px Arial, sans-serif; color: rgba(192,57,43,.16); white-space: nowrap; pointer-events: none; }}
  h1 {{ text-align: center; letter-spacing: 3px; margin: 0; color: #1e3a5f; font-size: 30px; }}
  .sub {{ text-align: center; font-size: 13px; color: #555; margin: 4px 0 14px; }}
  .num {{ text-align: center; font: bold 20px 'Courier New', monospace; margin-bottom: 14px; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 13.5px; margin: 6px 0 12px; }}
  td, th {{ border-bottom: 1px solid #d8d2c2; padding: 4px 6px; text-align: left; vertical-align: top; }}
  td.k {{ width: 27%; color: #555; }}
  h2 {{ font-size: 15px; color: #1e3a5f; margin: 12px 0 4px; border-bottom: 2px solid #1e3a5f; }}
  .hash {{ font: 11.5px 'Courier New', monospace; word-break: break-all; }}
  .foot {{ font-size: 11.5px; color: #555; margin-top: 10px; }}
  .banner {{ text-align:center; font: bold 13px Arial; color: #c0392b; border: 1px solid #c0392b; padding: 4px; }}
  @media print {{ body {{ background: #fff; padding: 0; }} .cert {{ box-shadow: none; }} }}
</style></head>
<body><div class="cert">
  <div class="wm">DEMO - NOT A LEGAL DOCUMENT</div>
  <div class="banner">DEMO - NOT A LEGAL DOCUMENT &middot; sample data &middot; no real money or rights</div>
  <h1>COMPUTE CAPACITY TITLE</h1>
  <div class="sub">Long Tail Compute Exchange (working name) &middot; record of a matched capacity transfer &middot; {copy}</div>
  <div class="num">Title No. {e(t.title_number)}</div>
  <table>
    <tr><td class="k">Issued</td><td>{fmt(t.issued_at)} UTC</td><td class="k">Auction run</td><td>#{t.run_id}</td></tr>
    <tr><td class="k">Seller</td><td>{e(seller)}</td><td class="k">Original buyer</td><td>{e(buyer)}</td></tr>
    <tr><td class="k">Current holder</td><td colspan="3"><b>{e(holder)}</b></td></tr>
  </table>
  <h2>Capacity</h2>
  <table>
    <tr><td class="k">GPU type</td><td>{e(t.gpu)}</td><td class="k">Region</td><td>{e(t.region)}</td></tr>
    <tr><td class="k">Term</td><td>{e(t.term)}</td><td class="k">Node size</td><td>{t.node_size}x</td></tr>
    <tr><td class="k">GPUs</td><td>{t.gpus}</td><td class="k">Total GPU-hours</td><td>{t.gpu_hours:,}</td></tr>
    <tr><td class="k">Delivery start (illustrative)</td><td>{fmt(t.delivery_start)} UTC</td>
        <td class="k">Delivery end (illustrative)</td><td>{fmt(t.delivery_end)} UTC</td></tr>
  </table>
  <h2>Price and settlement (sample math)</h2>
  <table>
    <tr><td class="k">Clearing price</td><td>${e(t.clearing_price)} / GPU-hr</td><td class="k">Contract value</td><td>${e(t.contract_value)}</td></tr>
    <tr><td class="k">Buyer deposit</td><td>${e(t.buyer_deposit)}</td><td class="k">Exchange fees</td><td>${e(t.exchange_fees)} (provider ${e(t.provider_fee)} + buyer ${e(t.buyer_fee)})</td></tr>
  </table>
  <h2>Chain of custody</h2>
  <table><tr><th>#</th><th>Event</th><th>From</th><th>To</th><th>When</th><th>Resale price</th></tr>{rows}</table>
  <h2>Tamper-evident record</h2>
  <div class="hash">Issue hash (SHA-256): {e(t.issue_hash)}</div>
  <div>Ledger check: <b>{stamp}</b> ({v['ledger_entries_checked']} ledger entries checked) &middot;
       <a href="/titles/{e(t.title_number)}/verify">Verify this title</a></div>
  <div class="foot">Each title and transfer is hashed with the previous ledger entry's hash, so changing any record breaks the chain.
  Delivery dates are illustrative. This demo document is not a legal instrument and grants no rights. Print this page to save a PDF copy.</div>
</div></body></html>"""
