"""Tests for the demo backend: accounts, orders, auctions, and Compute Capacity Titles."""

import os
import tempfile
import unittest
from decimal import Decimal

_TMP = tempfile.TemporaryDirectory()
os.environ["AUCTION_DB_URL"] = "sqlite:///" + os.path.join(_TMP.name, "test.db")

from fastapi.testclient import TestClient  # noqa: E402
from sqlmodel import Session, select  # noqa: E402

from api import db  # noqa: E402
from api.main import app  # noqa: E402
from api.models import Title  # noqa: E402
from api.seed import DEMO_ADMIN_EMAIL, DEMO_PASSWORD  # noqa: E402
from auction.clearing import clear_all, exchange_revenue  # noqa: E402
from auction.ladder import product_deposits  # noqa: E402
from auction.loader import load_orders  # noqa: E402

B200 = {"gpu": "B200", "region": "US-East", "term": "12-month", "node_size": 8}
PW = "correct-horse-1"


def auth(token):
    return {"Authorization": f"Bearer {token}"}


class BackendTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        db.set_engine(db.make_engine("sqlite:///" + os.path.join(self.tmp.name, "t.db")))
        self.client = TestClient(app)
        self.client.__enter__()
        self.admin = self.login(DEMO_ADMIN_EMAIL, DEMO_PASSWORD)

    def tearDown(self):
        self.client.__exit__(None, None, None)
        db.get_engine().dispose()
        self.tmp.cleanup()

    # helpers
    def signup(self, email, role="buyer", org=None, org_type=None, password=PW):
        body = {"org_name": org or email.split("@")[0].title() + " Org", "email": email,
                "password": password, "role": role}
        if org_type:
            body["org_type"] = org_type
        return self.client.post("/auth/signup", json=body)

    def login(self, email, password=PW):
        r = self.client.post("/auth/login", json={"email": email, "password": password})
        self.assertEqual(r.status_code, 200, r.text)
        return r.json()["access_token"]

    def verified(self, email, role="buyer", org_type=None, org=None):
        r = self.signup(email, role, org=org, org_type=org_type)
        self.assertEqual(r.status_code, 201, r.text)
        aid = r.json()["id"]
        self.client.post(f"/admin/accounts/{aid}/approve", headers=auth(self.admin))
        return self.login(email), aid


class AccountTests(BackendTestCase):
    def test_signup_creates_pending_account_and_login_returns_token(self):
        r = self.signup("new@example.com", "seller", org_type="university")
        self.assertEqual(r.status_code, 201)
        self.assertEqual(r.json()["kyb_status"], "pending")
        self.assertEqual(r.json()["org_type"], "university")
        token = self.login("new@example.com")
        me = self.client.get("/me", headers=auth(token)).json()
        self.assertEqual(me["email"], "new@example.com")

    def test_password_is_hashed_with_salt(self):
        self.signup("hash@example.com")
        from api.models import Account
        with Session(db.get_engine()) as s:
            a = s.exec(select(Account).where(Account.email == "hash@example.com")).one()
        self.assertNotIn(PW, a.password_hash)
        self.assertEqual(len(a.salt), 32)

    def test_bad_password_rejected(self):
        self.signup("bad@example.com")
        r = self.client.post("/auth/login", json={"email": "bad@example.com", "password": "wrong-password"})
        self.assertEqual(r.status_code, 401)

    def test_short_password_and_duplicate_email_rejected(self):
        self.assertEqual(self.signup("short@example.com", password="short").status_code, 422)
        self.signup("dup@example.com")
        self.assertEqual(self.signup("dup@example.com").status_code, 409)

    def test_seller_needs_org_type(self):
        self.assertEqual(self.signup("notype@example.com", "seller").status_code, 422)

    def test_missing_or_bad_token_rejected(self):
        self.assertEqual(self.client.get("/me").status_code, 401)
        self.assertEqual(self.client.get("/me", headers=auth("nope")).status_code, 401)

    def test_logout_invalidates_token(self):
        self.signup("out@example.com")
        t = self.login("out@example.com")
        self.client.post("/auth/logout", headers=auth(t))
        self.assertEqual(self.client.get("/me", headers=auth(t)).status_code, 401)


