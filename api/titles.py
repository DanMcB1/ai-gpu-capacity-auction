"""Compute Capacity Titles: a demo record of each matched transfer, like a vehicle title.

Each fill between one seller order and one buyer order issues a title. Titles and
later transfers are appended to a hash-chained ledger (SHA-256 of canonical JSON,
linked to the previous entry's hash). This is a portfolio demo, not a legal
instrument, and the chain is only as trustworthy as the database that holds it.
"""

from __future__ import annotations

import hashlib
import html
import json
from datetime import datetime, timedelta
from decimal import ROUND_HALF_UP, Decimal

from sqlmodel import Session, select

from api.models import Account, LedgerEntry, Title, TitleTransfer
from auction.clearing import CENT
from auction.ladder import deposit_amount, row_for_term

GENESIS = "0" * 64
TITLE_PREFIX = "LTCX"

# Illustrative delivery length per term, in hours. Matches the contract-value
# hours in auction/clearing.py for spot (1 illustrative hour), 1-month and 12-month.
TERM_HOURS = {
    "spot": 1,
    "1-week": 168,
    "1-month": 730,
    "quarter": 2190,
    "half-year": 4380,
    "6-month": 4380,
    "12-month": 8784,
}


def canonical(obj) -> str:
    return json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def entry_hash(prev_hash: str, seq: int, kind: str, title_number: str, recorded_at: str, payload_json: str) -> str:
    body = canonical({
        "prev_hash": prev_hash, "seq": seq, "kind": kind,
        "title_number": title_number, "recorded_at": recorded_at, "payload": payload_json,
    })
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


def term_hours(term: str) -> int:
    return TERM_HOURS.get(term.strip().lower(), row_for_term(term).max_term_hours)


def delivery_window(term: str, run_at: datetime) -> tuple[datetime, datetime]:
    """Illustrative: start = run time + ladder lead time; end = start + term hours."""
    row = row_for_term(term)
    start = (run_at + timedelta(hours=row.lead_hours)).replace(minute=0, second=0, microsecond=0)
    return start, start + timedelta(hours=term_hours(term))


def money(x) -> str:
    return str(Decimal(str(x)).quantize(CENT, rounding=ROUND_HALF_UP))


def title_fields(t: Title) -> dict:
    """The fields covered by the title's issuance hash."""
    return {
        "title_number": t.title_number,
        "issued_at": t.issued_at,
        "auction_run_id": t.run_id,
        "gpu": t.gpu, "region": t.region, "term": t.term, "node_size": t.node_size,
        "gpus": t.gpus,
        "gpu_hours": t.gpu_hours,
        "clearing_price": t.clearing_price,
        "contract_value": t.contract_value,
        "delivery_start": t.delivery_start,
        "delivery_end": t.delivery_end,
        "buyer_deposit": t.buyer_deposit,
        "provider_fee": t.provider_fee,
        "buyer_fee": t.buyer_fee,
        "exchange_fees": t.exchange_fees,
        "seller_account_id": t.seller_account_id,
        "buyer_account_id": t.buyer_account_id,
        "seller_order_ref": t.seller_order_ref,
        "buyer_order_ref": t.buyer_order_ref,
    }


def _last_entry(session: Session) -> LedgerEntry | None:
    return session.exec(select(LedgerEntry).order_by(LedgerEntry.seq.desc())).first()


def append_ledger(session: Session, kind: str, title_number: str, recorded_at: str, payload: dict) -> LedgerEntry:
    last = _last_entry(session)
    seq = (last.seq + 1) if last else 1
    prev = last.entry_hash if last else GENESIS
    payload_json = canonical(payload)
    entry = LedgerEntry(
        seq=seq, kind=kind, title_number=title_number, recorded_at=recorded_at,
        payload_json=payload_json, prev_hash=prev,
        entry_hash=entry_hash(prev, seq, kind, title_number, recorded_at, payload_json),
    )
    session.add(entry)
    session.flush()
    return entry


def next_title_number(session: Session, issued: datetime) -> str:
    count = len(session.exec(select(Title.id)).all())
    return f"{TITLE_PREFIX}-{issued.year}-{count + 1:06d}"


def issue_title(
    session: Session, *, run_id: int, run_at: datetime, product, gpus: int, price: Decimal,
    provider_fee_pct: Decimal, buyer_fee_pct: Decimal,
    seller: Account, buyer: Account, seller_ref: str, buyer_ref: str,
) -> Title:
    hours = term_hours(product.term)
    value = (price * gpus * product.hours).quantize(CENT)
    p_fee = (value * provider_fee_pct / 100).quantize(CENT, rounding=ROUND_HALF_UP)
    b_fee = (value * buyer_fee_pct / 100).quantize(CENT, rounding=ROUND_HALF_UP)
    deposit = deposit_amount(value, row_for_term(product.term).deposit_pct)
    start, end = delivery_window(product.term, run_at)
    issued = run_at.replace(microsecond=0)
    t = Title(
        title_number=next_title_number(session, issued),
        issued_at=issued.isoformat(),
        run_id=run_id,
        gpu=product.gpu, region=product.region, term=product.term, node_size=product.node_size,
        gpus=gpus, gpu_hours=gpus * hours,
        clearing_price=str(price), contract_value=money(value),
        delivery_start=start.isoformat(), delivery_end=end.isoformat(),
        buyer_deposit=money(deposit),
        provider_fee=money(p_fee), buyer_fee=money(b_fee), exchange_fees=money(p_fee + b_fee),
        seller_account_id=seller.id, buyer_account_id=buyer.id,
        seller_order_ref=seller_ref, buyer_order_ref=buyer_ref,
        holder_account_id=buyer.id, issue_hash="",
    )
    session.add(t)
    session.flush()
    entry = append_ledger(session, "issue", t.title_number, t.issued_at, title_fields(t))
    t.issue_hash = entry.entry_hash
    session.add(t)
    session.flush()
    return t


