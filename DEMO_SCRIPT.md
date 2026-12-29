# Demo script (~1 minute)

A talk track you can say out loud in an interview. Plain language. Practice it once with the app open on the B200 12-month product.

**Setup:** `./run.sh` is already running (backend API + UI). The product picker is on **B200 | US-East | 12-month | 8x**.

---

## The talk track

"Idle GPUs are expensive to own and hard to sell. Most capacity is sold deal by deal, and every deal has different hardware, terms, and timing, so buyers and sellers can't easily compare prices.

This is a small demo of a GPU capacity auction. It's sample data, not a real exchange, and no money moves.

The first idea is standardization. A product here is a GPU type, a region, a term like spot or 12 months, and a node size. Orders only match inside the same product.

Sellers post a minimum price, buyers post a maximum. For this B200 12-month product, the bids and asks cross for 40 GPUs. The last bid that filled was 5.20, the last ask that filled was 4.80, and the clearing price is the midpoint: 5.00 dollars per GPU-hour. Everyone who trades gets that same price, and it's never worse than their own limit. Orders that didn't match stay in the book as unfilled.

The chart shows the same thing: demand steps down, supply steps up, and they cross at the clearing price.

One product, H100 one-month in US-East, doesn't cross at all, so nothing trades. That's honest too.

And the exchange gets paid too: with a 3 percent provider fee, this sample auction earns the exchange about 107,700 dollars, and sellers still get the rest.

And like electricity markets, the shorter the contract, the faster the auction runs: spot clears every few minutes with no deposit, while 12-month contracts are auctioned quarterly with a 20 percent deposit.

I also added a niche angle: idle university and regional data center capacity. If I remove those sellers, you can see how supply changes the price. And I can add a what-if order to show how one new bid moves the result.

Behind the screen there's now a backend: buyers and sellers can sign up, a demo admin approves them with mock verification, and they post bids and asks that are saved in a database.

The admin clicks Run auction now, and the results, fills, fees, and deposits are saved, and each participant sees their own fills.

And every match issues a Compute Capacity Title, like a car title for GPU time, with a tamper-evident hash and a chain of custody if it's resold."

---

## Timing notes

Spoken at a normal pace, that is about 55–60 seconds. If you have a few extra seconds, tick **Remove university / regional sellers** and say what changed. Then stop and let them ask questions.

## If they ask a follow-up

- **"Why one price for everyone?"**
  "A uniform price is easy to explain and check. Every filled buyer pays the same, every filled seller gets the same, and nobody is punished for bidding honestly within their limit."

- **"Why the midpoint?"**
  "It's one fair split of the gap between the last matched bid and ask. Other rules exist. I'd agree the rule with the customer before launch and write it down."

- **"How do you handle ties?"**
  "Same price: the earlier order fills first, then order id. It's deterministic, so any round can be replayed and explained."

- **"What would production need?"**
  "Agreed standard contracts, participant checks, deposits or credit limits, an audit log, settlement in the customer's billing systems, and scheduled rounds."

- **"Are these real prices?"**
  "No. They're sample prices, loosely based on Compute Exchange's reported December 2026 auction, where B200 cleared at 5.00 and B300 at 6.50 per GPU-hour on 12-month contracts."
