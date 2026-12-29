"""Load the sample order book from CSV."""

from __future__ import annotations

import csv
from decimal import Decimal
from pathlib import Path

from auction.clearing import Order, Product

DATA_DIR = Path(__file__).resolve().parent.parent / "data"
SAMPLE_BOOK = DATA_DIR / "sample_order_book.csv"

REQUIRED_COLUMNS = [
    "order_id", "side", "participant", "seller_type", "gpu", "region",
    "term", "node_size", "price", "quantity", "submitted_at",
]


def load_orders(path: str | Path = SAMPLE_BOOK) -> list[Order]:
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        missing = [c for c in REQUIRED_COLUMNS if c not in (reader.fieldnames or [])]
        if missing:
            raise ValueError(f"order book is missing columns: {', '.join(missing)}")
        orders = []
        seen = set()
        for row in reader:
            if row["order_id"] in seen:
                raise ValueError(f"duplicate order id {row['order_id']}")
            seen.add(row["order_id"])
            product = Product(
                gpu=row["gpu"].strip(),
                region=row["region"].strip(),
                term=row["term"].strip(),
                node_size=int(row["node_size"]),
            )
            orders.append(
                Order(
                    order_id=row["order_id"].strip(),
                    side=row["side"].strip().lower(),
                    participant=row["participant"].strip(),
                    product=product,
                    price=Decimal(row["price"]).quantize(Decimal("0.01")),
                    quantity=int(row["quantity"]),
                    submitted_at=row["submitted_at"].strip(),
                    seller_type=(row.get("seller_type") or "").strip(),
                )
            )
    return orders
