# Design a distributed rate limiter

A counter is easy on one machine. The interview is about keeping it correct across many gateways, adding almost no latency, and deciding what happens when the counter store is gone.

## Requirements

**Functional**

1. Limit requests by user, API key or IP address, with different limits per endpoint.
2. Allow short bursts.
3. Return 429 with enough information for the client to back off.
4. Change rules without a deploy.

**Non-functional**

- Adds under 5 ms at p99.
- A limiter outage must not become an API outage.
- Accuracy: overshoot of a few percent is fine for general traffic. Endpoints that cost money or guard secrets need a strict limit.
- A rule change reaches every gateway within 30 seconds.

**Out of scope:** volumetric DDoS protection (done at the network edge), monthly billing quotas (they need a durable ledger), bot detection.

## Estimates

Assumptions: 500,000 requests per second at peak, 2 rules per request (user and IP), 50 gateways, 10M active users and 10M active IPs, 150 bytes per bucket including overhead.

```
checks      = 500,000 x 2          = 1M per second
memory      = 20M buckets x 150 B  = 3 GB, or 6 GB with one replica
per gateway = 500,000 / 50         = 10,000 requests per second
shards      = 1M / 100,000         = 10 at full load
            = 10 / 0.6             = 17 with headroom, so use 18
```

The 100,000 scripts per second per shard is an assumption to load test, not a guarantee.

**Conclusion.** Memory is small. Operations per second decide the shard count, so reducing round trips matters more than reducing bytes.

## API

An internal check, called by the gateway or run inside it as a library:

```
check(rules=[{key: "u:42", rule: "search"}], cost=1)
  -> {allowed, remaining, retry_after_ms}
```

What the client sees when blocked:

```
HTTP/1.1 429 Too Many Requests
Retry-After: 3
```

RFC 6585 defines 429 and makes `Retry-After` optional; always send it. Standard `RateLimit` headers are still an IETF draft, so if you publish them, document the format you use.

## Data model

| Data | Key | Value | Lifetime |
|---|---|---|---|
| Bucket | `rl:{u:42}:search` | hash: `tokens`, `updated_ms` | TTL 60 s, refreshed on use |
| Rule | `rule_id` | capacity, refill rate, scope, failure mode, version | Durable, in a relational database |

Buckets live in Redis Cluster because they are tiny, short-lived and need atomic updates in memory. The braces are a **hash tag**: only `u:42` is hashed, so all of one user's rules sit on one shard and one script can check them together. Rules live in a normal database, with a copy in each gateway's memory.

The TTL must be longer than the time to refill. A bucket of 20 refilling at 100 per minute takes 20 / 1.67 = 12 seconds, so 60 is safe: an expired bucket would have been full anyway.

## High-level design

```mermaid
flowchart LR
  C["Client"] --> G["Gateway + limiter library"]
  G -->|"atomic script"| R["Redis Cluster: buckets"]
  G -->|"allowed"| S["Backend services"]
  G -->|"429 + Retry-After"| C
  DB["Rules database"] --> P["Config publisher"]
  P -. "versioned rules" .-> G
  G -. "decisions" .-> M["Metrics"]
```

**Request path.** The gateway authenticates, finds matching rules in memory, and sends one script per shard: one for the user's rules and one for the IP, in parallel. If either refuses, it returns 429. A token already taken from the other bucket is not refunded, which errs towards strictness and avoids a cross-shard transaction.

**Rule path.** An operator edits a rule, the database commits it, and the publisher sends the new version. Gateways also poll every 20 seconds in case a message is lost, and keep their last good copy on disk so they can restart while the publisher is down.

Put the limiter in the gateway so rejected work never reaches services. Keep a small concurrency limit in each service too, since internal callers bypass the gateway.

## Deep dives

### 1. Which algorithm

| Algorithm | State per key | Behaviour |
|---|---|---|
| Fixed window | 1 counter | Up to twice the limit across a window boundary |
| Sliding log | 1 timestamp per request | Exact, but memory grows with the limit |
| Sliding window counter | 2 counters | Weights the previous window; close to exact |
| Token bucket | tokens and a time | Separate control of burst and steady rate |

The sliding counter estimates `previous x remaining fraction + current`. At a limit of 50 per minute, 15 seconds in, with 42 last minute and 18 now: 42 x 0.75 + 18 = 49.5, so the next request would reach 50.5 and is refused. Cloudflare reported that on 400 million requests this method got 0.003% of decisions wrong.

**Choice: token bucket,** because bursts are a requirement and the state is two numbers. Say what it permits: with capacity 20 and 100 per minute, one minute can admit up to 20 + 100 = 120. If the contract says "never more than 100 in any minute", use a sliding log for low limits.

> Senior line: "The algorithm follows from the promise to customers. A token bucket promises a rate plus a burst, not a hard cap per minute."

### 2. Counting correctly across nodes

If a gateway reads `tokens = 1`, and another reads the same before either writes, both allow. The read, refill, compare and write must be one atomic step.

