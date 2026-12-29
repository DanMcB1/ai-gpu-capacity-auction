# GPU Compute Capacity Auction

**Portfolio project #13.** An extra piece Daniel added beyond the 12 projects in [@suraj_sharma14's FDE project list](https://x.com/suraj_sharma14/status/2125197762752806998).

A small, local demo of a **uniform-price double auction for GPU compute capacity**. Sellers post a minimum price, buyers post a maximum price, and each standardized product clears at **one price**.

This is a **portfolio demo**, not a real exchange and not production software. Every participant, order, and price is **sample data**. No real money moves and there are no payments. Buyers and sellers can sign up through a small backend, but accounts and business verification are **simulated**, and **no real institution participates**. The university and regional data center sellers are fictional.

Built for **Daniel McBrearty** as part of a Forward Deployed Engineer / solutions engineer portfolio.

![App screenshot](screenshots/app-running.png)

## Customer problem

Idle compute is hard to sell.

- A GPU cluster that sits unused earns nothing, but the owner still pays for power, space, and hardware.
- Capacity is usually sold deal by deal. GPU type, node size, term, region, and contract terms differ every time, so two offers are hard to compare.
- Without a standard product, there is no shared price. Buyers and sellers negotiate in the dark, and idle capacity from smaller owners (a university research cluster, a regional data center) rarely finds a buyer.

