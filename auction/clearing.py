"""Uniform-price double auction clearing for standardized GPU capacity lots.

Clearing rule (per product, one call auction):

1. Bids are ranked by limit price, highest first. Asks are ranked by limit
   price, lowest first. Orders at the same price are ranked by submission
   time (earlier first), then by order id. This is price-time priority and
   makes every result deterministic.
2. Walk down both lists and match while the next bid's limit is greater than
   or equal to the next ask's limit. Orders may be partially filled.
3. If any quantity matched, one clearing price is set for the product: the
   midpoint of the marginal bid and the marginal ask (the limit prices of the
   last bid and last ask that received a fill), rounded half-up to the cent.
   Every matched GPU-hour trades at that single price.
4. Everything not matched is reported as an unfilled remainder.

The midpoint always lies between the marginal ask and the marginal bid, so
every filled buyer pays no more than its limit and every filled seller
receives at least its limit.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from typing import Iterable

SIDES = ("bid", "ask")
CENT = Decimal("0.01")


@dataclass(frozen=True)
class Product:
    """A standardized lot definition. Orders only match within one product."""

    gpu: str
    region: str
    term: str
    node_size: int

    @property
    def key(self) -> str:
        return f"{self.gpu} | {self.region} | {self.term} | {self.node_size}x"

    @property
    def hours(self) -> int:
        """Contract hours used only to estimate contract value in the demo."""
        return {"spot": 1, "1-month": 730, "12-month": 8784}.get(self.term, 1)


@dataclass(frozen=True)
class Order:
    order_id: str
    side: str  # "bid" (buyer, max price) or "ask" (seller, min price)
    participant: str
    product: Product
    price: Decimal  # $/GPU-hr limit
    quantity: int  # GPUs
    submitted_at: str  # ISO-like sortable timestamp
    seller_type: str = ""  # e.g. "cloud", "university", "regional" (asks only)

    def __post_init__(self) -> None:
        if self.side not in SIDES:
            raise ValueError(f"{self.order_id}: side must be 'bid' or 'ask'")
        if self.quantity <= 0:
            raise ValueError(f"{self.order_id}: quantity must be positive")
        if self.price <= 0:
            raise ValueError(f"{self.order_id}: price must be positive")
        if self.quantity % self.product.node_size != 0:
            raise ValueError(
                f"{self.order_id}: quantity {self.quantity} is not a multiple of "
                f"node size {self.product.node_size}"
            )


@dataclass
class Fill:
    order: Order
    filled: int

    @property
    def unfilled(self) -> int:
        return self.order.quantity - self.filled

    @property
    def status(self) -> str:
        if self.filled == 0:
            return "unfilled"
        if self.unfilled == 0:
            return "filled"
        return "partial"


@dataclass
class ProductResult:
    product: Product
    bids: list[Fill] = field(default_factory=list)  # in priority order
    asks: list[Fill] = field(default_factory=list)  # in priority order
    traded_qty: int = 0
    clearing_price: Decimal | None = None
    marginal_bid: Decimal | None = None
    marginal_ask: Decimal | None = None

    @property
    def cleared(self) -> bool:
        return self.traded_qty > 0

    @property
    def notional(self) -> Decimal:
        """Traded GPU-hours x clearing price x contract hours (demo estimate)."""
        if not self.cleared or self.clearing_price is None:
            return Decimal("0")
        return (self.clearing_price * self.traded_qty * self.product.hours).quantize(CENT)

    def buyer_savings(self) -> Decimal:
        """Sum over filled bids of (limit - clearing price) x filled GPUs x hours."""
        if self.clearing_price is None:
            return Decimal("0")
        total = sum(
            ((f.order.price - self.clearing_price) * f.filled for f in self.bids),
            Decimal("0"),
        )
        return (total * self.product.hours).quantize(CENT)


# ---------------- Exchange fees (business model, illustrative) ----------------

DEFAULT_PROVIDER_FEE_PCT = Decimal("3")
DEFAULT_BUYER_FEE_PCT = Decimal("0")


def _check_fee_pct(name: str, pct: Decimal) -> Decimal:
    pct = Decimal(str(pct))
    if pct < 0 or pct > 100:
        raise ValueError(f"{name} must be between 0 and 100")
    return pct


@dataclass(frozen=True)
class ProductRevenue:
    """Exchange fee math for one cleared (or uncleared) product."""

    product: Product
    contract_value: Decimal  # clearing price x GPUs filled x term hours
    provider_fee: Decimal  # paid by sellers, deducted from their payout
    buyer_fee: Decimal  # paid by buyers, added on top of the contract value
    exchange_revenue: Decimal  # provider fee + buyer fee
    seller_net: Decimal  # contract value - provider fee


@dataclass(frozen=True)
class AuctionRevenue:
    products: list[ProductRevenue]
    provider_fee_pct: Decimal
    buyer_fee_pct: Decimal

    @property
    def contract_value(self) -> Decimal:
        return sum((p.contract_value for p in self.products), Decimal("0"))

    @property
    def provider_fees(self) -> Decimal:
        return sum((p.provider_fee for p in self.products), Decimal("0"))

    @property
    def buyer_fees(self) -> Decimal:
        return sum((p.buyer_fee for p in self.products), Decimal("0"))

    @property
    def exchange_revenue(self) -> Decimal:
        return sum((p.exchange_revenue for p in self.products), Decimal("0"))

    @property
    def seller_net(self) -> Decimal:
        return sum((p.seller_net for p in self.products), Decimal("0"))

    @property
    def buyer_total(self) -> Decimal:
        return self.contract_value + self.buyer_fees


def exchange_revenue(
    results: Iterable[ProductResult],
    provider_fee_pct: Decimal | float | str = DEFAULT_PROVIDER_FEE_PCT,
    buyer_fee_pct: Decimal | float | str = DEFAULT_BUYER_FEE_PCT,
) -> AuctionRevenue:
    """Exchange revenue for an auction: a percentage of every cleared contract.

    For each product, contract value = clearing price x GPUs filled x term hours
    (the same estimate as ProductResult.notional: spot = 1 illustrative hour,
    1-month = 730 hours, 12-month = 8,784 hours). The provider fee is a percent
    of that value, taken out of what sellers receive; the optional buyer fee is
    a percent of that value, paid on top by buyers. A product that did not
    clear has a contract value of 0 and earns nothing. Fees are rounded
    half-up to the cent per product, then summed.
    """
    provider = _check_fee_pct("provider fee %", provider_fee_pct)
    buyer = _check_fee_pct("buyer fee %", buyer_fee_pct)
    rows = []
    for r in results:
        value = r.notional
        p_fee = (value * provider / 100).quantize(CENT, rounding=ROUND_HALF_UP)
        b_fee = (value * buyer / 100).quantize(CENT, rounding=ROUND_HALF_UP)
        rows.append(
            ProductRevenue(
                product=r.product,
                contract_value=value,
                provider_fee=p_fee,
                buyer_fee=b_fee,
                exchange_revenue=p_fee + b_fee,
                seller_net=value - p_fee,
            )
        )
    return AuctionRevenue(rows, provider, buyer)


def midpoint(a: Decimal, b: Decimal) -> Decimal:
    return ((a + b) / 2).quantize(CENT, rounding=ROUND_HALF_UP)


def _bid_rank(o: Order):
    return (-o.price, o.submitted_at, o.order_id)


def _ask_rank(o: Order):
    return (o.price, o.submitted_at, o.order_id)


def clear_product(product: Product, orders: Iterable[Order]) -> ProductResult:
    """Clear one product with the uniform-price rule documented above."""
    orders = [o for o in orders if o.product == product]
    bids = sorted((o for o in orders if o.side == "bid"), key=_bid_rank)
    asks = sorted((o for o in orders if o.side == "ask"), key=_ask_rank)
    bid_fills = [Fill(o, 0) for o in bids]
    ask_fills = [Fill(o, 0) for o in asks]

    i = j = 0
    traded = 0
    marginal_bid = marginal_ask = None
    while i < len(bids) and j < len(asks):
        b, a = bid_fills[i], ask_fills[j]
        if b.order.price < a.order.price:
            break
        q = min(b.unfilled, a.unfilled)
        b.filled += q
        a.filled += q
        traded += q
        marginal_bid = b.order.price
        marginal_ask = a.order.price
        if b.unfilled == 0:
            i += 1
        if a.unfilled == 0:
            j += 1

    price = midpoint(marginal_bid, marginal_ask) if traded else None
    return ProductResult(
        product=product,
        bids=bid_fills,
        asks=ask_fills,
        traded_qty=traded,
        clearing_price=price,
        marginal_bid=marginal_bid if traded else None,
        marginal_ask=marginal_ask if traded else None,
    )


def clear_all(orders: Iterable[Order]) -> list[ProductResult]:
    """Clear every product present in the book, sorted by product key."""
    orders = list(orders)
    products = sorted({o.product for o in orders}, key=lambda p: p.key)
    return [clear_product(p, orders) for p in products]


def curve_points(fills: list[Fill]) -> list[dict]:
    """Step-curve points: cumulative quantity before and after each order."""
    pts, cum = [], 0
    for f in fills:
        pts.append({"cum_qty": cum, "price": float(f.order.price)})
        cum += f.order.quantity
        pts.append({"cum_qty": cum, "price": float(f.order.price)})
    return pts
