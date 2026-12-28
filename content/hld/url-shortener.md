# Design a URL shortener

The simple version is easy, so the score comes from what you say about key generation, redirect semantics and analytics that never slow a redirect.

## Requirements

**Functional**

1. Create a short link for a long URL, with an optional custom alias and expiry.
2. Redirect a short link to its destination.
3. Show the owner click counts by day, country and referrer.

**Non-functional**

- Redirect p99 under 50 ms at the server.
- Redirects 99.99% available. Creation can be 99.9%.
- A key never points at two destinations at once. An edited or disabled link takes effect within 60 seconds.
- Click counts may lag by 5 minutes and lose a small fraction in a crash.

**Out of scope:** user accounts, billing, link-in-bio pages, unique-visitor analytics.

## Estimates

Assumptions: 100M new links a month, 100 clicks per link, 500 bytes per link, kept 5 years, peak 5x average, a month is 2.6M seconds.

```
writes   = 100M / 2.6M            = 39 per second,    about 200 at peak
clicks   = 100M x 100             = 10B per month
         = 10B / 2.6M             = 3,900 per second, about 20,000 at peak
links    = 100M x 12 x 5          = 6B
storage  = 6B x 500 B             = 3 TB, or 9 TB with 3 copies
click log= 10B x 100 B            = 1 TB per month
hot set  = 10M links x 500 B      = 5 GB
```

**Conclusions.** Writes are trivial, so key generation can afford a database check. Reads are 100 times writes and the hot set fits in memory, so cache redirects. Clicks outweigh link data (12 TB a year against 0.6 TB), so they need a separate store.

## API

```
POST /v1/links        {long_url, alias?, expires_at?}   Idempotency-Key: <uuid>
  201 {key, short_url}    409 alias taken    422 invalid or blocked URL
GET  /{key}           302 Location: <long_url>    404 unknown    410 expired or disabled
PATCH /v1/links/{key} {long_url?, disabled?}
GET  /v1/links/{key}/stats?from=&to=&group_by=country
```

The idempotency key stops a retried create from producing two links. Accept only `http` and `https` destinations.

## Data model

| Table | Key | Other fields |
|---|---|---|
| `links` | partition key `key` | long_url, owner_id, created_at, expires_at, disabled, version |
| `links_by_owner` | partition `owner_id`, sort `created_at, key` | none; a list view, updated asynchronously |
| `idempotency` | `owner_id, idempotency_key` | key; TTL 24 hours |
| `clicks_hourly` | `key, hour, country, referrer` | count; in a columnar store |

The hot path is one lookup by exact key with no joins, so a partitioned key-value store such as DynamoDB fits. It must support **insert only if absent**. Random keys spread evenly over partitions. A sharded relational database would also work; at 3 TB the choice is about operations rather than raw scale.

## High-level design

```mermaid
flowchart LR
  C["Client"] --> LB["Load balancer"]
  LB --> R["Redirect service"]
  LB --> W["Link service"]
  R --> RC["Redis: link:{key}"]
  R --> DB["Link store"]
  W --> DB
  W --> RC
  R -. "async click event" .-> Q["Partitioned log"]
  Q --> AG["Aggregator"]
  AG --> CS["Columnar click store"]
```

**Write path.** The link service validates the URL, checks it against a malware blocklist, draws a random key and does a conditional insert. On success it returns 201. On PATCH it commits, then deletes `link:{key}`.

**Read path.** The redirect service reads `link:{key}`. On a miss it reads the store and fills the cache with a 50-second TTL. Together with a 5-second in-process cache, that keeps a changed link inside the promised 60 seconds even if the delete is lost. Unknown keys are cached as "not found" for 30 seconds, because scanners probe random keys; creating a link deletes that entry. It checks `expires_at` itself, puts a click event in a memory buffer, and responds without waiting for the log.

Redirect and link services deploy separately, so a bad release of the create path cannot break existing links.

## Deep dives

### 1. Generating keys

With 62 characters, 6 positions give 62^6 = 57 billion keys and 7 give 62^7 = 3.5 trillion. Six billion links would use 11% of the first and 0.17% of the second. Use 7.

| Option | For | Against |
|---|---|---|
| Truncated hash of the URL | Same URL gives same key | Still collides; two owners sharing a key cannot have separate stats or edits |
| Counter in base 62, servers leasing ranges | No collisions | Needs an allocator; keys are sequential, so links are enumerable and volume leaks |
| Random 7 characters, conditional insert | No coordinator, hard to walk in order | Occasional retry |

**Choice: random with a conditional insert.** Even when all 6B keys exist, an insert collides 0.17% of the time, about 1 in 590. At 200 writes per second that is one retry every 3 seconds. Never do "read, then insert": two servers can both see the key free. The insert itself must be the check.

