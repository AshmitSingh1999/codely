# Consistency: CAP, quorums, consensus, conflicts

## The problem

Once data has more than one copy, a read can miss a recent write. "Strong or eventual?" is too blunt a question. Ask instead: **what would a user or the business see if this read were old, and what does it cost to prevent that?**

Do not confuse the words. Consistency in ACID means your rules hold after a transaction. Consistency in CAP means every read sees the latest write, as if there were one copy.

## Options: how strong

| Level | Promise | Typical use | Cost |
|---|---|---|---|
| Linearizable | Once a write finishes, every later read sees it | Locks, unique names, stock | Coordination on each operation |
| Causal | Effects are never seen before their causes | Comments and replies | Tracking dependencies |
| Read your writes | You always see your own changes | Profile edits, settings | Route or wait on reads |
| Monotonic reads | You never go back in time | Feeds, order status | Stick to a replica or track a version |
| Eventual | Copies agree once writes stop | Likes, view counts | Cheapest; the app handles surprises |

Many products need the middle rows. "Eventual, plus read your own writes" removes most of the staleness users notice.

Serializable is a different axis: transactions behave as if run one at a time. Strict serializable means both that and linearizable.

## CAP, used properly

When the network splits, a node that cannot reach the others must either refuse (keep consistency) or answer with possibly old data (keep availability). Partitions are not optional, so "pick two of three" misleads. The choice exists only during a partition, and can differ per operation: checkout refuses while browsing continues.

PACELC adds the everyday part: **else**, when all is healthy, you still trade latency against consistency. Waiting for a replica 80 ms away costs 80 ms on every write, not only during failures.

## Quorums

With N copies, a write waits for W and a read asks R. If **W + R > N**, the two sets overlap, so a read contacts at least one copy holding the latest acknowledged write.

| N=3 | Behaviour |
|---|---|
| W=2, R=2 | The usual balance. One node can fail |
| W=3, R=1 | Fast reads. Any failure blocks writes |
| W=1, R=1 | Fast and available. May read old data |

```mermaid
sequenceDiagram
  participant C as Client
  participant A as Replica A
  participant B as Replica B
  participant D as Replica C
  C->>A: write v2
  C->>B: write v2
  A-->>C: ok
  B-->>C: ok
  Note over C: W=2 reached. Replica C still has v1
  C->>B: read
  C->>D: read
  B-->>C: v2
  D-->>C: v1
  Note over C: R=2 overlaps at B. Return v2 and repair C
```

Overlap alone is **not** linearizable. A write that reached only one node and "failed" may still appear later. Two concurrent writes need an ordering rule, and a wall clock can order them wrongly. For check-then-set, use a conditional write backed by consensus.

## Consensus

Raft and Paxos let a majority agree on one ordered log despite crashes. A leader proposes, and an entry is committed once a majority stores it. Without a majority, the group stops accepting writes instead of diverging.

Use it, through an existing system such as etcd or ZooKeeper, for small critical state: leader election, shard maps, configuration. Do not send your whole event stream through one consensus group, because every write passes through one leader. Large databases run many groups, one per shard.

A lock from such a system is a **lease**: it expires. A holder can pause, lose the lease, wake up and write. Give each grant an increasing fencing token and have the storage reject older tokens.

## Conflicts

| Strategy | Choose when | Risk |
|---|---|---|
| Avoid: one owner per key | Possible more often than people think | Owner is far away or down |
| Last write wins | Losing one update is harmless | Silent loss; clock skew |
| Version check, reject and retry | Edits, stock, balances | User or client must retry |
| Keep both and merge | Carts, notes | Needs merge rules |
| CRDT (data type that merges by design) | Counters, sets, shared editing | Extra metadata; cannot enforce "never below zero" |

## How to choose

- Start from the harm. Overselling a seat costs money; a like count behind by ten costs nothing.
- Decide **per operation**. One product usually has both.
- Keep an invariant inside one shard and one transaction if you can. That is cheaper than any distributed protocol.
- Where you allow staleness, give a bound and a way to detect it: "within 5 seconds, alert at 30."

## Numbers worth knowing

- A majority of 3 is 2 (one failure tolerated); of 5 is 3 (two). Four nodes tolerate one, the same as three.
- A round trip inside a region is about a millisecond; between continents it is often 100 ms or more (approximate).
- Synchronised clocks still differ, often by milliseconds and sometimes far more. Do not order critical writes by wall clock.

## Failure modes

- **Two regions, one majority.** With 2 + 1 copies, losing the first region stops writes. Automatic survival of any region needs three regions.
- **Stale read, then write.** The app reads from a replica, decides, and writes to the leader. Recheck in the write itself.
- **Stale cache behind a strong database.** The user's guarantee is that of the weakest hop.
- **Retry after a timeout.** The first attempt may have succeeded. Use an idempotency key.

## What a senior candidate says

> "Seat booking needs one winner, so it is a conditional update on the shard that owns the show. The seat map can be two seconds old. During a partition I would rather show 'try again' than sell the seat twice."

> "I would not claim the system is CP or AP. Payments refuse without a majority; the catalogue keeps serving old data."

## Practice prompts

1. For a wallet app, give a consistency level to: balance shown on the home screen, transfer, transaction history, monthly summary.
2. N=5. Choose W and R for a read-heavy workload that must survive one failure and read acknowledged writes. (Check: W=4, R=2 works.)
3. Two people edit the same document offline. Compare three ways to resolve it.

## Rubric

- Chooses consistency per operation, from the harm of stale data
- States CAP as a choice during a partition, and adds latency for normal times
- Uses session guarantees such as read your writes
- Explains W + R > N and why it is not enough for linearizability
- Uses consensus for small critical state, and says what happens without a majority
- Protects leases with fencing tokens
- Picks a conflict strategy and names what it loses

## Sources

- [Jepsen: consistency models](https://jepsen.io/consistency/models)
- [Brewer: CAP twelve years later](https://www.infoq.com/articles/cap-twelve-years-later-how-the-rules-have-changed)
- [Abadi: consistency trade-offs in distributed database design (PDF)](https://cs.umd.edu/~abadi/papers/abadi-pacelc.pdf)
- [Apache Cassandra: Dynamo architecture](https://cassandra.apache.org/doc/latest/cassandra/architecture/dynamo.html)
- [etcd: FAQ on quorum](https://etcd.io/docs/v3.5/faq/)
- [Martin Kleppmann: distributed locking and fencing tokens](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)
