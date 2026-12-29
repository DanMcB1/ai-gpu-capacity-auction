"""SQLite tables for the demo backend."""

from __future__ import annotations

from datetime import datetime
from typing import Optional

from sqlmodel import Field, SQLModel

ROLES = ("buyer", "seller")
SELLER_ORG_TYPES = ("university", "regional", "neocloud", "cloud", "enterprise", "other")
KYB_STATUSES = ("pending", "verified", "rejected")


class Account(SQLModel, table=True):
    id: Optional[int] = Field(default=None, primary_key=True)
    org_name: str
    email: str = Field(index=True, unique=True)
    password_hash: str  # pbkdf2_hmac sha256, hex
    salt: str  # hex
    role: str  # buyer | seller | admin
    org_type: str = ""  # sellers only
    kyb_status: str = "pending"  # MOCK verification status
    is_sample: bool = False  # seeded sample participant
    created_at: datetime


class SessionToken(SQLModel, table=True):
    __tablename__ = "session_tokens"

    token_hash: str = Field(primary_key=True)  # sha256 of the bearer token
    account_id: int = Field(index=True)
    created_at: datetime
    expires_at: datetime


class BookOrder(SQLModel, table=True):
    __tablename__ = "book_orders"

    id: Optional[int] = Field(default=None, primary_key=True)
    order_ref: str = Field(index=True, unique=True)  # e.g. S-001 or U-0007
    account_id: int = Field(index=True)
    side: str  # bid | ask
    gpu: str
    region: str
    term: str
    node_size: int
    price: str  # Decimal as text, USD/GPU-hr
    quantity: int
    filled: int = 0  # cumulative GPUs filled across auction runs
    status: str = "open"  # open | partial | filled | unfilled | cancelled
    seller_type: str = ""
    submitted_at: str  # sortable ISO timestamp (microseconds) for price-time priority
    is_sample: bool = False


class AuctionRun(SQLModel, table=True):
    __tablename__ = "auction_runs"

    id: Optional[int] = Field(default=None, primary_key=True)
    run_at: datetime
    provider_fee_pct: str
    buyer_fee_pct: str
    orders_in_book: int
    gpus_traded: int
    contract_value: str
    provider_fees: str
    buyer_fees: str
    exchange_revenue: str
    buyer_deposits: str


class ProductClearing(SQLModel, table=True):
    __tablename__ = "product_clearings"

    id: Optional[int] = Field(default=None, primary_key=True)
    run_id: int = Field(index=True)
    product_key: str
    gpu: str
    region: str
    term: str
    node_size: int
    cleared: bool
    clearing_price: Optional[str] = None
    traded_qty: int = 0
    contract_value: str = "0.00"
    provider_fee: str = "0.00"
    buyer_fee: str = "0.00"
    exchange_revenue: str = "0.00"
    deposit_pct: str = "0"
    buyer_deposit: str = "0.00"


class OrderFill(SQLModel, table=True):
    __tablename__ = "order_fills"

    id: Optional[int] = Field(default=None, primary_key=True)
    run_id: int = Field(index=True)
    order_id: int = Field(index=True)
    account_id: int = Field(index=True)
    product_key: str
    side: str
    quantity: int
    filled: int  # GPUs filled in this run
    unfilled: int  # GPUs still open after this run
    status: str  # filled | partial | unfilled
    clearing_price: Optional[str] = None
    deposit: str = "0.00"  # buyer deposit for this fill (bids only)


class Title(SQLModel, table=True):
    """A Compute Capacity Title: the record of one matched transfer (demo only)."""

    id: Optional[int] = Field(default=None, primary_key=True)
    title_number: str = Field(index=True, unique=True)
    issued_at: str
    run_id: int = Field(index=True)
    gpu: str
    region: str
    term: str
    node_size: int
    gpus: int
    gpu_hours: int
    clearing_price: str
    contract_value: str
    delivery_start: str
    delivery_end: str
    buyer_deposit: str
    provider_fee: str
    buyer_fee: str
    exchange_fees: str
    seller_account_id: int = Field(index=True)
    buyer_account_id: int = Field(index=True)
    seller_order_ref: str
    buyer_order_ref: str
    holder_account_id: int = Field(index=True)  # current holder
    issue_hash: str  # ledger hash of the issuance entry


class TitleTransfer(SQLModel, table=True):
    __tablename__ = "title_transfers"

    id: Optional[int] = Field(default=None, primary_key=True)
    title_number: str = Field(index=True)
    seq: int  # 1, 2, ... within the title
    from_account_id: int
    to_account_id: int
    transferred_at: str
    price: Optional[str] = None
    ledger_hash: str


class LedgerEntry(SQLModel, table=True):
    """Append-only hash chain over title issuances and transfers."""

    __tablename__ = "title_ledger"

    seq: Optional[int] = Field(default=None, primary_key=True)
    kind: str  # issue | transfer
    title_number: str = Field(index=True)
    recorded_at: str
    payload_json: str  # canonical JSON of the entry payload
    prev_hash: str
    entry_hash: str
