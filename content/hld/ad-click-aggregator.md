# Design an ad-click aggregator

## Requirements

**Functional**

1. Record a click and send the user to the advertiser's page.
2. Show clicks per ad per minute, and sums over longer ranges.
3. Produce click counts that are safe to bill from.

**Non-functional**

| Target | Value |
|---|---|
| Redirect | p99 under 100 ms at the server; works even if analytics is down |
| Freshness | Dashboards within 1 minute |
| Query | p99 under 1 s for one ad over 30 days |
| Accuracy | Dashboards may be slightly off; billing counts each valid click once |

**Out of scope:** choosing ads, budgets and auctions, detailed fraud models, invoices.

The key point is the last row. Dashboards and billing have different accuracy needs, so they may use different paths.

## Estimates

Assumptions: 1B clicks per day, peak 5x, 500 bytes per event, 2M active ads, each with clicks in about 200 different minutes per day, 50 bytes per aggregate row.

```
clicks       = 1B / 86,400             = 11,600 per second, 58,000 at peak
raw events   = 1B x 500 B              = 500 GB per day = 183 TB per year
compressed   = 183 / 5                 = 37 TB per year (assuming 5x)
minute rows  = 2M x 200                = 400M per day x 50 B = 20 GB per day
consumers    = 58,000 / 2,000 each     = 29, so create 64 partitions
hot ad       = 10% of peak             = 5,800 clicks per second for one ad
dedupe state = 1B IDs x 64 B           = 64 GB per day, 1 GB per partition
```

**Conclusions**

- Keeping every raw event is affordable, so keep them. That makes every later number repairable.
- One hot ad exceeds one consumer's assumed 2,000 per second. Partitioning only by `ad_id` fails.
- A dashboard query over 30 days reads 43,200 minute rows, or 720 hourly ones. Add an hourly rollup.

## API

- `GET /c/{token}` returns a 302 to the advertiser. The signed token holds impression_id, ad_id, campaign_id, issue time and a reference to the destination.
- `GET /v1/ads/{ad_id}/clicks?from=...&to=...&granularity=minute|hour|day` returns points plus `complete_until`, the time up to which data is final.

Signing the token stops people inventing clicks for arbitrary ads, and prevents the redirect from being used to send users to any site. Respond with 302 and `Cache-Control: no-store`, since a cached redirect would hide later clicks.

## Data model

| Data | Key | Store and reason |
|---|---|---|
| Click stream | topic `clicks`, partitioned by `impression_id`, kept 7 days | Durable log: buffers and replays |
| Raw archive | `clicks/date=/hour=/`, columnar files | Object storage: cheap, permanent evidence |
| Live counts | `(ad_id, minute)` with clicks and version | Column-oriented store: fast range sums |
| Billing counts | `(ad_id, hour)` with run_id | Written only by the batch job |

Aggregate tables are partitioned by day and sorted by `(ad_id, minute)`, so one ad's range is a short sequential read.

## High-level design

```mermaid
flowchart LR
  U["Browser"] --> C["Click service"]
  C --> K["clicks topic"]
  K --> F["Stream job: dedupe, pre-sum, sum"]
  F --> O[("Live counts")]
  K --> R[("Raw archive")]
  R --> B["Hourly batch"]
  B --> G[("Billing counts")]
  O --> Q["Query API"]
  G --> Q
```

**Write path.** The click service checks the signature, appends the event to the topic with a 50 ms limit, and redirects. If the log is slow, it writes the event to a local disk spool and redirects anyway. A background sender drains the spool. The user never waits for analytics.

**Read path.** For hours already closed by the batch job, the API returns billing counts. For later hours it returns live counts, marked as provisional. `complete_until` marks the join.

## Deep dives

### 1. Windows and late events

Count by **event time**, when the click happened, not when the stream job saw it. Otherwise an hour of backlog appears as a false spike. Use the click service's clock, because browsers' clocks cannot be trusted.

The job keeps one-minute windows and a watermark: a claim that events up to time T have probably arrived. When should a window close?

| Option | Effect |
|---|---|
| Wait 15 minutes before publishing | Few corrections, but misses the 1-minute target |
| Publish at once and ignore late events | Fresh, but loses clicks after any delay |
| Publish early, then correct | Fresh and nearly complete; consumers must accept updates |

Pick the third. Emit partial counts every 10 s, place the watermark 10 s behind, and allow 10 more minutes of lateness. Each correction writes the window's **new total**, not a difference, so writing it twice does no harm.

Events later than that, for example from a spool on a machine that was offline for an hour, leave through a side output that we count and alert on. The raw archive still receives them, so the batch job includes them. In Flink the default allowed lateness is zero, and late events are dropped unless you configure this.

One quiet partition can hold the watermark back and freeze every window. Mark sources idle after 30 s without data.

> **What a senior candidate says:** "No waiting time is long enough for every late event. I choose 10 minutes for the live view and let the raw data settle the rest."

### 2. Hot ads