class OrderTests(BackendTestCase):
    def test_pending_account_cannot_trade(self):
        self.signup("pending@example.com")
        t = self.login("pending@example.com")
        r = self.client.post("/orders/bids", json={**B200, "price": "5.50", "quantity": 8}, headers=auth(t))
        self.assertEqual(r.status_code, 403)
        self.assertIn("pending", r.json()["detail"])

    def test_role_checks(self):
        buyer, _ = self.verified("b@example.com", "buyer")
        seller, _ = self.verified("s@example.com", "seller", org_type="regional")
        order = {**B200, "price": "5.00", "quantity": 8}
        self.assertEqual(self.client.post("/orders/asks", json=order, headers=auth(buyer)).status_code, 403)
        self.assertEqual(self.client.post("/orders/bids", json=order, headers=auth(seller)).status_code, 403)
        self.assertEqual(self.client.post("/orders/bids", json=order, headers=auth(buyer)).status_code, 201)
        self.assertEqual(self.client.post("/orders/asks", json=order, headers=auth(seller)).status_code, 201)

    def test_invalid_product_or_quantity_rejected(self):
        buyer, _ = self.verified("v@example.com")
        bad_gpu = self.client.post("/orders/bids", json={**B200, "gpu": "TPU", "price": "5", "quantity": 8}, headers=auth(buyer))
        self.assertEqual(bad_gpu.status_code, 422)
        bad_qty = self.client.post("/orders/bids", json={**B200, "price": "5", "quantity": 4}, headers=auth(buyer))
        self.assertEqual(bad_qty.status_code, 422)
        bad_term = self.client.post("/orders/bids", json={**B200, "term": "5-year", "price": "5", "quantity": 8}, headers=auth(buyer))
        self.assertEqual(bad_term.status_code, 422)

    def test_post_list_and_cancel_order(self):
        buyer, _ = self.verified("c@example.com")
        ref = self.client.post("/orders/bids", json={**B200, "price": "5.50", "quantity": 16}, headers=auth(buyer)).json()["order_ref"]
        mine = self.client.get("/orders/mine", headers=auth(buyer)).json()
        self.assertEqual([o["order_ref"] for o in mine], [ref])
        r = self.client.post(f"/orders/{ref}/cancel", headers=auth(buyer))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()["status"], "cancelled")
        book = self.client.get("/orderbook").json()
        b200 = next(b for b in book["books"] if b["product"].startswith("B200"))
        self.assertNotIn("5.50", [b["price"] for b in b200["bids"]])

    def test_cannot_cancel_someone_elses_order(self):
        a, _ = self.verified("a1@example.com")
        b, _ = self.verified("b1@example.com")
        ref = self.client.post("/orders/bids", json={**B200, "price": "5.50", "quantity": 8}, headers=auth(a)).json()["order_ref"]
        self.assertEqual(self.client.post(f"/orders/{ref}/cancel", headers=auth(b)).status_code, 404)
        self.assertEqual(self.client.get("/orders/mine", headers=auth(a)).json()[0]["status"], "open")

    def test_public_order_book_is_anonymized(self):
        buyer, _ = self.verified("secret-buyer@example.com", org="Very Secret Buyer LLC")
        self.client.post("/orders/bids", json={**B200, "price": "5.55", "quantity": 8}, headers=auth(buyer))
        r = self.client.get("/orderbook")
        text = r.text
        self.assertTrue(r.json()["anonymized"])
        for leak in ("Very Secret", "secret-buyer", "Northwind", "Midwest", "participant", "account_id", "order_ref"):
            self.assertNotIn(leak, text)
        b200 = next(b for b in r.json()["books"] if b["product"].startswith("B200"))
        self.assertIn("5.55", [b["price"] for b in b200["bids"]])
        self.assertEqual(set(b200["bids"][0]), {"price", "gpus", "partially_filled"})

    def test_seeded_from_sample_csv(self):
        book = self.client.get("/orderbook").json()["books"]
        n = sum(len(b["bids"]) + len(b["asks"]) for b in book)
        self.assertEqual(n, len(load_orders()))


