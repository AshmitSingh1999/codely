# Design ticket booking (Ticketmaster)

Two problems hide in this question. One is correctness: a seat must never be sold twice. The other is load: a popular on-sale sends most of a day's traffic in one minute, for a few thousand rows. Solve them separately.

## Requirements

**Functional**

1. Browse an event and see a seat map with availability.
2. Hold up to 6 chosen seats for 8 minutes while paying.
3. Pay and receive tickets. Unpaid seats return to sale.

**Non-functional**

- A seat has at most one confirmed order. This is the only strictly consistent rule in the system.
- The seat map may be 5 seconds stale; the hold decides.
- p99 for a hold under 500 ms for admitted shoppers.
- An on-sale for one event must not slow other events.

**Out of scope:** resale, dynamic pricing, venue map editing, ticket scanning, fraud scoring beyond basic bot limits.

## Estimates

Assumptions: 500,000 tickets sold per day across the platform. One hot on-sale has 50,000 seats, 2.5 seats per order, and 2M people waiting. A shopper stays 8 minutes and half of them buy.

```
platform average = 500,000 / 86,400         = 6 tickets per second
hot event orders = 50,000 / 2.5             = 20,000 orders
unprotected      = 2M x 1 refresh per 5 s   = 400,000 requests per second

admit 10,000 shoppers at a time:
turnover = 10,000 / 480 s                   = 21 new shoppers per second
orders   = 21 x 0.5                         = 10.4 per second
sell-out = 20,000 / 10.4                    = 1,920 s, about 32 minutes
holds    = 21 x 3 attempts                  = 63 per second
```

**Conclusion:** the write rate is tiny once admission is controlled. One relational primary per event shard is enough. The hard number is 400,000 requests per second, and it must be stopped before the database, not absorbed by it. Only about 40,000 of the 2M people will ever be admitted, so tell the rest early.

## API

```
GET  /events/{id}/seatmap                    -> sections, seat states, as_of
POST /events/{id}/queue                      -> signed queue token with position
POST /events/{id}/holds   {seat_ids}         -> 201 {hold_id, expires_at} or 409 {taken}
POST /orders  {hold_id, payment_method}      -> 202 {order_id}   Idempotency-Key required
GET  /orders/{id}                            -> PENDING | CONFIRMED | FAILED
DELETE /holds/{hold_id}
```

## Data model

| Table | Key | Main columns |
|---|---|---|
| `seat` | `(event_id, seat_id)` | `status`, `hold_id`, `hold_expires_at`, `order_id`, `price` |
| `orders` | `(event_id, order_id)` | `user_id`, `hold_id` unique, `status`, `amount`, `payment_ref` |
| `outbox` | `(event_id, id)` | event to publish after commit |

Use a relational store such as PostgreSQL because a hold changes several rows atomically. IDs for holds and orders contain the event ID, so any request can be routed. Partition by `event_id`: every seat in a hold lives on one shard, so no distributed transaction is needed. A known blockbuster gets its own shard before the sale. "My orders" is served from a copy keyed by `user_id`, fed by the outbox.

## High-level design

```mermaid
flowchart LR
  U["Fan"] --> E["CDN and edge"]
  E --> Q["Waiting room"]
  Q -->|"admission token"| G["Gateway"]
  G --> S["Seat map service"]
  G --> B["Booking service"]
  S --> R["Redis: seat state copy"]
  B --> D["PostgreSQL shard by event_id"]
  B --> P["Payment provider"]
  D --> O["Outbox relay"]
  O --> R
  O --> N["Tickets and email"]
```

**Write path.** The gateway verifies the admission token. Booking runs a conditional update on the seats and returns a hold. The user pays: booking authorises the card, turns the hold into an order in one transaction, then captures the money. The outbox relay updates the seat map copy and issues tickets.

**Read path.** The static venue drawing comes from the CDN with a long TTL. Seat states come from `seatmap:{event_id}:{section}`, cached at the edge for 2 seconds. A stale green seat produces a 409 at hold time, and the client refreshes that section.

## Deep dive 1: holding a seat without double booking

| Option | How | Weakness |
|---|---|---|
| Row lock held during checkout | `SELECT ... FOR UPDATE`, commit after payment | Ties up a connection for 8 minutes; a crash drops the hold |
| Conditional update with expiry | Short transaction writes `HELD` and a deadline | Contending buyers get an error and must choose again |
| Lock service (Redis `SET NX` with TTL) | Lock `seat:{event}:{seat}` | Two sources of truth; a lost lock or paused client can still oversell |

Choose the conditional update:

```
UPDATE seat
SET status='HELD', hold_id=:h, hold_expires_at=now() + interval '8 minutes'
WHERE event_id=:e AND seat_id=ANY(:seats)
  AND (status='AVAILABLE' OR (status='HELD' AND hold_expires_at < now()));
```

If the row count is lower than the seats requested, roll back and return 409. In PostgreSQL's Read Committed mode, a second updater waits for the first, then checks the `WHERE` clause again against the new row, so it matches nothing.

Two buyers taking overlapping groups can deadlock. Lock the rows in `seat_id` order at the start of the same short transaction, and retry if the database aborts one.