| Option | Good | Bad |
|---|---|---|
| Partition by `ad_id` | Simple, counts are local | One ad overloads one consumer |
| Add a random salt to known hot ads | Spreads load | Must detect hot ads in time and sum the parts |
| Partition by impression, pre-sum locally, then sum by ad | Any ad is spread automatically | One extra network step |

Pick the third. The first stage receives clicks by `impression_id`, which is evenly spread, and removes duplicates. Each of its 64 tasks adds up clicks per `(ad_id, minute)` in memory for 5 s, then sends only subtotals to the second stage, keyed by `ad_id`.

The hot ad's 5,800 clicks per second become at most 64 subtotals every 5 s, or 13 per second. The cost is up to 5 s of delay. Counting **unique users** needs more, because subtotals of unique counts cannot simply be added; use a mergeable sketch such as HyperLogLog for dashboards.

> **What a senior candidate says:** "I partition by the ID I deduplicate on. That solves skew before I aggregate, instead of chasing whichever ad is popular today."

### 3. Duplicates, exactness and reconciliation

Duplicates come from three places, with different answers:

- **Our retries.** A timed-out append may have succeeded.
- **Users.** A double-click on one advert. The policy here is one billable click per impression.
- **Replays.** The job restarts from an earlier position.

The first two share a key: `impression_id`. The stream job stores seen IDs in its own state. Tokens expire 24 hours after the impression, so a 25-hour TTL, which includes a margin for delayed events, covers every valid repeat without unbounded state. The alternative, a shared cache such as Redis, adds a network call per click, and the cache and the counts can disagree after a crash. Job state is saved in the same checkpoint as the log position, so both recover together.

For replays, use replaceable output: total per key, written as an upsert with an increasing version. In ClickHouse, for example, `ReplacingMergeTree` removes older versions only during background merges, so queries must use `FINAL` or choose the latest version themselves.

**Reconciliation.** Each hour, and again after 24 hours, a batch job reads the raw archive, removes duplicates exactly by `impression_id` (looking back over the previous day too, so the earliest click wins), applies fraud flags, and writes billing counts under a new `run_id`. Switching readers to that `run_id` is atomic. It then compares results with the live counts and alerts if an hour differs by more than 0.5%, a starting value to tune.

Why keep two paths? Streaming alone can be accurate, but a bug in it would affect both the count and its only check. Different code reading raw data catches that. The cost is two implementations of the rules, so share the definition of a "valid click" as one library.

The archive must itself be checked: compare events accepted by the click service with events stored, per hour.

> **What a senior candidate says:** "I bill from raw events, not from the dashboard. The stream makes numbers fast, and the batch makes them defensible."

## Failure modes

- **Stream job crashes.** It restores the last checkpoint and replays from saved positions. Totals are rewritten, not added again.
- **Log unavailable.** Clicks go to local spools. Size the disk: at peak over 50 servers, each writes 58,000 / 50 x 500 B = 580 KB/s, about 2 GB per hour.
- **Click server lost with a full spool.** Those clicks are gone. We accept that during a double failure and measure it.
- **Aggregate store down.** The stream job stops advancing, the log buffers up to 7 days, then it catches up.
- **Bad deployment miscounts.** Fix it, replay the topic or archive, and publish a new version.

## Trade-offs

- Redirecting before a confirmed log write protects users, at a small risk of lost clicks. If every click must be billed, wait for the log and accept slower redirects.
- Live numbers can change for 10 minutes, again when the batch job closes the hour, and rarely after the 24-hour rerun. The interface must show that.
- Minute rows cost more than hourly ones. Drop minute data after 90 days and keep hourly.

## Follow-ups

- **Can advertisers filter by country or device?** Add those columns to the key, and watch the row count multiply. Keep only common combinations; run rare ones on raw data.
- **Late fraud detection?** Write negative adjustments to an open billing period; issue a credit for a closed one.
- **Several regions?** Collect and archive locally, then send subtotals to one region. An impression's clicks must always be deduplicated in the same region, so include the region in the token.
- **What breaks at 10x?** Dedupe state at 640 GB per day. Add partitions, or shorten token life.

## Rubric

- Separates dashboard freshness from billing accuracy
- Keeps the redirect independent of analytics
- Uses event time and explains watermarks and late events
- Shows with numbers why partitioning by ad alone fails
- Names the dedupe key, where it is stored and why the TTL is safe
- Writes totals idempotently instead of increments
- Reconciles against raw events and handles corrections
- Has a replay plan for bugs and outages

## Sources

- [Apache Flink: windows and allowed lateness](https://nightlies.apache.org/flink/flink-docs-stable/docs/dev/datastream/operators/windows/)
- [Apache Flink: fault tolerance](https://nightlies.apache.org/flink/flink-docs-stable/docs/learn-flink/fault_tolerance/)
- [Apache Flink: aggregation tuning and data skew](https://nightlies.apache.org/flink/flink-docs-stable/docs/dev/table/tuning/)
- [ClickHouse: ReplacingMergeTree](https://clickhouse.com/docs/engines/table-engines/mergetree-family/replacingmergetree)
- [Google: Photon, joining continuous data streams](https://research.google/pubs/photon-fault-tolerant-and-scalable-joining-of-continuous-data-streams/)
