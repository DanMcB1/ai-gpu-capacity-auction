"""Unit tests for the uniform-price double auction clearing logic."""

from __future__ import annotations

import unittest
from decimal import Decimal

from auction.clearing import Order, Product, clear_all, clear_product, midpoint
from auction.loader import load_orders

B200 = Product("B200", "US-East", "12-month", 8)
H100 = Product("H100", "US-Central", "spot", 8)
A100 = Product("A100", "US-Central", "spot", 1)


def order(oid, side, price, qty, t="2026-12-02T09:00", product=B200):
    return Order(oid, side, f"{oid} participant (sample)", product, Decimal(price), qty, t)


def filled(result, oid):
    for f in result.bids + result.asks:
        if f.order.order_id == oid:
            return f.filled
    raise AssertionError(f"{oid} not in result")


class EmptyBookTests(unittest.TestCase):
    def test_empty_book(self):
        r = clear_product(B200, [])
        self.assertEqual(r.traded_qty, 0)
        self.assertIsNone(r.clearing_price)
        self.assertFalse(r.cleared)
        self.assertEqual(r.notional, Decimal("0"))

    def test_clear_all_empty(self):
        self.assertEqual(clear_all([]), [])

    def test_one_sided_book_does_not_clear(self):
        r = clear_product(B200, [order("B1", "bid", "5.00", 8)])
        self.assertEqual(r.traded_qty, 0)
        self.assertEqual(r.bids[0].unfilled, 8)


class NoCrossTests(unittest.TestCase):
    def test_best_bid_below_best_ask(self):
        orders = [
            order("B1", "bid", "4.90", 16),
            order("S1", "ask", "5.10", 16),
        ]
        r = clear_product(B200, orders)
        self.assertEqual(r.traded_qty, 0)
        self.assertIsNone(r.clearing_price)
        self.assertEqual(r.bids[0].status, "unfilled")
        self.assertEqual(r.asks[0].status, "unfilled")


class ExactCrossTests(unittest.TestCase):
    def test_equal_limits_trade_at_that_price(self):
        orders = [order("B1", "bid", "5.00", 16), order("S1", "ask", "5.00", 16)]
        r = clear_product(B200, orders)
        self.assertEqual(r.traded_qty, 16)
        self.assertEqual(r.clearing_price, Decimal("5.00"))

    def test_midpoint_of_marginal_bid_and_ask(self):
        orders = [order("B1", "bid", "5.20", 16), order("S1", "ask", "4.80", 16)]
        r = clear_product(B200, orders)
        self.assertEqual(r.clearing_price, Decimal("5.00"))
        self.assertEqual(r.marginal_bid, Decimal("5.20"))
        self.assertEqual(r.marginal_ask, Decimal("4.80"))

    def test_midpoint_rounds_half_up_to_cent(self):
        self.assertEqual(midpoint(Decimal("0.85"), Decimal("0.80")), Decimal("0.83"))


class PartialFillTests(unittest.TestCase):
    def test_marginal_bid_partially_filled(self):
        orders = [
            order("B1", "bid", "0.95", 8, product=A100),
            order("B2", "bid", "0.85", 6, product=A100),
            order("S1", "ask", "0.80", 10, product=A100),
            order("S2", "ask", "0.90", 10, product=A100),
        ]
        r = clear_product(A100, orders)
        self.assertEqual(r.traded_qty, 10)
        self.assertEqual(filled(r, "B1"), 8)
        self.assertEqual(filled(r, "B2"), 2)
        self.assertEqual(r.bids[1].unfilled, 4)
        self.assertEqual(r.bids[1].status, "partial")
        self.assertEqual(filled(r, "S2"), 0)
        self.assertEqual(r.clearing_price, Decimal("0.83"))

    def test_marginal_ask_partially_filled(self):
        orders = [
            order("B1", "bid", "1.40", 4, product=A100),
            order("B2", "bid", "1.20", 7, product=A100),
            order("S1", "ask", "0.95", 6, product=A100),
            order("S2", "ask", "1.10", 8, product=A100),
        ]
        r = clear_product(A100, orders)
        self.assertEqual(r.traded_qty, 11)
        self.assertEqual(filled(r, "S2"), 5)
        self.assertEqual(r.asks[1].status, "partial")
        self.assertEqual(r.clearing_price, Decimal("1.15"))

    def test_filled_orders_respect_their_limits(self):
        for r in clear_all(load_orders()):
            if not r.cleared:
                continue
            for f in r.bids:
                if f.filled:
                    self.assertLessEqual(r.clearing_price, f.order.price)
            for f in r.asks:
                if f.filled:
                    self.assertGreaterEqual(r.clearing_price, f.order.price)

    def test_filled_bids_equal_filled_asks(self):
        for r in clear_all(load_orders()):
            self.assertEqual(sum(f.filled for f in r.bids), sum(f.filled for f in r.asks))
            self.assertEqual(sum(f.filled for f in r.bids), r.traded_qty)


