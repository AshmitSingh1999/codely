# Design a web crawler

## Requirements

**Functional**

1. Start from seed URLs, fetch HTML pages, extract links and keep going.
2. Store page content and metadata for a downstream indexer.
3. Revisit pages, more often when they change often.

**Non-functional**

| Target | Value |
|---|---|
| Throughput | 1 billion pages per 30 days |
| Politeness | Obey robots.txt; one request at a time per host, at least 10 s between starts by default |
| Durability | A machine loss may repeat a fetch, but never forgets a discovered URL |
| Freshness | Important pages within a day, the tail within 90 days |

**Out of scope:** search ranking, running JavaScript, images and video, pages behind a login.

A question worth asking: "Is this broad crawling or a few known sites?" With a few sites, politeness caps throughput and most of this design is unnecessary.

## Estimates

Assumptions: 100 KB of HTML per page, stored at about 20 KB after compression; 2 s average fetch; peak is 2x average; 50 links per page, of which 90% are already known.

```
fetch rate      = 1B / (30 x 86,400)      = 386 per second, about 800 at peak
bandwidth       = 800 x 100 KB x 8        = 640 Mbit/s at peak, if uncompressed
open fetches    = 800 x 2 s               = 1,600 at once
content         = 1B x 20 KB              = 20 TB per month, 240 TB per year before replicas
links found     = 386 x 50                = 19,300 per second
new URLs        = 19,300 x 10%            = 1,930 per second = 5B per month
hosts needed    = 800 x 10 s gap          = 8,000 different hosts ready at any moment
one host's cap  = 86,400 / 10             = 8,640 pages per day
```

**Conclusions**

- Bandwidth and connections are modest. Twenty fetcher machines would carry 80 connections each.
- We find about five times more new URLs than we fetch, so the frontier never empties. **Priority decides what gets crawled at all.**
- A million-page site takes 1,000,000 / 8,640 = 116 days at the default gap. Adding fetchers does not help; only a faster agreed rate does.

## API

This is mostly an internal pipeline, so the interfaces are few:

- `POST /v1/seeds {urls, priority}` returns 202.
- `PUT /v1/hosts/{host}/policy {min_gap_ms, daily_budget, blocked}` for operators.
- `GET /v1/urls?url=...` returns state, last fetch and content key.
- Internal: `lease(max) -> [{url, lease_id, epoch}]` and `complete(lease_id, status, content_hash, links)`.

## Data model

| Data | Key | Store and reason |
|---|---|---|
| URL state: priority, depth, next_fetch_at, etag, last hash | partition `(host, bucket)`, sort `url_hash` (128 bits) | Wide-column store: heavy writes, simple key lookups |
| Host state: next_allowed_at, robots rules, budget, owner epoch | `host` | Same store, with conditional writes |
| Page body | `sha256(body)` | Object storage: large, immutable, identical pages stored once |
| Fetch log | topic `fetched`, keyed by host | Partitioned log, so the parser and indexer read independently |

`bucket` is `url_hash mod 64` for very large hosts and 0 otherwise, so one giant site does not create one giant partition.

## High-level design

```mermaid
flowchart LR
  S["Seeds"] --> F["Frontier shards, by host hash"]
  F -->|"lease URLs"| W["Fetchers + DNS cache"]
  W --> O[("Page store")]
  W --> L["fetched topic"]
  L --> P["Parser: extract, normalise"]
  P -->|"links, routed by host"| F
  F <--> D[("URL and host state")]
```

**Fetch path.** A frontier shard picks a host whose `next_allowed_at` has passed, saves the new `next_allowed_at`, and leases one URL for 60 s. The fetcher checks the cached robots rules, resolves DNS, downloads with a 30 s timeout and 10 MB cap, stores the body, publishes to `fetched`, then completes the lease.

**Discovery path.** The parser normalises each link, drops obvious junk, and sends it to the shard that owns the link's host. That shard checks whether the URL is known, inserts it if not, and only then acknowledges.

**Read path.** The indexer consumes `fetched` and reads bodies by content hash. It never touches the frontier.

## Deep dives

### 1. Frontier: priority and politeness together

| Option | Good | Bad |
|---|---|---|
| One global priority queue, lock per host | Exact priority order | The top is often filled by one busy host; workers spin on locked hosts |
| One queue per host, workers scan them | Polite by construction | Scanning millions of mostly waiting hosts |
| Front queues by priority feeding back queues by host | Polite and roughly prioritised | Priority is approximate |

Pick the third, the approach associated with the Mercator crawler. Each back queue holds one host. A min-heap orders hosts by `next_allowed_at`, so choosing work means popping the heap. When a back queue empties, refill it from the front queues, favouring higher priorities.

Shard by `hash(host)` across 32 shards, so one process owns a host's clock and no distributed lock sits on the fetch path. Each shard holds a 30 s ownership lease. If it dies, another shard takes over with a higher epoch, reloads host rows and waits one full gap before fetching. Conditional writes on the epoch stop the old owner from dispatching with stale state.

Three refinements matter:

