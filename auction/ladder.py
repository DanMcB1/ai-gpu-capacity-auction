"""Contract-length ladder: how often each contract length is auctioned.

The idea mirrors electricity markets. Power is sold in layers: real-time and
day-ahead markets for the next hours, then weekly, monthly, quarterly and
yearly forwards and futures. The shorter the delivery, the faster and more
often the market runs, and the less commitment either side makes.

Everything here is sample design for a portfolio demo. Only the 12-month row
is tied to a real event: Compute Exchange's Dec 2, 2026 six-hour auction for
12-month contracts starting April 1, 2027, where buyers put down 20% of the
contract value. Every other row is an illustrative design choice.
"""

from __future__ import annotations

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable

from auction.clearing import CENT, ProductResult

ILLUSTRATIVE = "Illustrative design choice"
REAL_REFERENCE = (
    "Mirrors Compute Exchange's Dec 2, 2026 six-hour auction for 12-month "
    "contracts starting April 1, 2027 (buyers put down 20%)"
)


@dataclass(frozen=True)
class LadderRow:
    key: str  # short id used to map product terms to a row
    contract_length: str
    auction_cadence: str
    bidding_window: str
    delivery_lead_time: str
    interruptible: str
    deposit_pct: Decimal  # buyer deposit, % of contract value
    # Numeric fields used only to check the ordering of the ladder.
    max_term_hours: int  # longest contract in this row
    rounds_per_year: int  # how many auctions run per year (approx.)
    lead_hours: int  # typical time from auction close to delivery start
    basis: str = ILLUSTRATIVE

    @property
    def illustrative(self) -> bool:
        return self.basis == ILLUSTRATIVE


LADDER: tuple[LadderRow, ...] = (
    LadderRow(
        key="spot",
        contract_length="Next hour to 24 hours (spot)",
        auction_cadence="Continuous, clears every 5-15 min",
        bidding_window="Always open; pay as you go",
        delivery_lead_time="Within the hour",
        interruptible="Yes (interruptible spot capacity)",
        deposit_pct=Decimal("0"),
        max_term_hours=24,
        rounds_per_year=365 * 24 * 4,  # every 15 min
        lead_hours=1,
    ),
    LadderRow(
        key="1-week",
        contract_length="1 week",
        auction_cadence="Daily",
        bidding_window="Closes the evening before",
        delivery_lead_time="Next day",
        interruptible="No",
        deposit_pct=Decimal("5"),
        max_term_hours=7 * 24,
        rounds_per_year=365,
        lead_hours=24,
    ),
    LadderRow(
        key="1-month",
        contract_length="1 month",
        auction_cadence="Weekly",
        bidding_window="A few hours",
        delivery_lead_time="Next week",
        interruptible="No",
        deposit_pct=Decimal("10"),
        max_term_hours=31 * 24,
        rounds_per_year=52,
        lead_hours=7 * 24,
    ),
    LadderRow(
        key="quarter-half",
        contract_length="Quarter / half year",
        auction_cadence="Monthly",
        bidding_window="About a day",
        delivery_lead_time="A few weeks out",
        interruptible="No",
        deposit_pct=Decimal("15"),
        max_term_hours=183 * 24,
        rounds_per_year=12,
        lead_hours=21 * 24,
    ),
    LadderRow(
        key="12-month",
        contract_length="12 months or more",
        auction_cadence="Quarterly",
        bidding_window="About 6 hours",
        delivery_lead_time="Months ahead",
        interruptible="No",
        deposit_pct=Decimal("20"),
        max_term_hours=366 * 24,
        rounds_per_year=4,
        lead_hours=90 * 24,
        basis=REAL_REFERENCE,
    ),
)

# Product terms used in the sample order book -> ladder row key.
TERM_TO_ROW = {
    "spot": "spot",
    "1-week": "1-week",
    "1-month": "1-month",
    "quarter": "quarter-half",
    "half-year": "quarter-half",
    "6-month": "quarter-half",
    "12-month": "12-month",
}


def row_for_term(term: str) -> LadderRow:
    """Return the ladder row a product term belongs to."""
    key = TERM_TO_ROW.get(term.strip().lower())
    if key is None:
        raise ValueError(f"unknown contract term: {term!r}")
    return next(r for r in LADDER if r.key == key)


def deposit_amount(contract_value: Decimal, deposit_pct: Decimal) -> Decimal:
    """Buyer deposit = contract value x deposit %, rounded half-up to the cent."""
    value = Decimal(str(contract_value))
    pct = Decimal(str(deposit_pct))
    if value < 0:
        raise ValueError("contract value cannot be negative")
    if pct < 0 or pct > 100:
        raise ValueError("deposit % must be between 0 and 100")
    return (value * pct / 100).quantize(CENT, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class ProductDeposit:
    product_key: str
    term: str
    ladder_row: str
    contract_value: Decimal
    deposit_pct: Decimal
    deposit: Decimal


def product_deposits(results: Iterable[ProductResult]) -> list[ProductDeposit]:
    """Buyer deposit each product in an auction would require, by its term."""
    rows = []
    for r in results:
        row = row_for_term(r.product.term)
        rows.append(
            ProductDeposit(
                product_key=r.product.key,
                term=r.product.term,
                ladder_row=row.contract_length,
                contract_value=r.notional,
                deposit_pct=row.deposit_pct,
                deposit=deposit_amount(r.notional, row.deposit_pct),
            )
        )
    return rows