class AuctionTests(BackendTestCase):
    def test_only_admin_can_run(self):
        buyer, _ = self.verified("na@example.com")
        self.assertEqual(self.client.post("/auctions/run", headers=auth(buyer)).status_code, 403)
        self.assertEqual(self.client.post("/auctions/run").status_code, 401)

    def test_run_persists_fills_fees_and_deposits(self):
        buyer, _ = self.verified("run@example.com")
        ref = self.client.post("/orders/bids", json={**B200, "price": "5.60", "quantity": 16}, headers=auth(buyer)).json()["order_ref"]
        r = self.client.post("/auctions/run", headers=auth(self.admin))
        self.assertEqual(r.status_code, 201, r.text)
        run = r.json()

        # Same result as clearing the sample book plus this bid directly.
        from auction.clearing import Order, Product
        orders = load_orders() + [Order("U-X", "bid", "x", Product(**B200), Decimal("5.60"), 16, "2026-12-29")]
        results = clear_all(orders)
        rev = exchange_revenue(results)
        self.assertEqual(run["gpus_traded"], sum(x.traded_qty for x in results))
        self.assertEqual(Decimal(run["exchange_revenue"]), rev.exchange_revenue)
        self.assertEqual(Decimal(run["buyer_deposits"]), sum(d.deposit for d in product_deposits(results)))

        saved = self.client.get(f"/auctions/{run['run_id']}").json()
        self.assertEqual(saved["exchange_revenue"], run["exchange_revenue"])
        self.assertEqual(len(saved["fills"]), len(orders))
        b200 = next(p for p in saved["products"] if p["product"].startswith("B200"))
        expected = next(x for x in results if x.product.key.startswith("B200"))
        self.assertEqual(Decimal(b200["clearing_price"]), expected.clearing_price)

        mine = self.client.get("/orders/mine", headers=auth(buyer)).json()[0]
        self.assertEqual((mine["order_ref"], mine["status"], mine["filled"]), (ref, "filled", 16))
        fills = self.client.get("/fills/mine", headers=auth(buyer)).json()
        self.assertEqual(len(fills), 1)
        self.assertEqual(fills[0]["status"], "filled")
        self.assertGreater(Decimal(fills[0]["deposit"]), 0)
        statuses = {o["status"] for o in self.client.get(f"/auctions/{run['run_id']}").json()["fills"]}
        self.assertTrue(statuses <= {"filled", "partial", "unfilled"})

    def test_unfilled_remainder_stays_in_book_and_filled_orders_leave(self):
        self.client.post("/auctions/run", headers=auth(self.admin))
        book = self.client.get("/orderbook").json()["books"]
        products = {b["product"] for b in book}
        self.assertIn("H100 | US-East | 1-month | 8x", products)  # no cross: still open
        for b in book:
            for row in b["bids"] + b["asks"]:
                self.assertGreater(row["gpus"], 0)


