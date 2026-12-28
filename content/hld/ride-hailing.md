# Design ride hailing (Uber)

This system has two halves with opposite needs. Location data arrives constantly and may be lost. Trip state changes rarely and must be right. Most of the design follows from keeping them apart.

## Requirements

**Functional**

1. Drivers go online and share their location.
2. A rider requests a trip; the system finds a driver, who accepts or declines.
3. Both see live location and trip status until the trip ends.

**Non-functional**

- A driver has at most one active offer or trip; a trip has at most one driver.
- Median time to match under 10 seconds where drivers are available.
- Driver position used for matching at most 10 seconds old.
- Losing one location update is fine. Losing a trip is not.
- A failure in one city should not affect others.

**Out of scope:** pricing formula, payments, maps and routing engine (treated as an ETA service), shared rides, scheduled rides.

## Estimates

Assumptions: 5M drivers online at peak, one update every 4 seconds, 200 bytes each. 30M trips per day, with peak at 3 times average.

```
location writes = 5M / 4 s                   = 1.25M per second
bandwidth in    = 1.25M x 200 B              = 250 MB/s = 2 Gbit/s
trip requests   = 30M / 86,400               = 347 per second
peak            = 347 x 3                    = 1,040 per second
live index size = 5M x 100 B                 = 500 MB
raw history     = 250 MB/s x 86,400          = 21.6 TB per day at peak rate
ETA lookups     = 1,040 x 20 candidates      = 20,800 per second
```

**Conclusion:** the live index fits in one machine's memory, but 1.25M writes per second does not fit one machine's CPU. Partition for write rate, not size. If a load test showed 100,000 updates per second per node, that is 13 nodes, or about 26 to run at half load. Trip writes are over 1,000 times rarer, so they can afford a transactional database.

## API

```
WS   /driver/stream       driver sends {lat, lng, heading, seq, ts} every 4 s
POST /trips               {pickup, dropoff, product}  Idempotency-Key -> 202 {trip_id}
POST /offers/{id}/accept  -> 200, or 409 if expired or taken
POST /offers/{id}/decline
POST /trips/{id}/events   {ARRIVED | STARTED | COMPLETED}
WS   /trips/{id}/stream   -> status and driver position for the rider
```

The driver connection is a WebSocket because the server must also push offers.

## Data model

| Data | Store | Key |
|---|---|---|
| Live position | In-memory index service | shard by coarse cell; `driver_id -> {cell, lat, lng, ts, seq}` and `cell -> set of driver_id` |
| `driver_state` | Distributed SQL | `driver_id`; `status`, `offer_id`, `offer_expires_at`, `trip_id` |
| `trip` | Distributed SQL | `trip_id`; `rider_id`, `driver_id`, `status`, `pickup_cell`, `version` |
| Location history | Log, then object storage | topic partitioned by `driver_id`; files by date and city |

Trip and driver rows usually sit on different partitions, and accepting an offer changes both. That is why a store with cross-partition transactions is worth its cost here. Uber describes moving its fulfilment platform from a design that favoured availability, and suffered split-brain inconsistencies, to one built on Google Cloud Spanner.

## High-level design

```mermaid
flowchart LR
  DA["Driver app"] <--> GW["Connection gateway"]
  RA["Rider app"] <--> GW
  GW --> LI["Location ingest"]
  LI --> IX["Live geo index in memory"]
  LI --> K["Location log"]
  K --> H["History in object storage"]
  GW --> T["Trip service"]
  T --> DB["Trip and driver state in SQL"]
  T --> M["Matcher per region"]
  M --> IX
  M --> ET["ETA service"]
  M --> T
```

**Location write path.** The gateway authenticates the socket once, then forwards updates to ingest. Ingest drops any update whose `seq` is older than the last, computes the cell, and writes to the index shard owning that cell. It also appends to the log. No database is involved.

**Trip write path.** The trip row is committed as `MATCHING`, then the matcher is notified. The matcher asks the index for nearby drivers, gets ETAs, picks one, and asks the trip service to reserve that driver. The offer goes out over the driver's socket.

**Read path.** During a trip, the driver's position is forwarded straight to the rider's gateway. If the rider disconnects, the app falls back to `GET /trips/{id}`.

## Deep dive 1: indexing moving drivers

| Option | Strength | Weakness |
|---|---|---|
| Geohash cells | Simple strings; prefix is a bigger box; built into Redis | Rectangles whose real width changes with latitude; two close points can share no prefix |
| Quadtree | Splits dense areas, so cells hold similar numbers | Tree changes as drivers move; harder to shard and update concurrently |
| H3-style hexagons | Fixed grid; all six neighbours are the same distance from the centre | Extra library; fixed size suits dense and rural areas differently |

Choose hexagons at resolution 8, averaging about 0.74 square km. A search takes the pickup cell and its first ring: 7 cells, or 5.2 square km. If there are fewer than 20 drivers, go to the second ring: 19 cells, or 14 square km. Widening the search handles rural areas without changing the grid.

