# GPU Compute Capacity Auction

**Portfolio project #13.** An extra piece Daniel added beyond the 12 projects in [@suraj_sharma14's FDE project list](https://x.com/suraj_sharma14/status/2125197762752806998).

A small, local demo of a **uniform-price double auction for GPU compute capacity**. Sellers post a minimum price, buyers post a maximum price, and each standardized product clears at **one price**.

This is a **portfolio demo**, not a real exchange and not production software. Every participant, order, and price is **sample data**. No real money moves, there are no accounts or payments, and **no real institution participates**. The university and regional data center sellers are fictional.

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

Or: `./run.sh`

Run the checks:

```bash
python -m unittest discover -s tests
```

The tests cover an empty book, a one-sided book, no cross, exact cross, midpoint rounding, partial fills on the bid and ask side, price-time tie-breaks, multiple products, limit checks, the sample book, and the exchange fee math (zero fee, basic math, a no-cross product, both fees combined), plus the contract-length ladder (ordering, term mapping, and deposit math).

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

## How it would be deployed

A real version would be a customer engagement, not a weekend app. A rough shape:

1. **Discovery (week 1).** Agree what a standard lot is with the customer: GPU type, node spec, region, term, service level. This is the hard part, and it is a business conversation as much as a technical one.
2. **Pilot (weeks 2–4).** Run the clearing engine as a small service behind an API. Load orders from a CSV or a simple order-entry form. Publish clearing results and an audit log of every order and fill.
3. **Controls.** Participant verification, credit or deposit checks, order limits, and a record of who submitted what and when.
4. **Settlement handoff.** The auction only sets matches and a price. Contracts, billing, and provisioning stay in the customer's existing systems.
5. **Operations.** Scheduled auction rounds, monitoring, and a replay tool so any past round can be re-cleared and explained.

For an FDE, the value is turning a vague "we have idle GPUs" problem into a standard product, a clear pricing rule, and a result both sides can check.

## Honest limitations

- Demo only. No real orders, money, accounts, identity checks, or settlement.
- One call auction per product. No continuous order book, cancellations, or order edits.
- The midpoint rule is one reasonable choice. Real auctions add rules for ties in volume and price, and this demo does not model those.
- Sample prices are illustrative and loosely based on one reported auction. They are not live market data.
- Contract value is an estimate: traded GPUs × clearing price × fixed hours per term (spot counted as 1 hour).
- Fees are a simple percentage of contract value. No taxes, tiered pricing, minimum fees, network or storage specs, or service-level differences between sellers.
- The fictional university and regional sellers are an illustration only.

## Project layout

```
ai-gpu-capacity-auction/
  app.py                    Streamlit UI
  run.sh                    One-command launcher
  requirements.txt          streamlit, pandas
  README.md
  LICENSE                   MIT, Copyright (c) 2026 Daniel McBrearty
  DEMO_SCRIPT.md            ~1-minute talk track for interviews
  auction/clearing.py       Products, orders, uniform-price clearing rule, exchange fees
  auction/ladder.py         Contract-length ladder and buyer deposit math
  auction/loader.py         Sample order book loader
  data/sample_order_book.csv  Sample bids and asks (labeled sample)
  screenshots/              App screenshot
  tests/                    Unit tests for the clearing logic
  .github/workflows/ci.yml  Runs the tests on push and pull request
```

## For interviewers

If you only have a minute, open the B200 12-month product, point at the $5.00 clearing price, and explain the midpoint of 5.20 and 4.80. Then switch to the H100 US-East 1-month product to show a "No cross". The talk track is in [`DEMO_SCRIPT.md`](DEMO_SCRIPT.md).

Daniel's background is car sales, F&I, and auto software sales (Dealr.cloud), not professional software engineering. This project is meant to show he can take a market problem, agree on standard terms both sides accept, and explain the pricing math plainly.

## License

This project is released under the [MIT License](LICENSE). Copyright (c) 2026 Daniel McBrearty.