| Option | Accuracy | Cost |
|---|---|---|
| Each gateway enforces limit / 50 | Poor: load is uneven, and scaling changes the share | No network |
| Central atomic script per request | Exact while the shard is healthy | One round trip |
| Gateways lease batches of tokens | Approximate | One trip per batch |

**Choice: a central Lua script by default.** Redis runs a script without interleaving other commands. The logic:

```
now    = redis TIME                      # one clock, not 50 gateway clocks
tokens = min(capacity, tokens + (now - updated) x rate)
if tokens >= cost: tokens -= cost, allow
else: deny, retry_after = (cost - tokens) / rate
save tokens and now, reset TTL
```

**Leases for very large customers only.** A key limited to 1M per minute gets 16,700 requests per second on a single shard. A gateway takes 100 tokens at a time, which cuts that to 167 calls per second. The error is bounded: 50 gateways can hold 50 x 100 = 5,000 unused tokens, or 0.5% of the limit. The same lease on a limit of 100 per minute would be nonsense, so batch size must scale with the limit.

Across regions, give each region its own share of the limit and rebalance every few seconds. A cross-ocean call per request breaks the 5 ms target.

> Senior line: "I choose exact counting for small limits and leases for large ones, because the acceptable error is a percentage, not a number of requests."

### 3. Fail open or fail closed

Set a 5 ms timeout on the check. After repeated failures, a circuit breaker stops calling that shard and tries again a second later.

| Choice | Result in an outage | Fits |
|---|---|---|
| Fail open | API works, no protection | General reads |
| Fail closed | Limiter outage becomes API outage | Actions that spend money, such as sending SMS |
| Local fallback | Rough protection from in-process buckets | Everything in between, including login |

**Choice: a failure mode per rule, with the local fallback as default.** Each gateway enforces `limit / 50 x 2`, where the 2 allows for uneven load. Total overshoot is at most 2x. For a limit of 100 per minute that is 4 per gateway. Stripe describes failing open when its limiter code or Redis breaks, plus a kill switch for each limiter.

Failing closed on login would lock out everyone, and failing open would invite password guessing. The local fallback serves it better.

> Senior line: "I would not choose one global answer. The rule's owner states what a wrong allow costs compared with a wrong deny."

## Failure modes

- **Shard primary dies.** A replica takes over. Replication is asynchronous, so recent decrements can be lost and some users briefly get extra requests. That is acceptable here.
- **Hot key.** One attacker's key overloads a shard. Once a key is denied, the gateway remembers that locally until `retry_after` passes and stops asking Redis.
- **Bad rule published.** A limit of 0 blocks everybody. Validate, run new rules in observe-only mode first, roll out gradually, and keep a kill switch.
- **Shared IP.** A whole office behind one address hits the IP limit. Prefer user or API key, and set IP limits high.
- **Retry storm.** Blocked clients all return at the same second. Add jitter to `Retry-After`.
- **Spoofed address.** Trust `X-Forwarded-For` only when your own proxy set it.

## Trade-offs

- Central counting costs a network trip in return for accuracy.
- The local fallback lets through up to 2x in return for availability.
- A limiter in the gateway is fast, but every gateway language needs a library. A sidecar service is easier to share and adds a hop.

The weakest part is the multi-region limit, which is only approximate. I would ask who depends on it being global.

## Follow-ups

- **How is this different from load shedding?** A rate limiter restricts one caller. A shedder drops low-priority work when the whole system is overloaded, whoever sent it.
- **How do you limit expensive requests?** Give each a cost. A search costs 1 token and an export costs 50.
- **What about slow requests?** Limit how many are in progress per user, with an expiry on each slot in case the holder crashes.
- **Why not `INCR` then `EXPIRE`?** If the client dies between them the key never expires. Put both in one script.
- **What do you alert on?** Denials per rule, check latency, fallback activations, and the share of all traffic denied.

## Rubric

- Asks what is limited, how strict it must be, and what a burst means
- Compares at least three algorithms and links the choice to the promise made
- Identifies the read-then-write race and fixes it with an atomic operation
- Uses shard operations, not memory, to size the store
- Gives a fail-open or fail-closed decision per rule, with a fallback
- Bounds the error of any approximate scheme with numbers
- Plans safe rollout: observe-only mode, gradual release, kill switch
- Returns 429 with Retry-After and considers client retries

## Sources

- [Cloudflare: how we built rate limiting capable of scaling to millions of domains](https://blog.cloudflare.com/counting-things-a-lot-of-different-things/)
- [Stripe: scaling your API with rate limiters](https://stripe.com/blog/rate-limiters)
- [Redis: rate limiter use case](https://redis.io/docs/latest/develop/use-cases/rate-limiter/)
- [Redis Cluster specification: hash tags and write safety](https://redis.io/docs/latest/operate/oss_and_stack/reference/cluster-spec/)
- [RFC 6585: 429 Too Many Requests](https://datatracker.ietf.org/doc/html/rfc6585)
- [IETF draft: RateLimit header fields](https://datatracker.ietf.org/doc/draft-ietf-httpapi-ratelimit-headers/)