- **Shared IPs.** Thousands of small hosts may sit on one server, so also cap requests per IP address.
- **Slow servers.** Use a gap of `max(10 s, 3 x last fetch time)`, and back off on 429 and 503, respecting `Retry-After`.
- **robots.txt.** The standard says not to use a cached copy for more than 24 hours unless the file is unreachable. A 4xx means the crawler may proceed; a 5xx means assume everything is disallowed.

> **What a senior candidate says:** "Politeness is a constraint per host, so I give each host one owner. That turns a distributed locking problem into a local heap."

### 2. Deduplicating URLs and content

First normalise: lowercase the scheme and host, drop fragments and default ports, resolve relative paths, and remove known tracking parameters. Do not sort or drop unknown parameters blindly, because they can change the page.

For "have I seen this URL?", with 10B URLs after about two months:

| Option | Size | Problem |
|---|---|---|
| Bloom filter, 1% false positives | 10B x 9.6 bits = 12 GB | 1% of new URLs, 19 per second, are wrongly skipped forever |
| Exact 128-bit hashes | 10B x 16 B = 160 GB, 5 GB per shard | Needs disk-backed lookups |

Pick exact hashes in the shard's embedded key-value store. At peak that is about 40,000 lookups per second, or 1,250 per shard, which is comfortable. A Bloom filter in front only saves lookups for *unseen* URLs, and here 90% are already seen, so a small cache of popular URLs helps more.

For content, `sha256` catches identical copies. Near-copies, which differ by a date or an advert, need a similarity fingerprint. Google researchers reported that 64-bit simhash with a distance of up to 3 bits worked reasonably for 8 billion pages. Compute the fingerprint inline, but find neighbours in a batch job: near-duplicates lower crawl priority rather than block storage, so a delay is fine.

> **What a senior candidate says:** "A Bloom filter's error here is silent and permanent: a page we never crawl. 160 GB over 32 shards is cheap, so I pay for exactness."

### 3. Traps and hostile pages

A calendar with a "next month" link is infinite, and every page is unique, so deduplication never triggers.

| Option | Weakness |
|---|---|
| Fixed rules: URL under 2,000 characters, depth under 20, no repeated path segments | Misses wide traps; blocks some real pages |
| Budget per host, earned by useful pages | Takes time to learn |

Use both, with the budget as the main defence. A new host gets 1,000 pages per day. Raise this if pages are linked from other sites and are not near-duplicates; cut it if they are thin or repetitive. A trap then wastes one host's budget, not the crawl. Count budgets per registered domain, because a trap can generate subdomains.

The fetcher is also a security boundary. After resolving DNS and again after each redirect, refuse private and loopback addresses; otherwise a page can point the crawler at your internal services. Cap decompressed size as well as downloaded size.

> **What a senior candidate says:** "I cannot recognise every trap, so I bound the damage any one domain can do."

## Failure modes

- **Fetcher dies.** Its leases expire after 60 s and the URLs return to their queue. A page may be fetched twice, which is harmless because bodies are keyed by hash.
- **Parser falls behind.** The topic buffers. If lag passes an hour, slow the fetchers instead of losing links.
- **State store partition unavailable.** Those hosts pause. Never fetch without saving `next_allowed_at`.
- **DNS slow.** Cache by TTL, run local resolvers, and time out at 5 s; otherwise lookups hold connections open.
- **Bad parser release.** Raw pages are kept, so replay `fetched` through the fixed version.

## Trade-offs

- Approximate priority order buys simple politeness.
- Host sharding gives cheap coordination but uneven shards. Use many virtual shards and move them.
- At-least-once fetching wastes a little bandwidth to avoid distributed transactions.
- Skipping JavaScript misses some content. Rendering costs far more per page, so reserve it for a scored subset.

## Follow-ups

- **How often do you revisit?** Start at 7 days. Halve the interval when content changed, multiply by 1.5 when it did not, within 1 hour to 90 days. Send `If-None-Match` so unchanged pages can return 304.
- **What breaks at 10x?** Hosts: 80,000 must be ready at once. Shards and storage scale; host diversity may not.
- **Several regions?** Assign each host to one region near its server. One owner per host still holds.
- **How do you know it works?** Useful pages per day, share of duplicates, frontier age by priority, 429 rate per host, and complaints.

## Rubric

- Derives fetch rate and storage, and notices that politeness limits per-host throughput
- Separates priority from politeness and explains how a ready host is chosen
- Gives each host one owner and handles owner failure
- Handles robots.txt caching and errors correctly
- Distinguishes URL dedupe, exact content dedupe and near-duplicates
- Weighs a Bloom filter's false positives against exact storage
- Bounds traps with per-domain budgets and blocks internal addresses
- Makes fetching safe to repeat after a crash

## Sources

- [RFC 9309: Robots Exclusion Protocol](https://www.rfc-editor.org/rfc/rfc9309.html)
- [Mercator: a scalable, extensible web crawler (PDF)](https://courses.cs.washington.edu/courses/cse454/13wi/papers/mercator.pdf)
- [Introduction to Information Retrieval: the URL frontier](https://nlp.stanford.edu/IR-book/html/htmledition/the-url-frontier-1.html)
- [Detecting near-duplicates for web crawling (PDF)](https://www.www2007.cpsc.ucalgary.ca/papers/paper215.pdf)
