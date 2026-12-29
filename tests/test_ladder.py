"""Tests for the contract-length ladder."""

import unittest
from decimal import Decimal

from auction.clearing import Product, clear_all
from auction.ladder import (
    LADDER,
    deposit_amount,
    product_deposits,
    row_for_term,
)
from auction.loader import load_orders


class LadderShapeTests(unittest.TestCase):
    def test_five_rows_shortest_first(self):
        self.assertEqual(len(LADDER), 5)
        terms = [r.max_term_hours for r in LADDER]
        self.assertEqual(terms, sorted(terms))

    def test_shorter_terms_run_more_often(self):
        rounds = [r.rounds_per_year for r in LADDER]
        self.assertTrue(all(a > b for a, b in zip(rounds, rounds[1:])), rounds)

    def test_shorter_terms_have_shorter_lead_times(self):
        leads = [r.lead_hours for r in LADDER]
        self.assertTrue(all(a < b for a, b in zip(leads, leads[1:])), leads)

    def test_deposits_rise_with_term(self):
        deposits = [r.deposit_pct for r in LADDER]
        self.assertTrue(all(a <= b for a, b in zip(deposits, deposits[1:])), deposits)
        self.assertEqual(deposits[0], Decimal("0"))

    def test_only_spot_is_interruptible(self):
        self.assertTrue(LADDER[0].interruptible.startswith("Yes"))
        self.assertTrue(all(r.interruptible == "No" for r in LADDER[1:]))

    def test_only_twelve_month_row_is_not_illustrative(self):
        self.assertEqual([r.illustrative for r in LADDER], [True, True, True, True, False])
        self.assertEqual(LADDER[-1].deposit_pct, Decimal("20"))


class TermMappingTests(unittest.TestCase):
    def test_sample_terms_map_to_rows(self):
        self.assertEqual(row_for_term("spot").deposit_pct, Decimal("0"))
        self.assertEqual(row_for_term("1-month").deposit_pct, Decimal("10"))
        self.assertEqual(row_for_term("12-month").deposit_pct, Decimal("20"))
        self.assertEqual(row_for_term("quarter").key, "quarter-half")
        self.assertEqual(row_for_term(" 1-Week ").key, "1-week")

    def test_every_sample_book_term_maps(self):
        for order in load_orders():
            row_for_term(order.product.term)

    def test_unknown_term_raises(self):
        with self.assertRaises(ValueError):
            row_for_term("3-year")


class DepositMathTests(unittest.TestCase):
    def test_basic_deposit(self):
        self.assertEqual(deposit_amount(Decimal("1000"), Decimal("20")), Decimal("200.00"))
        self.assertEqual(deposit_amount(Decimal("6059.00"), Decimal("10")), Decimal("605.90"))

    def test_zero_deposit_for_spot(self):
        self.assertEqual(deposit_amount(Decimal("147.20"), Decimal("0")), Decimal("0.00"))

    def test_rounding_half_up(self):
        self.assertEqual(deposit_amount(Decimal("0.10"), Decimal("5")), Decimal("0.01"))

    def test_invalid_inputs(self):
        with self.assertRaises(ValueError):
            deposit_amount(Decimal("-1"), Decimal("10"))
        with self.assertRaises(ValueError):
            deposit_amount(Decimal("1"), Decimal("101"))

    def test_sample_auction_deposits(self):
        results = clear_all(load_orders())
        deposits = {d.product_key: d for d in product_deposits(results)}
        b200 = deposits[Product("B200", "US-East", "12-month", 8).key]
        self.assertEqual(b200.deposit_pct, Decimal("20"))
        self.assertEqual(b200.deposit, deposit_amount(b200.contract_value, 20))
        h100_month = deposits[Product("H100", "US-East", "1-month", 8).key]
        self.assertEqual(h100_month.contract_value, Decimal("0"))
        self.assertEqual(h100_month.deposit, Decimal("0.00"))
        for d in deposits.values():
            if d.term == "spot":
                self.assertEqual(d.deposit, Decimal("0.00"))


if __name__ == "__main__":
    unittest.main()