Expiry is part of the condition, so an expired hold is reclaimable at once even if the cleanup job is down. A sweeper each 30 seconds only makes the map look right.

For "best available", `FOR UPDATE SKIP LOCKED` lets parallel buyers pick different free seats instead of queuing for the same row.

> **What a senior candidate says:** "I hold a database lock for milliseconds and a business hold for minutes. A Redis lock may reduce contention, but the seat row makes the decision."

## Deep dive 2: the on-sale spike

| Option | Result |
|---|---|
| Autoscale everything | Too slow for a one-minute spike, and all writes still hit one event's rows |
| Rate limit with 429 | Protects the system, but retries decide who wins |
| Waiting room | Fans get a place, and the backend sees a fixed load |

Choose the waiting room, opened 30 minutes early. Everyone present when the sale starts receives a random position; later arrivals go behind them. Pure arrival order rewards bots that connect first. Random order is a product choice, so confirm it.

The position is inside a signed token, so the server need not look it up. The controller publishes one small object, `admitted_upto:{event_id}`, cached at the edge for 2 seconds. Two million clients poll it every 10 seconds, so the edge serves 200,000 requests per second and our servers almost none. Each client compares the value with its own number. Each second the controller counts active sessions in a Redis sorted set scored by expiry, then raises the number by the free slots.

Admitted fans receive a 10-minute token, bound to the event and account, checked at the gateway. Once they have a hold, `hold_id` lets them finish checkout even if that token expires. Account limits apply at hold time too, since a queue does not stop a person using several accounts.

> **What a senior candidate says:** "The admission rate is my main control. If hold latency rises, I admit fewer people instead of letting the database fail for everyone."

## Deep dive 3: payment finishes after the hold expires

Do not extend holds without limit, and never keep the money without a seat. When the user submits payment, extend the hold once by 3 minutes. Then:

1. Authorise the card with idempotency key `order_id:authorise`. Nothing is captured yet.
2. In one transaction, run `UPDATE seat SET status='SOLD' WHERE hold_id=:h AND status='HELD'`. If every seat matches, confirm the order and write a `capture` message to the outbox.
3. If any seat is missing, roll back and cancel the authorisation.

Step 2 deliberately ignores the clock. If the hold expired but nobody took the seats, the sale can still succeed. If somebody did, `hold_id` has changed and the update matches nothing.

The alternative, charge first and refund on failure, is simpler but takes real money for a seat we may not have. It is still needed for payment methods that cannot authorise separately.

If the provider times out, the result is **unknown**, not failed. Keep the order `PENDING`, retry with the same key, and accept the webhook. A reconciliation job checks pending orders every minute.

> **What a senior candidate says:** "The seat row decides who wins, and `hold_id` works as a fencing token. A late payment either still owns the seat or gets its authorisation cancelled."

## Failure modes

- **Booking server dies after a hold:** the hold expires in the row. No cleanup is needed.
- **It dies after authorising:** reconciliation finds the `PENDING` order and finishes or cancels it.
- **Database primary fails:** pause admission and promote a synchronous replica. An asynchronous one could forget a sale.
- **Redis fails:** the seat map becomes stale or coarse, and holds still work. The controller stops admitting until it can count sessions.
- **Capture fails after confirmation:** retry from the outbox; if it is finally refused, cancel the order and release the seats.

## Trade-offs

- An 8-minute hold is friendlier than 3 minutes, but abandoned seats stay hidden longer.
- One shard per event avoids distributed transactions, but caps the write rate of a single event.
- The waiting room trades a quick answer for a stable one, and adds a component that must survive the full spike.

## Follow-ups

- **General admission, no seats?** One counter row becomes hot. Create one row per ticket and use `SKIP LOCKED`, or split the counter into 20 buckets.
- **Multi-region?** Give each event one home region for writes; serve maps everywhere.
- **Can the seat map be pushed?** Yes, over server-sent events to admitted shoppers only. Two-second polling is simpler.
- **How do you test it?** Run thousands of concurrent holds on a few seats, then assert one confirmed order per seat.

## Rubric

- Separates the correctness problem from the load problem
- Uses a short conditional write, and explains why locks are not held during payment
- Makes expiry safe without depending on a background job
- Rejects a lock service as the only guard, with a reason
- Sizes admission from shopper time and concurrency
- Handles late, unknown and duplicate payment results
- Partitions by event and explains the hot-event limit
- States which reads may be stale

## Sources

- [PostgreSQL: transaction isolation](https://www.postgresql.org/docs/current/transaction-iso.html)
- [PostgreSQL: explicit locking](https://www.postgresql.org/docs/15/explicit-locking.html)
- [PostgreSQL: SKIP LOCKED](https://www.postgresql.org/about/featurematrix/detail/skip-locked-clause/)
- [Martin Kleppmann: how to do distributed locking](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)
- [Ticketmaster: how the queue works](https://discover.ticketmaster.com/how-ticketmaster-queue-works/)
- [Stripe: place a hold on a payment method](https://docs.stripe.com/payments/place-a-hold-on-a-payment-method)
- [Stripe: idempotent requests](https://docs.stripe.com/api/idempotent_requests)
