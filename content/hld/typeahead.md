# Design search autocomplete

Autocomplete is a small lookup with a hard deadline. An answer that arrives after the next key press is worthless. The design moves work out of the request: rank ahead of time, keep everything in memory, and serve many requests before they reach a server.

## Requirements

**Functional**

1. For a typed prefix, return the 10 best full queries.
2. Rank by popularity, with recent events appearing quickly.
3. Include the user's own recent searches.
4. Remove an unsafe suggestion quickly.

**Non-functional**

- p99 under 100 ms at the client, and under 10 ms inside the service.
- A new trending query appears within 10 minutes.
- A blocked suggestion disappears within 1 minute.
- If autocomplete fails, search still works. Target 99.9%.

**Out of scope:** the search results page, spelling correction beyond a simple fallback, voice input.

## Estimates

Assumptions: 100M daily users, 5 searches each, 20 characters typed per search. Waiting 100 ms after a key press reduces 20 potential requests to 6. Peak is 3 times average. We keep 100M distinct queries.

```
searches       = 100M x 5                 = 500M per day
without delay  = 500M x 20 / 86,400       = 116,000 per second
with delay     = 500M x 6 = 3B per day    = 35,000 per second
peak           = 35,000 x 3               = 105,000 per second
after 60% served by browser and edge      = 42,000 per second at peak
bandwidth      = 105,000 x 1 KB           = 105 MB/s = 0.84 Gbit/s

query text     = 100M x (25 B + 25 B extra) = 5 GB
search log     = 500M x 100 B             = 50 GB per day
```

The 60% is an assumption, and it is the one to measure first.

**Conclusion:** the whole dataset fits in the memory of one server. So **copy** the index to every server instead of splitting it. At a load-tested 5,000 requests per second per server, 42,000 needs 9 servers, or about 18 spread over three zones to survive losing one.

## API

```
GET /v1/suggest?q=new%20y&lang=en&region=US&limit=10
200 { "q": "new y", "items": [{"text": "new york weather", "id": 91}], "v": "20260114-06" }
Cache-Control: public, max-age=300

POST /v1/suggest/events   {session, prefix, shown[], picked, position}   batched
```

The response repeats `q` so the client can match an answer to what is in the box. Personal suggestions are not in this response, which keeps it publicly cacheable.

## Data model

| Data | Store | Key |
|---|---|---|
| Raw search events | Log, then object storage | topic partitioned by hash of normalised query |
| `query_stats` | Batch tables | `(lang, region, query, day)`; count, distinct users |
| Base index | Immutable file, loaded in memory | one per `(lang, region)`, versioned |
| Trending overlay | Small in-memory map, republished each minute | `(lang, region, prefix)` |
| Blocklist | Config store with push | normalised phrase or pattern |
| Personal history | Client storage plus a key-value store | `user_id`, newest first, last 100 |

An immutable file is the right store because reads outnumber index changes enormously. There are no locks, rollout is a file swap, and rollback is loading the previous version.

## High-level design

```mermaid
flowchart LR
  U["Browser or app"] --> E["CDN edge cache"]
  E --> S["Suggest service with index in memory"]
  U -->|"searches and picks"| L["Event log"]
  L --> BA["Daily batch ranking"]
  L --> ST["Stream counts, 1-minute windows"]
  BA --> BU["Index builder"]
  BU --> OB["Object storage: versioned index"]
  OB --> S
  ST -->|"trending overlay"| S
  BL["Blocklist"] --> S
```

**Read path.** The client checks its own cache, then the edge, then a suggest server. The server normalises the prefix (lowercase, Unicode NFKC, collapsed spaces), finds its candidates, merges the trending overlay, removes blocked entries and returns 10. The client adds personal history at the top.

**Write path.** Searches go to the log. A daily job computes scores and builds a new index; a stream job maintains the overlay. Servers download each new version, load it beside the old one, warm it, then switch a pointer. Update a few servers at a time, watching the pick rate.

## Deep dive 1: the index

| Option | Lookup | Size | Fit |
|---|---|---|---|
| Database index with `LIKE 'new y%'` | Finds the range, then must sort every match by score | Smallest | Fine for an internal tool |
| Prefix table: `prefix -> top 10` | One read | Largest; each query is repeated under many prefixes | Good if served from a key-value store |
| Trie with top results stored on nodes | Walk the prefix, read the list | Medium; pointers are costly | Good in memory |
| Compressed automaton (FST) with weights | Similar walk | Compact | Good; built once, not edited |

The danger is short prefixes. For "n", a plain trie would explore millions of queries to find the best 10. Storing answers at each node fixes that.

A full prefix table is easy to calculate: 300M distinct prefixes x 10 results x 8 bytes = 24 GB of IDs, before keys and text. That needs a shared store and a network hop.

Choose a compact trie or FST per language and region, with 50 precomputed candidates on nodes that have large subtrees, and a direct search below small ones. At 4 bytes per ID, 50 candidates on about 10M such nodes add 2 GB, so it still fits. We keep 50, not 10, because blocking and trending may remove or reorder some. Elasticsearch's completion suggester uses an in-memory FST too, so it is a reasonable bought alternative.

