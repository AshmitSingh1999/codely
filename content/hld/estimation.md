# Back-of-envelope estimation

## The problem

An estimate exists to choose between designs: one database or many, cache or no cache, CDN or not. You need the right power of ten, not the right digit. Spend about 4 minutes, show the arithmetic, and finish with "so this means...".

## The method

1. Start from daily active users (DAU) and actions per user.
2. Convert to average requests per second, then multiply for peak.
3. Multiply writes by item size for storage, then by retention and replicas.
4. Multiply reads by response size for bandwidth.
5. State which number breaks the simple design.

## Numbers worth knowing

All are approximate. Latencies are from a widely shared table that dates from about 2012; newer hardware is often faster, but the ratios still guide decisions.

| Quantity | Approximate value |
|---|---|
| Seconds in a day | 86,400, round to 100,000 |
| 1 million per day | 12 per second |
| 1 KB x 1 million | 1 GB |
| 1 KB x 1 billion | 1 TB |
| Main memory reference | 100 ns |
| Random 4 KB SSD read | 150 us |
| Round trip inside a datacenter | 500 us |
| Disk seek | 10 ms |
| California to Netherlands and back | 150 ms |

Rounding a day to 100,000 seconds understates the rate by about 14%. That is fine for sizing; just round the final answer up.

Downtime allowed in a 30-day month (43,200 minutes):

| Target | Downtime |
|---|---|
| 99.9% | 43 minutes |
| 99.95% | 22 minutes |
| 99.99% | 4.3 minutes |

## Worked example: photo feed

Assumptions to say aloud: 100M DAU, 20 feed views per user per day, 1 user in 10 posts one photo per day, peak is 3x average.

**Requests**

```
reads  = 100M x 20          = 2B per day
       = 2B / 86,400        = 23,000 per second
peak   = 23,000 x 3         = 70,000 per second (rounded)
writes = 100M / 10          = 10M per day
       = 10M / 86,400       = 116 per second, about 350 at peak
ratio  = 2B / 10M           = 200 reads per write
```

**Storage**, with 2.5 MB per photo including resized copies and 1 KB of metadata:

```
photos   = 10M x 2.5 MB     = 25 TB per day
         = 25 TB x 365      = 9.1 PB per year
3 copies = 9.1 PB x 3       = 27 PB per year
metadata = 10M x 1 KB       = 10 GB per day = 3.7 TB per year
```

**Bandwidth**, with 10 images of 200 KB per view, so 2 MB:

```
average = 23,000 x 2 MB     = 46 GB/s
        = 46 x 8            = 370 Gbit/s
peak    = 370 x 3           = 1.1 Tbit/s
origin at 95% CDN hit rate  = 370 x 0.05 = 18.5 Gbit/s average
```

**Conclusions**

- Images go in object storage behind a CDN. The bandwidth number forces this.
- Write rate is small. 350 metadata writes per second does not require sharding; metadata size over several years might.
- Reads at 70,000 per second and a 200:1 ratio justify a cache or precomputed feeds.

## Two more tools

**Concurrency (Little's law):** requests in flight = arrival rate x time in system. At 70,000 per second and 100 ms each, that is 70,000 x 0.1 = 7,000 in flight.

**Server count:** if a load test showed 1,000 requests per second per server, you need 70,000 / 1,000 = 70. Running at 60% to leave room for a zone failure gives 70 / 0.6 = 117, so say 120. The 1,000 is an assumption; per-server throughput varies enormously with the work done.

**Availability:** components that must all work multiply. Five services at 99.9% give 0.999^5 = 99.5%, or about 3.6 hours of downtime in 30 days. Two independent replicas at 99%, where either is enough, give 1 - (0.01 x 0.01) = 99.99%. Real failures are often correlated, so that is a best case.

## How to choose: what a number means

Rough thresholds that depend heavily on workload and hardware:

| Estimate | Usually points to |
|---|---|
| Under 1,000 simple queries per second | One database, one replica for failover |
| Reads 10x writes or more | Replicas or a cache |
| Tens of thousands of writes per second | Partitioning, batching or a log |
| Data beyond a few TB in one table | Plan partitioning and archiving |
| Hot data that fits in tens of GB | Keep it in memory |
| Over 1 Gbit/s of media | Object storage and CDN |

## Failure modes

- **Bits and bytes.** Links are quoted in bits, storage in bytes. Factor of 8.
- **Only averages.** Systems fail at peak. For a flash sale the multiplier can be 100, not 3, so ask.
- **Ignoring skew.** 70,000 reads per second over 100 shards is 700 each only if keys are even. One viral post breaks that.
- **Forgetting multipliers.** Replicas, indexes, logs and backups can multiply raw size several times.
- **False precision.** "23,148.1" wastes time and suggests you trust the assumptions too much.

## What a senior candidate says

> "I get 350 writes and 70,000 reads per second at peak. Writes fit on one primary, so I will not shard on day one. Reads do not, so I want a cache. If you told me 100 times more users, writes would be 35,000 per second and I would partition by user ID."

Say which assumption the answer is most sensitive to. Here it is feed views per user: doubling it doubles bandwidth and cache load but leaves storage unchanged.

## Practice prompts

1. Chat: 100M DAU, 40 messages each per day, 200 bytes per message. Find messages per second and storage per year. (Check: 46,000 per second on average; 800 GB per day; 292 TB per year before replicas.)
2. URL shortener: 100M new links per month, 100 reads per link, 500 bytes each, kept 5 years. (Check: 39 writes and 3,900 reads per second; 6B links; 3 TB.)
3. Your cache hit rate drops from 95% to 90%. What happens to database load? (Check: misses go from 5% to 10%, so it doubles.)

## Rubric

- States assumptions before calculating
- Converts daily volume to average and peak rate correctly
- Keeps bits, bytes and powers of ten straight
- Includes replication, retention and peak multipliers
- Rounds sensibly and finishes in about 4 minutes
- Draws at least one design conclusion from the numbers
- Names the assumption that matters most and mentions skew

## Sources

- [Latency numbers every programmer should know](https://gist.github.com/jboner/2841832)
- [AlgoMaster: answering framework](https://algomaster.io/learn/system-design-interviews/answering-framework)