class TitleTests(BackendTestCase):
    def setUp(self):
        super().setUp()
        self.buyer, self.buyer_id = self.verified("holder@example.com", org="Holder Labs")
        self.other, self.other_id = self.verified("other@example.com", org="Other Compute")
        self.client.post("/orders/bids", json={**B200, "price": "5.60", "quantity": 16}, headers=auth(self.buyer))
        self.run = self.client.post("/auctions/run", headers=auth(self.admin)).json()
        self.titles = self.client.get("/titles/mine", headers=auth(self.buyer)).json()
        self.num = self.titles[0]["title_number"]

    def test_title_created_for_each_fill(self):
        issued = self.run["titles_issued"]
        self.assertGreater(len(issued), 0)
        self.assertEqual(issued[0], f"LTCX-{self.run['run_at'][:4]}-000001")
        self.assertEqual(len(self.titles), 1)
        t = self.titles[0]
        self.assertEqual(t["gpus"], 16)
        self.assertEqual(t["gpu_hours"], 16 * 8784)
        price = Decimal(t["clearing_price"])
        self.assertLessEqual(price, Decimal("5.60"))  # never worse than the buyer's limit
        self.assertEqual(Decimal(t["contract_value"]), price * 16 * 8784)
        self.assertEqual(Decimal(t["buyer_deposit"]), Decimal(t["contract_value"]) * Decimal("0.2"))
        self.assertEqual(t["buyer"], "Holder Labs")
        self.assertLess(t["delivery_start"], t["delivery_end"])
        # Titles cover every traded GPU.
        total = 0
        for n in issued:
            total += self.client.get(f"/titles/{n}").json()["gpus"]
        self.assertEqual(total, self.run["gpus_traded"])

    def test_public_title_view_is_anonymized_party_view_shows_names(self):
        public = self.client.get(f"/titles/{self.num}").json()
        self.assertTrue(public["anonymized"])
        self.assertNotIn("Holder Labs", str(public))
        party = self.client.get(f"/titles/{self.num}", headers=auth(self.buyer)).json()
        self.assertEqual(party["buyer"], "Holder Labs")

    def test_verify_valid_then_tampering_detected(self):
        v = self.client.get(f"/titles/{self.num}/verify").json()
        self.assertTrue(v["valid"])
        self.assertEqual(v["status"], "valid")
        with Session(db.get_engine()) as s:
            t = s.exec(select(Title).where(Title.title_number == self.num)).one()
            t.gpus = 999
            s.add(t)
            s.commit()
        v = self.client.get(f"/titles/{self.num}/verify").json()
        self.assertFalse(v["valid"])
        self.assertEqual(v["status"], "invalid")

    def test_ledger_tampering_detected(self):
        from api.models import LedgerEntry
        with Session(db.get_engine()) as s:
            e = s.exec(select(LedgerEntry).order_by(LedgerEntry.seq)).first()
            e.payload_json = e.payload_json.replace("\"gpus\":", "\"gpus\":9")
            s.add(e)
            s.commit()
        last = self.run["titles_issued"][-1]
        self.assertFalse(self.client.get(f"/titles/{last}/verify").json()["valid"])

    def test_holder_can_transfer_and_custody_chain_grows(self):
        r = self.client.post(f"/titles/{self.num}/transfer", json={"to_account_id": self.other_id, "price": "700000"},
                             headers=auth(self.buyer))
        self.assertEqual(r.status_code, 200, r.text)
        chain = r.json()["chain_of_custody"]
        self.assertEqual(len(chain), 2)
        self.assertEqual(chain[0]["to"], "Holder Labs")
        self.assertEqual((chain[1]["from"], chain[1]["to"], chain[1]["price"]), ("Holder Labs", "Other Compute", "700000.00"))
        self.assertEqual(r.json()["current_holder"], "Other Compute")
        self.assertTrue(self.client.get(f"/titles/{self.num}/verify").json()["valid"])
        # New holder sees it and can pass it on.
        theirs = self.client.get("/titles/mine", headers=auth(self.other)).json()
        self.assertTrue(next(t for t in theirs if t["title_number"] == self.num)["you_are_holder"])

    def test_superseded_holder_and_non_holder_cannot_transfer(self):
        third, third_id = self.verified("third@example.com")
        r = self.client.post(f"/titles/{self.num}/transfer", json={"to_account_id": self.other_id}, headers=auth(third))
        self.assertEqual(r.status_code, 403)
        self.client.post(f"/titles/{self.num}/transfer", json={"to_account_id": self.other_id}, headers=auth(self.buyer))
        again = self.client.post(f"/titles/{self.num}/transfer", json={"to_account_id": third_id}, headers=auth(self.buyer))
        self.assertEqual(again.status_code, 403)
        chain = self.client.get(f"/titles/{self.num}", headers=auth(self.other)).json()["chain_of_custody"]
        self.assertEqual(len(chain), 2)

    def test_transfer_to_unverified_or_seller_rejected(self):
        self.signup("pend2@example.com")
        seller, seller_id = self.verified("sel@example.com", "seller", org_type="neocloud")
        r = self.client.post(f"/titles/{self.num}/transfer", json={"to_account_id": seller_id}, headers=auth(self.buyer))
        self.assertEqual(r.status_code, 422)
        r = self.client.post(f"/titles/{self.num}/transfer", json={"to_email": "pend2@example.com"}, headers=auth(self.buyer))
        self.assertEqual(r.status_code, 422)

    def test_document_is_printable_html_with_watermark(self):
        r = self.client.get(f"/titles/{self.num}/document", headers=auth(self.buyer))
        self.assertEqual(r.status_code, 200)
        self.assertIn("text/html", r.headers["content-type"])
        self.assertIn("DEMO - NOT A LEGAL DOCUMENT", r.text)
        self.assertIn("COMPUTE CAPACITY TITLE", r.text)
        self.assertIn("Holder Labs", r.text)
        self.assertIn(self.titles[0]["issue_hash"], r.text)
        self.assertIn(f"/titles/{self.num}/verify", r.text)
        public = self.client.get(f"/titles/{self.num}/document").text
        self.assertNotIn("Holder Labs", public)


if __name__ == "__main__":
    unittest.main()
