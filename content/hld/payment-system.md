# Design a payment system

## Requirements

Scope: a platform that charges buyers for merchants through an outside payment provider, then pays the merchants.

**Functional**

1. Create a payment and report its final result.
2. Refund a payment, fully or partly.
3. Keep a ledger of what is owed to whom, and prove that it matches the provider and the bank.

**Non-functional**

| Target | Value |
|---|---|
| Correctness | One purchase intent is never charged twice; every ledger transaction balances |
| Consistency | Payment state and ledger strongly consistent; reports may lag 5 minutes |
| Availability | 99.95% for creating payments; if unsure, say "processing", never guess |
| Audit | Ledger entries are never changed or deleted, kept 7 years (assumed; ask legal) |

**Out of scope:** storing card numbers (the provider's hosted form returns a token, which keeps most card data out of our systems), fraud models, tax, currency conversion.

## Estimates

Assumptions: 10M payments per day, peak 10x average, 2 s provider call, 6 ledger entries over a payment's life, 500 bytes per entry including indexes, 0.1% of calls with no clear answer.

```
average        = 10M / 86,400       = 116 per second
peak           = 116 x 10           = 1,160, say 1,200 per second
calls in flight= 1,200 x 2 s        = 2,400
ledger         = 10M x 6 x 500 B    = 30 GB per day = 11 TB per year = 77 TB over 7 years
unclear result = 10M x 0.1%         = 10,000 per day, about 7 per minute
```

**Conclusions**

- 1,200 payments per second is not a throughput problem. This design is about correctness.
- 10,000 unclear results per day cannot be handled by people, so resolving them is a core feature.
- Ledger size needs time partitions and archiving, plus a few shards.

## API

- `POST /v1/payments` with header `Idempotency-Key`, body `{order_id, amount: 10000, currency: "USD", payment_token}`. Returns `{payment_id, status}`, where status is `succeeded`, `failed` or `processing`.
- `GET /v1/payments/{id}`
- `POST /v1/payments/{id}/refunds` with its own `Idempotency-Key`.
- `POST /v1/webhooks/{provider}` for provider events.

Amounts are integers in the currency's smallest unit. Floating point cannot represent 0.10 exactly. The merchant comes from the credentials, not the body.

## Data model

A relational database, because one transaction must cover payment state, ledger entries and the outgoing event. Shard by `merchant_id`.

| Table | Key and constraints |
|---|---|
| `idempotency_keys` | PK `(merchant_id, key)`; request_hash, payment_id, response; kept 7 days |
| `payments` | PK `(merchant_id, payment_id)`; status, amount, version; one active payment per `order_id` |
| `attempts` | PK `attempt_id`, sent to the provider as *its* idempotency key; unique `(provider, provider_ref)` |
| `ledger_txns` | PK `txn_id`; unique `(source_type, source_id)`, so one event posts once |
| `ledger_entries` | PK `(account_id, month, entry_id)`; txn_id, direction, amount, currency; partitioned by month |
| `outbox` | Unpublished events |

The rule "one active payment per order" lives in a partial unique index. It protects against a client that sends a *new* key for the same order.

## High-level design

```mermaid
flowchart LR
  C["Checkout"] --> A["Payment service"]
  A --> D[("Payments + ledger + outbox")]
  A -->|"attempt_id as key"| P["Payment provider"]
  P -->|"signed webhook"| H["Webhook intake"] --> D
  R["Resolver"] --> D
  R -->|"look up status"| P
  P -->|"daily settlement file"| X["Reconciliation"] --> D
```

**Write path**

1. In one transaction, insert the idempotency key, a payment in `processing`, and an attempt. Commit.
2. Call the provider with `attempt_id` as the key. **No database transaction is open** during the call.
3. In a second transaction, move the payment from `processing` to `succeeded`, insert the ledger entries and add an outbox row.

The commit before the call is essential. If we crash after step 2, the attempt row tells the resolver what to look for.

**Read path.** Status reads go to the primary by `payment_id`. Merchant reports read a replica or an analytics copy.

**Webhooks.** Verify the signature, store the event under its unique event ID, return 200, then process it. Events can arrive twice or out of order. Stripe, for example, documents both, and retries for up to three days in live mode. So a webhook is applied as a guarded state transition: a late `processing` event cannot undo `succeeded`.

## Deep dives

### 1. Idempotency and unknown results

A timeout does not mean failure. The charge may have happened.

| Option on timeout | Result |
|---|---|
| Mark as failed and let the user retry | Risks charging twice |
| Retry with a new key, or try another provider | Same risk, automated |
| Keep `processing`; retry with the same key, then look it up | Safe, but the user may wait |

Pick the third. The resolver finds attempts in `processing` for over 30 s and works through these steps:

1. Retry with the same `attempt_id` while the provider still remembers keys. Stripe's v1 API may remove keys once they are 24 hours old, so stop well before that.
2. Look up the charge by our reference, stored in its metadata. This is needed because Stripe's v1 API replays a saved 500 for the same key, so retrying can repeat the error forever.
3. Accept a webhook if it arrives first.
4. After 24 hours, stop retrying. Wait for the settlement file and open a case for a person.

"Not found" in a lookup is not immediate proof of failure, because the request may still be in progress. Require it to persist past the provider's stated processing time.

On our own API, the same key with the same request hash returns the stored result. The same key with a different hash is a 422. A duplicate that arrives while the first is running gets the current `processing` status.

> **What a senior candidate says:** "Unknown is a real state in my state machine. I never turn unknown into failed just because a timer fired."

### 2. The double-entry ledger

| Option | Problem or benefit |
|---|---|
| `balance` column, updated in place | Simple, but cannot explain how a number arose; a bug destroys evidence |
| Append-only entries, each transaction summing to zero | More rows; every balance can be rebuilt and checked |

Pick entries. A 100.00 payment with a 2.90 fee posts:

| Account | Debit | Credit |
|---|---|---|
| Provider receivable | 10,000 | |
| Merchant payable | | 9,710 |
| Fee revenue | | 290 |

When the provider settles and keeps 1.80 as its own charge, post debit bank 9,820, debit processing cost 180, credit provider receivable 10,000. Receivable returns to zero, which is exactly what reconciliation checks.

Correct mistakes with a reversing transaction, never an edit. Check in code that debits equal credits **per currency**, and give the service's database role no update or delete rights on entries.

**Hot accounts.** Every payment touches fee revenue. Locking one balance row would serialise all payments, so write entries without touching a balance, keep platform accounts per shard, and let a job fold entries into balance snapshots, staying a minute behind so it does not skip transactions still committing. Payouts differ, because they must not overspend: lock the merchant's account row, compute the snapshot plus newer entries, and insert the payout's debit in the same transaction. Refunds take the same lock.

> **What a senior candidate says:** "The balance is a cache of the entries. If they disagree, the entries win and someone gets paged."

### 3. Reconciliation

Internal checks cannot reveal that our view of the outside world is wrong. Compare three sources daily: our ledger, the provider's settlement file, and the bank statement. Match on `provider_ref`, amount and currency.

| Mismatch | Likely cause | Action |
|---|---|---|
| They have it, we do not | Lost response and lost webhook | Create the missing transition and entries automatically |
| We have it, they do not | Cut-off time, or a real error | Wait one file, then open a case |
| Amounts differ | Fee or partial capture | Post to a suspense account and investigate |

Alternatives are checking by API continuously or by file daily. Do both: hourly API checks shorten the time an error lives, while the file is the record that money actually moved. File import must be repeatable, so make `(file_id, row_no)` unique.

> **What a senior candidate says:** "I measure unreconciled money and its age. A suspense balance that only grows is an incident, even if every API is healthy."

## Failure modes

- **Service dies after the provider call.** The attempt is `processing`; the resolver finishes it.
- **Provider down.** Open the circuit breaker. New payments may use a second provider; payments with an unknown attempt may not.
- **Database primary lost.** Fail over to a synchronous replica. Losing acknowledged commits is not acceptable here, so accept slightly slower writes.
- **Webhook endpoint down.** The resolver polls anyway, so webhooks improve speed but correctness does not depend on them.
- **Outbox relay publishes twice.** Consumers deduplicate on event ID.

## Trade-offs

- Some buyers see "processing" instead of an instant answer. That is cheaper than double charges.
- Sharding by merchant keeps a payment in one transaction, but a huge merchant may need its own shard.
- Snapshots lag, so displayed balances can be a minute or so old while payouts stay exact.

## Follow-ups

- **Why not a distributed transaction with the provider?** It offers only an HTTP API, so there is nothing to prepare and commit. Idempotency plus reconciliation replaces it.
- **Refund larger than the payment?** Lock the payment row and check that refunds so far, including pending ones, plus this one do not exceed the captured amount.
- **What do you page on?** Any unbalanced transaction, oldest `processing` age, unreconciled amount, and success rate per provider.
- **Going multi-region?** Give each merchant a home region. Two regions accepting writes for one payment makes duplicates harder to prevent.

## Rubric

- Commits an attempt before calling the provider and holds no transaction during the call
- Uses idempotency keys on both sides and rejects a reused key with different parameters
- Treats a timeout as unknown and resolves it without a new key
- Uses integer amounts and a balanced, append-only ledger
- Works through one payment's entries correctly
- Avoids a hot balance row while keeping payouts exact
- Handles duplicate and out-of-order webhooks
- Reconciles against outside records and tracks the age of mismatches

## Sources

- [Stripe API: idempotent requests](https://docs.stripe.com/api/idempotent_requests)
- [Stripe: advanced error handling](https://docs.stripe.com/error-low-level)
- [Stripe: webhooks](https://docs.stripe.com/webhooks)
- [Modern Treasury: how to scale a ledger, part V](https://www.moderntreasury.com/journal/how-to-scale-a-ledger-part-v)