Custom aliases use the same table and the same condition, so an alias and a random key cannot clash. A 409 goes to the user rather than being retried. Never recycle expired keys, because old printed links would lead to a stranger's page.

> Senior line: "At 39 writes a second I do not need a key service. The unique constraint already gives me correctness, and the retry costs almost nothing."

### 2. 301 or 302

| | 301 Moved Permanently | 302 Found |
|---|---|---|
| Caching | Heuristically cacheable: browsers may keep it without being told to | Not cached unless headers allow it |
| Clicks seen by us | Repeat clicks can disappear | Repeat clicks reach us |
| Editing the destination | Old browsers may keep the old target | Works on the next click |
| Load | Lower | Full |

**Choice: 302 with `Cache-Control: no-store`.** Analytics and editable links are requirements, and 20,000 cached lookups a second is affordable. If the customer cared about search ranking more than analytics, a 301 with `Cache-Control: private, max-age=60` is a middle ground: it signals permanence but limits staleness.

> Senior line: "The status code is a product decision. A 301 trades my analytics and my ability to disable a phishing link for fewer requests."

### 3. Counting clicks

Running `UPDATE links SET clicks = clicks + 1` turns every read into a write, and a viral link puts them all on one row.

- **Redis `INCR` with periodic flush:** simple, but loses counts if Redis dies and cannot answer new questions later.
- **Event log and aggregation:** keeps raw events, supports new dimensions and replay, adds a pipeline.

**Choice: the log.** Each event holds `event_id, key, timestamp, country, referrer`. Partition by `event_id`, not `key`, so a viral link spreads out. Aggregators build partial counts per hour, which the columnar store sums. Consumers can see an event twice after a crash, so write each batch under its partition and offset range, and skip ranges already loaded. Raw events expire after 90 days.

Country comes from the IP address at capture; then drop the address to limit personal data. Filter known bots and link previews before reporting.

> Senior line: "I accept losing a second of clicks when a process crashes, because the alternative is a redirect that depends on Kafka. If clicks were billed, I would reverse that."

## Failure modes

- **Redis down.** The store receives up to 20,000 reads per second. Provision for it, cap concurrency, and lean on the in-process cache for the hottest links.
- **Viral link.** One Redis key takes most traffic. The in-process cache absorbs it: 20 servers refreshing every 5 seconds is about 4 reads per second.
- **Log down.** Buffer up to a fixed size, then drop clicks and count the drops. Redirects continue.
- **Store partition down.** Cached links keep working; creation retries with another random key.
- **Region down.** Redirects serve from a replica region. With asynchronous replication, links made in the last moments may return 404 until it catches up.
- **Abuse.** Rate limit creation per account, rescan destinations, and disable by setting `disabled`.

## Trade-offs

- 302 costs more requests in return for analytics and control.
- Random keys cost a rare retry in return for no coordinator.
- A 50-second TTL costs more misses in return for a hard limit on how long a bad link survives.
- Asynchronous clicks cost exactness in return for redirect speed.

The weakest part is multi-region creation: two regions could accept the same alias. I would send all creates to one home region first.

## Follow-ups

- **Can the same long URL return the same key?** Yes, per owner: keep an index on `(owner_id, hash(long_url))` and compare the full URL.
- **Are links secret?** No. Random keys slow guessing but give no access control. Private links need a login or a longer key.
- **How do you serve redirects from the edge?** Copy hot keys to edge nodes with a short TTL that fits the 60-second limit and emit clicks from there. You now need purging and edge logging.
- **What changes at 100 times the traffic?** 2M redirects per second: edge serving becomes necessary. Writes at 20,000 per second still suit a partitioned store, but 600B links would fill 17% of the 7-character space, so move to 8.
- **What do you alert on?** Redirect p99 and 5xx rate, cache hit rate, key-collision retries, log lag.

## Rubric

- Separates redirect and creation availability targets
- Derives key length from link count and shows the key-space arithmetic
- Compares key schemes and relies on an atomic conditional insert for uniqueness
- Explains 301 and 302 through caching, analytics and editability
- Keeps analytics off the redirect path and says what can be lost
- Handles cache failure, a viral key and lookups of unknown keys
- Mentions abuse: blocklists, creation limits and disabling links

## Sources

- [RFC 9110: HTTP Semantics, status codes and heuristic caching](https://www.rfc-editor.org/rfc/rfc9110.txt)
- [MDN: 302 Found](https://developer.mozilla.org/en-US/docs/Web/HTTP/Reference/Status/302)
- [cutt.ly: cache and redirects](https://cutt.ly/resources/encyclopedia/cache-and-redirects/)
- [Stripe: idempotent requests](https://docs.stripe.com/api/idempotent_requests)
- [AWS: DynamoDB condition expressions](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/Expressions.ConditionExpressions.html)
