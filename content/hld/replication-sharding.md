# Replication and sharding: copies, partitions, rebalancing

## The problem

**Replication** keeps the same data on several machines, for availability and read capacity. **Sharding** splits different data across machines, for write capacity and size. They solve different problems, and large systems use both: many shards, each replicated.

Replicas do not add write capacity, because every replica applies every write. Say this early; many candidates mix it up.

## Options: replication

| Style | Good for | What breaks |
|---|---|---|
| Single leader | Default. One place decides write order | Failover gap; the leader limits writes |
| Multi-leader | Writes in several regions, offline clients | Two leaders accept conflicting writes |
| Leaderless (quorum) | Staying writable when nodes fail | Concurrent versions; repair work |

| Acknowledge when | Trade-off |
|---|---|
| Leader has it (asynchronous) | Fast. A crash can lose the last committed writes |
| One other replica has it too | Survives one machine loss. Adds a network round trip |
| A majority has it | Survives a minority of failures. Slowest member of the majority sets latency |

With exactly one synchronous replica, losing it can block writes. Keep a second candidate ready.

## Options: choosing a shard

| Method | Strength | Weakness |
|---|---|---|
| Range of keys | Range scans stay on one shard | Increasing keys all hit the last shard |
| Hash of key | Even spread | A range query asks every shard |
| Directory lookup | Any tenant can go anywhere | The directory must be cached and highly available |
| By region | Local latency, data residency | Uneven sizes; users who move |

```mermaid
flowchart TD
  A["App or proxy"] -->|"hash(customer_id) to slot"| MAP["Slot map"]
  MAP --> S1["Shard 1 leader"]
  MAP --> S2["Shard 2 leader"]
  S1 --> R1["Shard 1 replicas"]
  S2 --> R2["Shard 2 replicas"]
```

## Choosing the shard key

A good key has many distinct values, spreads load evenly, and appears in almost every query. For an order system `customer_id` works: a customer's orders live together, so listing them and updating them in a transaction stays on one shard.

The price is paid by the other queries. "All orders for restaurant X" now asks every shard. Either accept that for rare admin use, or keep a second copy keyed by restaurant, fed by events and slightly behind.

## Rebalancing

`hash(key) mod N` is the classic mistake. Going from 4 to 5 nodes changes the home of about 80% of keys. Two better options:

- **Fixed slots.** Hash into many more slots than nodes, and move whole slots. Redis Cluster uses 16,384 slots. Adding a fifth node moves about 20% of the data.
- **Consistent hashing.** Nodes own arcs of a ring, and a new node takes only its neighbours' arcs. Give each machine many virtual nodes, or the arcs come out uneven.

To move a slot while live: copy it, stream the changes made since, verify, switch the map, then delete the old copy. Throttle the copy so users do not feel it.

## How to choose

1. Tune queries and indexes, and buy a larger machine.
2. Add replicas if **reads** are the limit and some lag is acceptable.
3. Archive old data, or move one heavy table to its own database.
4. Shard when **writes, size or maintenance time** exceed one machine, with a forecast to prove it.

A managed distributed SQL database hides much of this. It still needs a good key, and transactions across shards still cost extra round trips.

## Numbers worth knowing

- 6 TB growing 2 TB a year, with a comfortable 1 TB per shard: 6 now, 10 in two years. Create 1,024 logical slots on 8 to 10 machines so growth means moving slots, not rehashing. (The 1 TB target is a judgement about backup and restore time, not a limit.)
- If one shard answers in under 100 ms 99% of the time, a query to 50 shards sees at least one slow answer 1 - 0.99^50 = 39% of the time, assuming independence.
- Three replicas tolerate one failure under majority acknowledgement; five tolerate two.

## Failure modes

- **Replication lag.** A user saves, then reads the old value. Send a user's reads to the leader briefly after they write, or carry the log position of the write and use a replica that has reached it.
- **Failover data loss.** With asynchronous replication, the new leader may lack the last writes. State this as a recovery point, such as "up to a few seconds of writes".
- **Split brain.** The old leader returns and still accepts writes. Elect by majority, and fence the old one so storage rejects its older term number.
- **Hot shard.** One celebrity or tenant exceeds a machine. More shards do not help, because the key still lives in one place. Give it its own shard, split the key with a suffix, or cache it.
- **Cross-shard transaction.** Two-phase commit can block if the coordinator dies. Prefer a key that keeps the work together, or a saga with compensating steps.
- **Lost uniqueness.** A unique email cannot be enforced locally when sharding by user ID. Keep a table sharded by email that reserves the name first.

Replication is not backup. A bad `DELETE` reaches every replica in moments. Keep point-in-time backups and test restoring them.

## What a senior candidate says

> "Peak is 350 writes per second and 400 GB, so I would not shard yet. One leader, one synchronous replica for failover and two asynchronous ones for reads. I will put `customer_id` on every table now, so sharding later does not need a redesign."

> "I shard by customer because it keeps checkout on one shard. I give up cheap restaurant-wide queries, and I will serve those from a separate view that may lag by a few seconds."

## Practice prompts

1. Pick a shard key for a chat app that must load a conversation and list a user's conversations. What does each choice make expensive?
2. The leader dies with 800 ms of unreplicated writes. What do users see, and what would prevent it?
3. One tenant is 30% of all traffic. Move it with no downtime.

## Rubric

- Separates replication (copies) from sharding (split) and the problem each solves
- Tries simpler steps first and names the trigger for sharding
- Picks a shard key from the queries and states which queries get worse
- Uses slots or consistent hashing rather than mod N
- Handles replica lag for read-your-own-writes
- States possible data loss at failover and prevents split brain
- Has a plan for a hot shard and for cross-shard work

## Sources

- [PostgreSQL: log-shipping standby servers](https://www.postgresql.org/docs/current/warm-standby.html)
- [Redis Cluster specification](https://redis.io/docs/latest/operate/oss_and_stack/reference/cluster-spec/)
- [Apache Cassandra: Dynamo architecture](https://cassandra.apache.org/doc/latest/cassandra/architecture/dynamo.html)
- [etcd: FAQ on cluster size and failure tolerance](https://etcd.io/docs/v3.5/faq/)
- [Martin Kleppmann: distributed locking and fencing tokens](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)