A quadtree adapts better to density, but we would pay for rebalancing on 1.25M writes per second. Geohash would also work here; whichever grid you use, always search neighbouring cells, because the nearest driver is often just over an edge.

**Partitioning.** The shard key is the coarser resolution 6 parent cell (about 36 square km), mapped to nodes by a small lookup table. Plain hashing would scatter neighbouring cells; the table keeps a city's cells close and lets us move a hot airport cell to its own node. A search near an edge asks two or three shards in parallel.

**Staleness.** Every entry has a 15-second TTL. When a driver crosses into another shard, the old entry simply expires, and queries keep the newest `ts` per driver.

> **What a senior candidate says:** "The index only suggests candidates. It may be a few seconds wrong, because the reservation step checks the real driver state."

## Deep dive 2: who gets which driver

| Option | Result |
|---|---|
| Greedy: nearest free driver at once | Fast and simple, but taking the best driver for one rider can leave another waiting far longer |
| Batch: collect requests for about 2 seconds, solve together | Lower total waiting time, at the cost of a small delay and more computation |

Choose batches per region, scoring pairs by road ETA, not straight-line distance: a driver across a river is close but slow. Uber says its matching also evaluates nearby riders and drivers as a batch. In quiet areas a batch holds one request, so it behaves like greedy. If the solver exceeds its time limit, fall back to greedy.

> **What a senior candidate says:** "Two seconds of delay buys a better choice for everyone. I would test it by measuring pickup time and cancellations, not just match speed."

## Deep dive 3: never assign one driver twice

Two matchers can choose the same driver, since index data is stale and regions overlap.

- **Single owner in memory per driver:** fast, but during a network partition two nodes may both believe they own the driver.
- **Lock service with a TTL:** a paused matcher can continue after its lock has expired.
- **Conditional write on the driver row:** one more database write per offer, but the store decides.

Choose the conditional write:

```
UPDATE driver_state
SET status='OFFERED', offer_id=:o, trip_id=:t, offer_expires_at=now() + interval '15 seconds'
WHERE driver_id=:d
  AND (status='AVAILABLE' OR (status='OFFERED' AND offer_expires_at < now()));
```

No row updated means another trip won, so try the next candidate. Accepting is one transaction: the driver must still be `OFFERED` with this `offer_id`, unexpired, and the trip must still be `MATCHING`. Both rows change or neither does. A late tap on "accept" gets a 409 and the app shows "no longer available".

Offer to one driver at a time per trip. Offering to several cuts waiting time but annoys the drivers who lose the race.

> **What a senior candidate says:** "I need about 1,000 of these transactions per second at peak, not a million, so correctness is affordable here."

## Failure modes

- **Index node dies:** its replacement starts empty and refills within about 10 seconds, as every driver reports again. No replication needed; matching pauses briefly there.
- **Matcher dies:** trips stay `MATCHING` in SQL. A replacement scans for trips waiting over 10 seconds in its region. Offers it made expire in 15 seconds.
- **Gateway dies:** drivers reconnect with random delay to avoid a reconnection storm.
- **Driver loses signal on a trip:** the trip continues; the app buffers points and uploads them later for the fare.
- **ETA service is slow:** use straight-line distance divided by typical city speed, and mark the result as approximate.
- **SQL is unavailable:** no new matches. Existing trips continue on the phones, which queue their events.

## Trade-offs

- Faster updates improve positions but cost battery and ingest. Send every 4 seconds when moving and every 10 when parked, which stays inside the 15-second TTL.
- Memory-only location gives cheap writes and accepts a short gap after a crash.
- Cross-partition transactions add latency to accepting an offer, in return for simple rules.

## Follow-ups

- **How does surge fit?** A stream job counts requests and free drivers per cell each minute and publishes a multiplier. Quote it to the rider and store it on the trip.
- **What about a stadium emptying?** Requests rise in one cell. Move that parent cell to its own node, widen the search, and show honest waiting times.
- **Rider retries the request?** The idempotency key returns the existing `trip_id`; also allow one active trip per rider.
- **How is the fare distance found?** From logged points matched to roads after the trip, not from the live index.

## Rubric

- Separates lossy location data from durable trip state
- Calculates the ingest rate and partitions for writes, not size
- Compares at least two geospatial indexes and searches neighbouring cells
- Handles drivers crossing shards and stale entries
- Uses a conditional write or transaction to prevent double assignment
- Expires offers safely when the matcher or driver disappears
- Explains greedy against batched matching using ETA
- Contains failures and hot spots within a region

## Sources

- [Uber: H3, a hexagonal hierarchical spatial index](https://www.uber.com/blog/h3/)
- [H3: cell statistics by resolution](https://h3geo.org/docs/core-library/restable/)
- [Uber: how matching works](https://www.uber.com/us/en/marketplace/matching/)
- [Uber: fulfillment platform rearchitecture](https://www.uber.com/blog/fulfillment-platform-rearchitecture)
- [Uber: building the fulfillment platform on Cloud Spanner](https://www.uber.com/en-US/blog/building-ubers-fulfillment-platform/)
- [Redis: GEOADD and geohash encoding](https://redis.io/docs/latest/commands/geoadd/)