Standardizing the product is what makes an auction possible. On December 2, 2026, Compute Exchange ran a two-sided auction for standardized 12-month GPU contracts at NVIDIA GTC DC, and reported that B200 cleared at $5.00 and B300 at $6.50 per GPU-hour ([Compute Exchange announcement](https://compute.exchange/blogs/compute-exchange-completes-inaugural-gpu-capacity-auction-at-nvidia-gtc-dc)). This demo borrows that idea at a much smaller scale. It is not affiliated with Compute Exchange.

## Design

**Standardized lots.** A product is one unique combination of:

| Field | Sample values |
| --- | --- |
| GPU type | B200, B300, H100, A100, L40S |
| Region | US-East, US-Central, US-West |
| Term | spot, 1-month, 12-month |
| Node size | 1x (single GPU), 8x (8-GPU node) |

Orders only match inside the same product. An order's quantity is in GPUs and must be a multiple of the node size.

**Orders.**
- A **seller ask** is a minimum price in $/GPU-hr plus a quantity.
- A **buyer bid** is a maximum price in $/GPU-hr plus a quantity.

**Auction type.** A call auction: all orders for a product are collected, then cleared together in one pass. There is no continuous trading.

**Niche angle.** Some sample sellers are idle university or regional data center capacity, such as *Midwest University Research Computing (sample)* and *Lakeside Regional Data Center (sample)*. A sidebar toggle removes them so you can see how price and volume change without that supply.

## Clearing rule

Each product is cleared on its own:

1. **Rank.** Bids are sorted by limit price, highest first. Asks are sorted by limit price, lowest first. Orders at the same price go by submission time (earlier first), then by order id. This tie-break is deterministic, so the same book always gives the same result.
2. **Match.** Walk down both lists and match while the next bid's limit is greater than or equal to the next ask's limit. Orders can be **partially filled**.
3. **One price.** If anything matched, the clearing price is the **midpoint of the marginal bid and the marginal ask**: the limit prices of the last bid and the last ask that received a fill. It is rounded half-up to the cent. Every matched GPU-hour trades at that one price.
4. **Remainders.** Quantity that did not match stays in the book and is shown as an unfilled remainder.

The midpoint always sits between the marginal ask and the marginal bid. So every filled buyer pays no more than its limit, and every filled seller receives at least its limit.

**Worked example (sample B200, US-East, 12-month, 8x):**

| Bids (max) | GPUs | Asks (min) | GPUs |
| --- | --- | --- | --- |
| 5.60 | 16 | 4.60 | 16 |
| 5.20 | 24 | 4.80 | 24 |
| 5.00 | 16 | 5.10 | 16 |
| 4.70 | 16 | 5.40 | 32 |

The 5.60 bid matches the 4.60 ask (16 GPUs), and the 5.20 bid matches the 4.80 ask (24 GPUs). The next pair, 5.00 against 5.10, does not cross. So 40 GPUs trade, the marginal bid is 5.20, the marginal ask is 4.80, and the clearing price is **$5.00/GPU-hr**. The sample prices are loosely based on the reported B200 and B300 results above; they are not market data.

## What's in the app

- **Clearing results by product**: status, clearing price, GPUs traded, unfilled bids and asks, and an estimated contract value.
- **Order book** for one product: bids highest first and asks lowest first, with filled, partial, and unfilled status.
- **Supply and demand step chart**: demand steps down from the highest bid, supply steps up from the lowest ask, and lines mark the clearing price and traded quantity.
- **What-if orders**: add a bid or ask in the sidebar and watch the clearing change.
- **University / regional toggle**: remove that supply and re-clear.
- **Exchange fees** (sidebar): set a provider fee % and a buyer fee %, and see what the exchange earns.
- **Exchange revenue**: total exchange revenue for the auction, cleared contract value, net payout to sellers, buyers' total, and a per-product revenue table.
- **Contract-length ladder**: how often each contract length is auctioned, its bidding window, delivery lead time, and buyer deposit, plus the deposit each product in the sample auction would require.
- **Sign up / Log in / My account / Admin** (sidebar page picker): demo accounts backed by an API and a SQLite database. See [Backend, accounts, and sign-up](#backend-accounts-and-sign-up).
- **Compute Capacity Titles**: a printable record of each matched transfer, with a hash chain and a chain of custody. See [Compute Capacity Titles](#compute-capacity-titles).

![Sign-up page](screenshots/signup.png)

![My account after posting an order](screenshots/my-account.png)

## Quick start

You need Python 3.10+. No account, no API key, no internet after the packages are installed.

```bash
git clone https://github.com/DanMcB1/ai-gpu-capacity-auction.git
cd ai-gpu-capacity-auction
python3 -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt
streamlit run app.py
```

Or: `./run.sh` (starts the backend API on port 8013 and the UI on port 8501)

Run the checks:

```bash
python -m unittest discover -s tests
```

The tests cover an empty book, a one-sided book, no cross, exact cross, midpoint rounding, partial fills on the bid and ask side, price-time tie-breaks, multiple products, limit checks, the sample book, and the exchange fee math (zero fee, basic math, a no-cross product, both fees combined), plus the contract-length ladder (ordering, term mapping, and deposit math), and the backend (sign-up and login, bad passwords, the pending-account trade block, role checks, posting and cancelling orders, auction runs that save fills and fees, order-book anonymity, title creation, hash verification and tamper detection, transfers, and the chain of custody).

## Business model / exchange revenue

A real exchange would earn a percentage of every cleared contract. The demo shows this with two sidebar settings:

- **Provider fee** (default 3%): taken out of what sellers receive.
- **Buyer fee** (default 0%): optional, paid on top by buyers.

For reference, Compute Exchange's real December 2026 auction charged providers 4% and buyers 0% ([how the auction works](https://compute.exchange/blogs/how-the-gtc-dc-capacity-auction-works)). The defaults here are illustrative, not a pricing recommendation.

**The math** (pure function `exchange_revenue` in `auction/clearing.py`):

- Contract value per product = clearing price × GPUs filled × term hours.
- Term hours: **spot = 1 hour** (an illustrative stand-in, since spot has no fixed term), **1-month = 730 hours**, **12-month = 8,784 hours** (366 days × 24, a leap year).
- Provider fee = contract value × provider fee %. Buyer fee = contract value × buyer fee %.
- Exchange revenue = provider fee + buyer fee. Net payout to sellers = contract value − provider fee.
- A product with no cross earns $0. Fees are rounded half-up to the cent per product, then summed.

**Sample auction at the defaults (3% provider, 0% buyer):**

| Product | Contract value | Exchange revenue (3%) |
| --- | --- | --- |
| B200, US-East, 12-month, 8x | $1,756,800.00 | $52,704.00 |
| B300, US-East, 12-month, 8x | $1,827,072.00 | $54,812.16 |
| H100, US-Central, spot, 8x | $147.20 | $4.42 |
| A100, US-Central, spot, 1x | $12.65 | $0.38 |
| L40S, US-West, 1-month, 1x | $6,059.00 | $181.77 |
| H100, US-East, 1-month, 8x (no cross) | $0.00 | $0.00 |
| **Total** | **$3,590,090.85** | **$107,702.73** |

Sellers would net $3,482,388.12. All figures are sample data; no real money moves.

## Why a contract-length ladder

Electricity markets sell power in layers: real-time and day-ahead markets for the next hours, then weekly, monthly, quarterly, and yearly contracts further out. This demo borrows that shape for GPU capacity: the shorter the contract, the faster and more often the auction runs. Short spot capacity clears every 5–15 minutes, can be interrupted, and needs no deposit, which suits buyers who want compute right now and sellers with idle hours to fill. Long contracts trade the other way: they are auctioned rarely, with months of lead time, so both sides can plan and finance the commitment. Deposits scale with the term because a longer contract ties up more money and carries more risk if a buyer walks away; a 12-month buyer has far more at stake than someone renting the next hour.

| Contract length | Auction cadence | Bidding window | Delivery lead time | Interruptible? | Buyer deposit % | Basis |
| --- | --- | --- | --- | --- | --- | --- |
| Next hour to 24 hours (spot) | Continuous, clears every 5–15 min | Always open; pay as you go | Within the hour | Yes | 0% | Illustrative |
| 1 week | Daily | Closes the evening before | Next day | No | 5% | Illustrative |
| 1 month | Weekly | A few hours | Next week | No | 10% | Illustrative |
| Quarter / half year | Monthly | About a day | A few weeks out | No | 15% | Illustrative |
| 12 months or more | Quarterly | About 6 hours | Months ahead | No | 20% | Mirrors Compute Exchange |

The 12-month row mirrors Compute Exchange's December 2, 2026 six-hour auction for 12-month contracts starting April 1, 2027, where buyers put down 20% of the contract value ([Blockspace](https://blockspace.media/insight/compute-exchange-nvidia-gpu-auction/), [how the auction works](https://www.compute.exchange/blogs/how-the-gtc-dc-capacity-auction-works)). Every other row, including its deposit, is an illustrative design choice. The ladder is defined in `auction/ladder.py`.

In the app, each product in the sample auction is mapped to its ladder row by term (spot → 0%, 1-month → 10%, 12-month → 20%), and the buyer deposit is contract value × that deposit %. A deposit is held as security; it is not exchange revenue.

| Product | Buyer deposit % | Buyer deposit |
| --- | --- | --- |
| B200, US-East, 12-month, 8x | 20% | $351,360.00 |
| B300, US-East, 12-month, 8x | 20% | $365,414.40 |
| H100, US-Central, spot, 8x | 0% | $0.00 |
| A100, US-Central, spot, 1x | 0% | $0.00 |
| L40S, US-West, 1-month, 1x | 10% | $605.90 |
| H100, US-East, 1-month, 8x (no cross) | 10% | $0.00 |
| **Total** | | **$717,380.30** |

## Backend, accounts, and sign-up

The demo now has a small working backend, built the same way as the Customer Admin Portal project: **FastAPI + SQLModel/SQLite**, with the Streamlit UI calling it over HTTP.

### Architecture

```mermaid
flowchart LR
  B[Buyer browser] --> UI[Streamlit UI<br/>app.py + api/ui.py]
  S[Seller browser] --> UI
  A[Demo admin] --> UI
  UI -- HTTP / JSON --> API[FastAPI backend<br/>api/main.py :8013]
  API --> DB[(SQLite<br/>data/auction.db)]
  API --> C[auction/clearing.py<br/>uniform-price clearing + fees]
  API --> L[auction/ladder.py<br/>deposits + lead times]
  API --> T[api/titles.py<br/>titles + hash-chained ledger]
  CSV[data/sample_order_book.csv] -- seeded on first run --> DB
```

The database file is created and seeded on first start: one demo admin and one verified sample account per participant in the sample order book, with that participant's orders. It is gitignored.

### Accounts and mock verification

- **Sign up** with organization name, email, password, and role (buyer or seller). Sellers also pick an organization type: university, regional, neocloud, cloud, enterprise, or other.
- Passwords are hashed with `hashlib.pbkdf2_hmac` (SHA-256, 200,000 rounds) and a random salt. No extra library.
- **Log in** returns a random bearer token. Only its SHA-256 is stored, and it expires after 12 hours.
- **MOCK business verification (KYB):** new accounts start as `pending` and cannot trade. The demo admin approves or rejects them on the Admin page. No documents are checked and no emails are sent.
- **Role checks:** buyers can only post bids, sellers can only post asks, users can only cancel their own orders, and unverified accounts cannot trade.
- Demo admin login: `admin@demo.exchange` / `demo-password-123`. Seeded sample accounts use the same password. These are published demo credentials, not secrets.

### Orders and auctions

- A verified seller posts asks and a verified buyer posts bids on a standardized product (GPU type, region, term, node size), checked against the sample products and the ladder terms. Quantity must be a multiple of the node size.
- The **public order book** shows prices and sizes only. It never shows who posted an order, matching Compute Exchange's confidentiality.
- **Run auction now** (admin) clears every product with the existing `clear_all` logic, saves the run, the clearing price per product, each order's fill, the exchange fee revenue (`exchange_revenue`), and buyer deposits (ladder logic). Orders are marked filled, partial, or unfilled. Unfilled and partly filled remainders stay in the book for the next run.
- There is no real scheduler. In production, each contract length would run on its ladder cadence: spot every 5-15 minutes, 1-week daily, 1-month weekly, quarter/half-year monthly, and 12-month quarterly.

### API endpoints

Interactive docs: `http://127.0.0.1:8013/docs`.

| Method | Path | Who | What it does |
| --- | --- | --- | --- |
| GET | `/health` | anyone | Health check |
| GET | `/products` | anyone | Allowed product fields and sample products |
| POST | `/auth/signup` | anyone | Create a buyer or seller account (starts pending) |
| POST | `/auth/login` | anyone | Log in, get a bearer token |
| POST | `/auth/logout` | logged in | End the session |
| GET | `/me` | logged in | My account and MOCK verification status |
| GET | `/admin/accounts` | admin | List accounts (`?status=pending`) |
| POST | `/admin/accounts/{id}/approve` | admin | MOCK-verify an account |
| POST | `/admin/accounts/{id}/reject` | admin | MOCK-reject an account |
| POST | `/orders/asks` | verified seller | Post an ask |
| POST | `/orders/bids` | verified buyer | Post a bid |
| GET | `/orders/mine` | logged in | My orders |
| POST | `/orders/{order_ref}/cancel` | owner or admin | Cancel an open order |
| GET | `/orderbook` | anyone | Public anonymized order book |
| POST | `/auctions/run` | admin | Clear the book, save results, issue titles |
| GET | `/auctions` | anyone | Past auction runs |
| GET | `/auctions/{run_id}` | anyone | One run: products, anonymized fills, titles |
| GET | `/fills/mine` | logged in | My fills and deposits |
| GET | `/titles/mine` | logged in | Titles I sold, bought, hold, or held |
| GET | `/buyers` | logged in | Verified buyers a title can be transferred to |
| GET | `/titles/{number}` | anyone | Title details (names only for parties and admin) |
| GET | `/titles/{number}/verify` | anyone | Recompute the hash chain: valid or invalid |
| POST | `/titles/{number}/transfer` | current holder | Transfer / resell to another verified buyer |
| GET | `/titles/{number}/document` | anyone | Printable HTML Compute Capacity Title |

## Compute Capacity Titles

A vehicle title is the document that says who owns a car, and it records each sale when the car changes hands. A **Compute Capacity Title** does the same for a block of GPU time. When an auction matches a seller's ask with a buyer's bid, the backend issues a numbered title (`LTCX-2026-000001`) for that match. It records:

- issue time and auction run
- product: GPU type, region, term, node size
- GPUs and total GPU-hours
- clearing price per GPU-hour and contract value
- delivery start and end (**illustrative**: start = auction time + the ladder lead time for the term; end = start + the term length)
- buyer deposit and exchange fees
- seller and buyer organization names on the copies seen by the parties; the public view is anonymized

**Tamper-evident ledger.** Each title and each transfer is written to an append-only ledger. Every entry stores the SHA-256 hash of its canonical JSON together with the previous entry's hash, so changing any earlier record breaks every hash after it. `GET /titles/{number}/verify` recomputes the whole chain, compares it with the stored title and transfers, and returns `valid` or `invalid`.

**Transfer / resale.** The current holder (the buyer, or whoever it was transferred to) can transfer the title to another verified buyer with an optional resale price. The transfer is added to the title's chain of custody and to the ledger. A previous holder cannot transfer it again.

**The document.** `GET /titles/{number}/document` returns a one-page printable HTML certificate with a **DEMO - NOT A LEGAL DOCUMENT** watermark, the hash, a verify link, and the chain-of-custody table. Use the browser's Print > Save as PDF for a PDF copy. In My account, holders can view, verify, and transfer their titles.

This is a demo, **not a legal instrument**. It grants no rights, moves no money, and the hash chain is only as trustworthy as the database that stores it.

![Compute Capacity Title](screenshots/title.png)

## Demo limitations (backend)

- Not production authentication: no MFA, password reset, rate limiting, or HTTPS in the local setup. Demo passwords are published.
- No real KYB. Verification is a MOCK approval by the demo admin.
- No payments, deposits actually collected, escrow, or settlement.
- SQLite file database, fine for a demo, not for concurrent production load.
- No scheduler; auctions run when the admin clicks **Run auction now**.
- Titles are demo records, not legal documents.

## How it would be deployed

A real version would be a customer engagement, not a weekend app. A rough shape:

1. **Discovery (week 1).** Agree what a standard lot is with the customer: GPU type, node spec, region, term, service level. This is the hard part, and it is a business conversation as much as a technical one.
2. **Pilot (weeks 2–4).** Run the clearing engine as a small service behind an API. Load orders from a CSV or a simple order-entry form. Publish clearing results and an audit log of every order and fill.
3. **Controls.** Participant verification, credit or deposit checks, order limits, and a record of who submitted what and when.
4. **Settlement handoff.** The auction only sets matches and a price. Contracts, billing, and provisioning stay in the customer's existing systems.
5. **Operations.** Scheduled auction rounds, monitoring, and a replay tool so any past round can be re-cleared and explained.

For an FDE, the value is turning a vague "we have idle GPUs" problem into a standard product, a clear pricing rule, and a result both sides can check.

## Honest limitations

- Demo only. No real orders, money, identity checks, or settlement. Demo accounts exist, but sign-up and verification are simulated.
- One call auction per product. No continuous order book or order edits. Open orders can be cancelled through the backend.
- The midpoint rule is one reasonable choice. Real auctions add rules for ties in volume and price, and this demo does not model those.
- Sample prices are illustrative and loosely based on one reported auction. They are not live market data.
- Contract value is an estimate: traded GPUs × clearing price × fixed hours per term (spot counted as 1 hour).
- Fees are a simple percentage of contract value. No taxes, tiered pricing, minimum fees, network or storage specs, or service-level differences between sellers.
- The fictional university and regional sellers are an illustration only.

## Project layout

```
ai-gpu-capacity-auction/
  app.py                    Streamlit UI (market view + page picker)
  api/main.py               FastAPI backend: accounts, orders, auctions, titles
  api/ui.py                 Streamlit pages: Sign up, Log in, My account, Admin
  api/titles.py             Compute Capacity Titles and hash-chained ledger
  api/models.py, db.py, security.py, seed.py   Tables, SQLite engine, password hashing, sample seed
  run.sh                    One-command launcher
  requirements.txt          streamlit, pandas, fastapi, uvicorn, sqlmodel, httpx, requests
  README.md
  LICENSE                   MIT, Copyright (c) 2026 Daniel McBrearty
  DEMO_SCRIPT.md            ~1-minute talk track for interviews
  auction/clearing.py       Products, orders, uniform-price clearing rule, exchange fees
  auction/ladder.py         Contract-length ladder and buyer deposit math
  auction/loader.py         Sample order book loader
  data/sample_order_book.csv  Sample bids and asks (labeled sample)
  screenshots/              App, sign-up, My account, and title screenshots
  tests/                    Unit tests for clearing, ladder, and the backend
  .github/workflows/ci.yml  Runs the tests on push and pull request
```

## For interviewers

If you only have a minute, open the B200 12-month product, point at the $5.00 clearing price, and explain the midpoint of 5.20 and 4.80. Then switch to the H100 US-East 1-month product to show a "No cross". The talk track is in [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md).

Daniel's background is car sales, F&I, and auto software sales (Dealr.cloud), not professional software engineering. This project is meant to show he can take a market problem, agree on standard terms both sides accept, and explain the pricing math plainly.

## License

This project is released under the [MIT License](LICENSE). Copyright (c) 2026 Daniel McBrearty.