class TieBreakTests(unittest.TestCase):
    def test_same_price_bids_earlier_order_fills_first(self):
        orders = [
            order("B-late", "bid", "2.30", 16, "2026-12-02T09:48", H100),
            order("B-early", "bid", "2.30", 16, "2026-12-02T09:22", H100),
            order("S1", "ask", "2.00", 16, product=H100),
        ]
        r = clear_product(H100, orders)
        self.assertEqual(filled(r, "B-early"), 16)
        self.assertEqual(filled(r, "B-late"), 0)

    def test_same_price_asks_earlier_order_fills_first(self):
        orders = [
            order("S-late", "ask", "2.00", 16, "2026-12-02T10:00", H100),
            order("S-early", "ask", "2.00", 16, "2026-12-02T09:00", H100),
            order("B1", "bid", "2.50", 16, product=H100),
        ]
        r = clear_product(H100, orders)
        self.assertEqual(filled(r, "S-early"), 16)
        self.assertEqual(filled(r, "S-late"), 0)

    def test_same_price_and_time_falls_back_to_order_id(self):
        orders = [
            order("B2", "bid", "2.30", 16, "2026-12-02T09:00", H100),
            order("B1", "bid", "2.30", 16, "2026-12-02T09:00", H100),
            order("S1", "ask", "2.00", 16, product=H100),
        ]
        r1 = clear_product(H100, orders)
        r2 = clear_product(H100, list(reversed(orders)))
        self.assertEqual(filled(r1, "B1"), 16)
        self.assertEqual(filled(r1, "B2"), 0)
        self.assertEqual([f.order.order_id for f in r1.bids], [f.order.order_id for f in r2.bids])

    def test_higher_price_beats_earlier_time(self):
        orders = [
            order("B-early-low", "bid", "2.10", 16, "2026-12-02T09:00", H100),
            order("B-late-high", "bid", "2.40", 16, "2026-12-02T11:00", H100),
            order("S1", "ask", "2.00", 16, product=H100),
        ]
        r = clear_product(H100, orders)
        self.assertEqual(filled(r, "B-late-high"), 16)
        self.assertEqual(filled(r, "B-early-low"), 0)


class MultipleProductTests(unittest.TestCase):
    def test_products_clear_independently(self):
        orders = [
            order("B1", "bid", "5.20", 16, product=B200),
            order("S1", "ask", "4.80", 16, product=B200),
            order("B2", "bid", "1.50", 16, product=H100),
            order("S2", "ask", "3.00", 16, product=H100),
        ]
        results = {r.product: r for r in clear_all(orders)}
        self.assertEqual(len(results), 2)
        self.assertEqual(results[B200].clearing_price, Decimal("5.00"))
        self.assertEqual(results[H100].traded_qty, 0)

    def test_same_gpu_different_term_is_a_different_product(self):
        spot = Product("H100", "US-East", "spot", 8)
        month = Product("H100", "US-East", "1-month", 8)
        orders = [order("B1", "bid", "3.00", 8, product=spot), order("S1", "ask", "2.00", 8, product=month)]
        for r in clear_all(orders):
            self.assertEqual(r.traded_qty, 0)

    def test_sample_book_loads_and_clears(self):
        orders = load_orders()
        results = {r.product.key: r for r in clear_all(orders)}
        self.assertEqual(len(results), 6)
        self.assertEqual(results["B200 | US-East | 12-month | 8x"].clearing_price, Decimal("5.00"))
        self.assertEqual(results["B300 | US-East | 12-month | 8x"].clearing_price, Decimal("6.50"))
        self.assertEqual(results["H100 | US-East | 1-month | 8x"].traded_qty, 0)
        uni = [o for o in orders if o.seller_type == "university"]
        self.assertTrue(uni)
        self.assertTrue(all("(sample)" in o.participant for o in orders))


class ValidationTests(unittest.TestCase):
    def test_rejects_bad_side(self):
        with self.assertRaises(ValueError):
            order("X", "sell", "1.00", 8)

    def test_rejects_quantity_not_multiple_of_node_size(self):
        with self.assertRaises(ValueError):
            order("X", "bid", "1.00", 4, product=B200)

    def test_rejects_non_positive_quantity(self):
        with self.assertRaises(ValueError):
            order("X", "bid", "1.00", 0, product=A100)


if __name__ == "__main__":
    unittest.main()