To match words in the middle ("york weather"), index extra entries starting at later words, with lower scores. This multiplies size, so do it only for popular queries.

> **What a senior candidate says:** "It is 5 GB, so I replicate instead of sharding. If I split it across 100 servers and each were slow 1% of the time, 63% of requests would hit at least one slow server."

That figure is 1 - 0.99^100 = 63%. If the data outgrows memory, shard by language and region first, so each request still reaches one shard.

## Deep dive 2: fresh and safe ranking

The base score is a decayed count: `score = sum of daily_count x 0.5^(age_days / 7)`. A search from a week ago counts half as much as one today. Adjust it by how often people pick the suggestion when it is shown.

| Option | Delay | Problem |
|---|---|---|
| Daily rebuild only | Up to a day | Misses breaking news |
| Update counts in the live index | Seconds | Locks, inconsistent servers, easy to manipulate |
| Daily base plus a small stream overlay | Minutes | Two paths to maintain |

Choose the base plus overlay. The stream job counts 1-minute windows, compares the last 10 minutes with the normal rate for that hour, and publishes the prefixes of rising queries. Smooth the ratio by adding a constant to both sides; otherwise one search becoming three looks like a trend. Twitter reported the same kind of target, showing relevant suggestions within ten minutes of major news.

Two rules apply before anything can be suggested:

- **Privacy:** at least 50 distinct users searched it. This keeps names, phone numbers and pasted secrets out.
- **Manipulation:** count each user once per query per day, and drop known bots.

The blocklist runs at **serving** time, not only in the build, so a removal needs no new index. Purge matching edge entries as well, because the 5-minute cache would break the 1-minute target.

**Feedback loop:** suggestions get picked because they are shown. Correct for position, and count completed searches typed in full separately from picks.

> **What a senior candidate says:** "Popularity alone will eventually suggest something harmful or private. Filtering is part of the main path, with an owner and a time target."

## Deep dive 3: latency for each key press

A budget for 100 ms at p99 (approximate): 50 ms network, 10 ms edge and gateway, 10 ms service, 10 ms drawing, 20 ms spare. Facebook's engineers described over 100 ms as the point where their typeahead starts to stutter.

- **Fewer requests:** wait 100 ms after a key press, and send immediately on the first character. The wait is added to what the user feels, so do not make it long.
- **Reuse:** if "new" returned fewer than 10 items, the client can filter them for "new y" without asking.
- **Edge caching:** short prefixes repeat constantly. Key by `(q, lang, region)` with a 5-minute TTL; never include a user ID.
- **Late answers:** responses can arrive out of order. Cancel the previous request, and ignore any response whose `q` is not the current text.
- **Deadline:** after 150 ms the client gives up quietly and shows personal history only.

Should personal ranking happen on the server? It gives better results but stops shared caching. Choose a client-side merge; if experiments show real benefit, add a second personal request that may arrive later.

> **What a senior candidate says:** "The fastest request is the one I do not send. I would fix delay, client cache and edge cache before tuning the trie."

## Failure modes

- **Suggest service down:** the box behaves as plain text input. Never block the search button.
- **Bad index published:** compare size and top results with the previous version, test on a few servers, and roll back by version.
- **Stream job stops:** the overlay expires after 30 minutes; base results continue.
- **Edge cache flushed:** 105,000 requests per second would reach servers sized for 42,000. Shed load and keep a short in-process cache for hot prefixes.
- **Blocklist update fails to reach a server:** servers report their blocklist version; alert on old ones and remove them from rotation.

## Trade-offs

- Full copies make lookups quick and simple, but every server must load every new version.
- A 5-minute edge TTL removes most load and delays trending by up to 5 minutes. With a 1-minute window and 1-minute publish, that still meets 10 minutes.
- Storing 50 candidates uses more memory in return for safe filtering.

## Follow-ups

- **Typos?** If there are fewer than 3 results, try an edit distance of 1, but only for prefixes of 4 or more characters.
- **Chinese or Japanese?** Users type phonetic characters first. Index the phonetic form pointing to the final text.
- **How do you measure quality?** Pick rate, average position picked, and characters saved, compared by experiment.
- **10 times more traffic?** Add replicas. Reads scale linearly because servers share nothing.

## Rubric

- Derives request rate per key press and reduces it at the client
- Sizes the index and chooses replication over sharding with a reason
- Explains why short prefixes need precomputed results
- Compares prefix table, trie and database index
- Combines a batch index with a fast trending path
- Applies blocking at serving time with a time target
- Protects privacy with a minimum user count
- Handles out-of-order responses and degrades quietly

## Sources

- [Facebook Engineering: the life of a typeahead query](https://engineering.fb.com/2010/05/17/web/the-life-of-a-typeahead-query/)
- [Twitter: real-time related query suggestion architecture](https://arxiv.org/abs/1210.7350v1)
- [Elastic: the completion suggester](https://www.elastic.co/blog/you-complete-me)
- [Google: how autocomplete predictions work](https://support.google.com/websearch/answer/7368877)
- [Dean and Barroso: The Tail at Scale](https://pdos.csail.mit.edu/6.824/papers/tail-dean.pdf)