def transfers_for(session: Session, title_number: str) -> list[TitleTransfer]:
    return list(session.exec(
        select(TitleTransfer).where(TitleTransfer.title_number == title_number).order_by(TitleTransfer.seq)
    ).all())


def record_transfer(session: Session, t: Title, to: Account, price: Decimal | None, at: datetime) -> TitleTransfer:
    seq = len(transfers_for(session, t.title_number)) + 1
    stamp = at.replace(microsecond=0).isoformat()
    payload = {
        "title_number": t.title_number, "transfer_seq": seq,
        "from_account_id": t.holder_account_id, "to_account_id": to.id,
        "transferred_at": stamp, "price": money(price) if price is not None else None,
    }
    entry = append_ledger(session, "transfer", t.title_number, stamp, payload)
    tr = TitleTransfer(
        title_number=t.title_number, seq=seq, from_account_id=t.holder_account_id,
        to_account_id=to.id, transferred_at=stamp,
        price=payload["price"], ledger_hash=entry.entry_hash,
    )
    t.holder_account_id = to.id
    session.add(tr)
    session.add(t)
    session.flush()
    return tr


def verify_title(session: Session, t: Title) -> dict:
    """Recompute the whole ledger chain and compare it with the stored title."""
    problems: list[str] = []
    entries = list(session.exec(select(LedgerEntry).order_by(LedgerEntry.seq)).all())
    prev = GENESIS
    mine: list[LedgerEntry] = []
    for i, e in enumerate(entries, start=1):
        if e.seq != i:
            problems.append(f"ledger sequence gap before entry {e.seq}")
        if e.prev_hash != prev:
            problems.append(f"ledger entry {e.seq}: previous-hash link broken")
        if entry_hash(e.prev_hash, e.seq, e.kind, e.title_number, e.recorded_at, e.payload_json) != e.entry_hash:
            problems.append(f"ledger entry {e.seq}: hash does not match its contents")
        prev = e.entry_hash
        if e.title_number == t.title_number:
            mine.append(e)

    issues = [e for e in mine if e.kind == "issue"]
    if len(issues) != 1:
        problems.append("title has no single issuance entry in the ledger")
    else:
        if json.loads(issues[0].payload_json) != title_fields(t):
            problems.append("title fields differ from the ledger record (tampering)")
        if issues[0].entry_hash != t.issue_hash:
            problems.append("stored issue hash differs from the ledger")

    # Replay the chain of custody.
    holder = t.buyer_account_id
    ledger_transfers = [json.loads(e.payload_json) for e in mine if e.kind == "transfer"]
    stored = transfers_for(session, t.title_number)
    if len(stored) != len(ledger_transfers):
        problems.append("transfer records differ from the ledger")
    for p in ledger_transfers:
        if p["from_account_id"] != holder:
            problems.append(f"transfer {p['transfer_seq']}: not made by the holder at that time")
        holder = p["to_account_id"]
    for s, p in zip(stored, ledger_transfers):
        if (s.from_account_id, s.to_account_id, s.transferred_at, s.price) != (
            p["from_account_id"], p["to_account_id"], p["transferred_at"], p["price"]
        ):
            problems.append(f"transfer {s.seq}: stored record differs from the ledger")
    if holder != t.holder_account_id:
        problems.append("current holder differs from the chain of custody")

    return {
        "title_number": t.title_number,
        "valid": not problems,
        "status": "valid" if not problems else "invalid",
        "issue_hash": t.issue_hash,
        "ledger_entries_checked": len(entries),
        "transfers": len(ledger_transfers),
        "problems": problems,
    }


def custody_chain(session: Session, t: Title, names: dict[int, str] | None) -> list[dict]:
    """Chain of custody. names=None gives an anonymized chain."""
    def who(aid: int) -> str:
        return names.get(aid, "Unknown") if names is not None else "Anonymous participant"

    chain = [{"step": 0, "event": "Issued at auction", "from": who(t.seller_account_id),
              "to": who(t.buyer_account_id), "at": t.issued_at, "price": None}]
    for tr in transfers_for(session, t.title_number):
        chain.append({"step": tr.seq, "event": "Transfer / resale", "from": who(tr.from_account_id),
                      "to": who(tr.to_account_id), "at": tr.transferred_at, "price": tr.price})
    return chain
