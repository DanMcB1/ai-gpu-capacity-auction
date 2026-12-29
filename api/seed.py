"""Seed the database on first run: a demo admin and the sample order book.

Every seeded account is fictional sample data with a published demo password.
No emails are sent.
"""

from __future__ import annotations

from sqlmodel import Session, select

from api.models import Account, BookOrder
from api.security import hash_password, utcnow
from auction.loader import load_orders

DEMO_ADMIN_EMAIL = "admin@demo.exchange"
DEMO_PASSWORD = "demo-password-123"  # demo only; shown in the UI and README


def _account(session: Session, org: str, email: str, role: str, org_type: str = "", sample: bool = True) -> Account:
    digest, salt = hash_password(DEMO_PASSWORD)
    acct = Account(
        org_name=org, email=email, password_hash=digest, salt=salt, role=role,
        org_type=org_type, kyb_status="verified", is_sample=sample, created_at=utcnow(),
    )
    session.add(acct)
    session.flush()
    return acct


def seed_if_empty(session: Session) -> bool:
    if session.exec(select(Account)).first() is not None:
        return False
    _account(session, "Demo Exchange Admin", DEMO_ADMIN_EMAIL, "admin", sample=False)
    owners: dict[str, Account] = {}
    for o in load_orders():
        if o.participant not in owners:
            role = "seller" if o.side == "ask" else "buyer"
            slug = "".join(c.lower() if c.isalnum() else "-" for c in o.participant.replace(" (sample)", ""))
            slug = "-".join(p for p in slug.split("-") if p)
            owners[o.participant] = _account(
                session, o.participant, f"{slug}@sample.demo", role,
                org_type=o.seller_type if role == "seller" else "",
            )
        session.add(
            BookOrder(
                order_ref=o.order_id,
                account_id=owners[o.participant].id,
                side=o.side,
                gpu=o.product.gpu,
                region=o.product.region,
                term=o.product.term,
                node_size=o.product.node_size,
                price=str(o.price),
                quantity=o.quantity,
                seller_type=o.seller_type,
                submitted_at=o.submitted_at,
                is_sample=True,
            )
        )
    session.commit()
    return True
