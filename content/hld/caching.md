# Caching: placement, invalidation, stampedes

## The problem

A cache trades freshness and complexity for lower latency and less load on the source. Adding one is easy. The interview is about the three questions that follow: how stale may the data be, what happens when the cache is empty, and what happens when it is gone.

## Options: where to cache

| Place | Good for | Watch out for |
|---|---|---|
| Browser or app | Static files, user's own data | You cannot recall it; use versioned file names |
| CDN | Media, public pages | Purge delay; leaking private responses |
| In-process memory | Small, very hot, rarely changing data | Every server has its own copy |
| Shared cache (Redis, Memcached) | Sessions, objects, computed feeds | Network hop; hot keys; one more system to run |
| Database buffer pool | Already there | Check indexes before adding a cache |

## Options: how to write

| Strategy | How it works | Choose when | Risk |
|---|---|---|---|
| Cache-aside | App reads cache, on a miss reads the database and fills it. Writes go to the database, then delete the key | Default for read-heavy data | A race can store an old value |
| Read-through | The cache loads misses itself | You want that logic in one place | Cache library must know the source |
| Write-through | Write to cache and database together | Data is read right after writing | Slower writes; caches things nobody reads |
| Write-behind | Write to cache, flush to the database later | Counters, metrics, bursts | Loses data if the cache dies first |
| Refresh-ahead | Renew popular keys before expiry | Predictable hot keys | Wasted work on wrong guesses |

```mermaid
sequenceDiagram
  participant A as App
  participant C as Cache
  participant D as Database
  A->>C: get user:42
  C-->>A: miss
  A->>D: read row
  D-->>A: row
  A->>C: set user:42 with TTL
  Note over A,D: On write, commit to the database, then delete the key
```

## Why delete instead of update

Two concurrent writers can commit in one order and reach the cache in the other, leaving the older value there. Deletes can arrive in any order with the same result; the next read loads the current row.

One race remains. Reader A misses and reads the old row. Writer B commits and deletes the key. A then stores the old value, which stays until the TTL. Fixes, by increasing strength:

1. A TTL, so any mistake is temporary. Always have one.
2. A version on each value, rejecting older writes.
3. A lease, as Facebook described for Memcache: a miss returns a token, a delete cancels it, and a late write with a cancelled token is refused.

If the process crashes between commit and delete, the stale key also survives. Driving invalidation from the database change log fixes that and adds a small delay.

## How to choose

- Start with cache-aside, delete on write, and a TTL chosen from the staleness the product accepts.
- For data that must be correct at the moment of decision, such as a balance or a seat, show the cached value but check the database inside the transaction.
- For eviction, Redis suggests `allkeys-lru` when you have no better information. LFU can do better when a stable set of keys stays popular. The `noeviction` policy makes writes fail when memory is full, which is right for a store and wrong for a cache.
- Do not cache if hit rate will be low, the query is already cheap, or nobody can say what staleness is acceptable.

## Numbers worth knowing

- Suppose a cache hit costs 1 ms and a miss adds a 20 ms query. At a 95% hit rate the average is 0.95 x 1 + 0.05 x 21 = 2 ms. The p99 is still a miss, so a cache does not fix tail latency.
- Falling from 99% to 98% hits doubles database load, because misses go from 1% to 2%.
- A shared cache in the same datacenter costs roughly one network round trip, around 0.5 ms or less. In-process access is far faster (approximate).
- Size it: 10M hot objects x 1 KB = 10 GB, plus overhead for keys and metadata.

## Failure modes

**Stampede.** A popular key expires and thousands of requests recompute it together.

| Fix | Trade-off |
|---|---|
| One request recomputes under a short lock, others wait or get the old value | The lock needs a timeout in case its holder dies |
| Serve stale while refreshing in the background | Users briefly see old data |
| Early refresh with a probability that rises near expiry | No lock, but occasional duplicate work |

**Synchronised expiry.** A warm-up job gives a million keys the same TTL. Add random jitter. Jitter spreads many keys; it does nothing for one hot key.

**Penetration.** Requests for IDs that do not exist always miss. Cache "not found" briefly, validate IDs, or put a Bloom filter in front.

**Hot key.** One key exceeds what one node can serve. Add a very short in-process cache, or replicate the key under several names and read one at random.

**Cache outage.** Traffic built for a 95% hit rate reaches the database at 20 times its usual load. Limit concurrency to the database, shed load, serve reduced pages, and warm up before restoring traffic. A timeout on cache calls is essential: a slow cache can be worse than none.

**Wrong key.** Leaving tenant, language or permission out of the key shows one user another's data. Treat this as a security bug.

## What a senior candidate says

> "Before adding a cache I would ask whether an index or replica solves it, because a cache makes correctness harder. Here reads are 200 times writes and the feed may be 30 seconds old, so it is worth it. I will use cache-aside with delete on write and a 5-minute TTL as a safety net."

> "Can the database survive the cache being empty? If not, the cache is part of our availability and needs replication, warm-up and load shedding."

## Practice prompts

1. A product page has a price, a description and a stock count. Choose a placement, TTL and invalidation method for each.
2. At 9:00 a flash-sale key expires at 50,000 reads per second and recomputing takes 200 ms. How many requests miss, and how do you stop it? (Check: up to 50,000 x 0.2 = 10,000.)
3. Users sometimes see their old profile picture after changing it. List three possible causes and how to tell them apart.

## Rubric

- Justifies the cache with a read ratio or latency target
- States the acceptable staleness for each kind of data
- Explains cache-aside with delete on write, and its remaining race
- Always pairs invalidation with a TTL
- Handles stampede, hot key, penetration and synchronised expiry separately
- Plans for a cold or failed cache
- Chooses an eviction policy that fits the access pattern
- Keeps correctness-critical decisions on the source of truth

## Sources

- [MIT 6.824: Memcache at Facebook FAQ](https://pdos.csail.mit.edu/6.824/papers/memcache-faq.txt)
- [USENIX NSDI 2013: Scaling Memcache at Facebook](https://www.usenix.org/conference/nsdi13/technical-sessions/presentation/nishtala)
- [Redis: key eviction](https://redis.io/docs/latest/develop/reference/eviction/)
- [Redis patterns: cache stampede prevention](https://redis.antirez.com/fundamental/cache-stampede-prevention.html)
- [Latency numbers every programmer should know](https://gist.github.com/jboner/2841832)
