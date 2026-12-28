# Choosing storage: SQL, key-value, document, wide-column

## The problem

Storage is chosen by access pattern: what you look up, by which key, how much must change together, and how it grows. "NoSQL because it scales" is a weak answer. A strong one names the queries first and then the store that makes them cheap.

## Options

| Type | Examples | Strong at | Weak at |
|---|---|---|---|
| Relational | PostgreSQL, MySQL | Transactions, joins, constraints, new queries | Scaling writes past one primary takes sharding |
| Key-value | DynamoDB, Redis | Predictable lookups by key at large scale | Queries you did not plan for |
| Document | MongoDB | Objects read and written whole; varying fields | Data shared by many documents |
| Wide-column | Cassandra | Very high write rates, time-ordered rows per key | No joins; one table per query |
| Distributed SQL | Spanner, CockroachDB | SQL and transactions across machines | Coordination latency, cost |
| Search index | Elasticsearch | Text search, facets, ranking | Should not be the source of truth |
| Column store | ClickHouse, BigQuery | Aggregates over billions of rows | Single-row updates |
| Object storage | S3 | Large files, cheap | Not a query engine |

Categories overlap. PostgreSQL stores JSON, and MongoDB and DynamoDB support multi-item transactions. The question is what each does *well by default*.

## How to choose

```mermaid
flowchart TB
  A{"Must several records change together?"} -->|"yes"| B{"Do writes fit one primary?"}
  B -->|"yes"| SQL["Relational"]
  B -->|"no"| DS["Sharded or distributed SQL"]
  A -->|"no"| C{"Always looked up by a known key?"}
  C -->|"no"| SQL
  C -->|"yes"| D{"Many time-ordered rows per key?"}
  D -->|"yes"| W["Wide-column"]
  D -->|"no"| K["Key-value or document"]
```

Start relational unless a number or an access pattern rules it out. Then ask:

1. **What are the top five queries?** Write them down with their keys.
2. **What must never be wrong?** Those records belong together in one transactional store.
3. **What is the write rate and yearly growth?** Use the estimate.
4. **Is load even across keys?** Skew ruins partitioned stores.
5. **Can the team operate it?** A second database is a permanent cost.

## Modelling differs

**Relational:** store each fact once and join. Add indexes for your queries, remembering that each index slows writes.

**Wide-column and key-value:** start from the query. For "latest 50 messages in a conversation":

```
partition key  = conversation_id
clustering key = message_id, descending and time-ordered
```

One read touches one partition, already sorted. The cost is duplication: "messages by sender" needs a second table that you keep in step.

Unbounded partitions are a trap. A busy conversation grows for years, so add a time bucket: `(conversation_id, month)`.

**Document:** embed what is read together and stays small, such as an order's line items. Reference what grows without limit or is shared. MongoDB caps a document at 16 MiB, but long arrays hurt well before that.

## Transactions and isolation

"It is ACID" is not enough. PostgreSQL defaults to Read Committed, where two requests can both read "1 seat left" and both sell it. Ways to fix this:

| Method | Use when |
|---|---|
| Atomic update: `UPDATE ... SET left = left - 1 WHERE id = 7 AND left > 0`, then check the row count | The rule fits in one statement |
| Unique constraint on `(show_id, seat_id)` | The rule is "at most one" |
| `SELECT ... FOR UPDATE` | You must read, decide, then write, and conflicts are common |
| Version column, retry on mismatch | Conflicts are rare |
| Serializable isolation | The rule spans several rows; be ready to retry the whole transaction |

In PostgreSQL, Repeatable Read still permits serialization anomalies such as two transactions that each read what the other changes. Only Serializable rules them out.

## Numbers worth knowing

- DynamoDB partitions are designed for up to 3,000 read units and 1,000 write units per second. A read unit is one strongly consistent read of up to 4 KB; a write unit is one write of up to 1 KB. So one hot key has a hard ceiling however large the table is.
- 20 KB items use 5 read units each, so 3,000 / 5 = 600 strongly consistent reads per second on one partition.
- A single well-run relational primary often handles thousands of simple writes per second, sometimes far more. This is approximate and depends on hardware, row size and indexes, so measure.

## Failure modes

- **Bad partition key.** Partitioning events by date sends all of today's writes to one partition. Use a high-cardinality key, or add a suffix and merge on read.
- **Dual writes.** Writing to the database and then to the search index leaves them different after a crash. Write once, then feed the others from an outbox or change log.
- **Replica lag.** A user saves and then reads an old value from a replica. Read their own recent data from the primary.
- **Connection exhaustion.** 200 app servers with 20 connections each is 4,000. Use a pooler.
- **Risky migrations.** Add the new column, write both, backfill in batches, compare, switch reads, then remove the old one.
- **Using a cache or search index as the record.** Be able to rebuild it from the source.

## What a senior candidate says

> "Orders and payments go in PostgreSQL because they must change together and support will ask questions we have not predicted. Peak is 350 writes per second, so one primary is comfortable. Chat history is append-only, read by conversation and much larger, so I would put that in a wide-column store and accept planning each query in advance."

> "What would change my mind is sustained write volume beyond one primary. I would then shard by customer, since almost every query already includes the customer ID."

## Practice prompts

1. Choose storage for a food delivery app: menus, orders, driver locations, order search. Justify each, then try to remove one database.
2. Model "show my last 20 orders" and "show all orders for restaurant X today" in both a relational and a wide-column store.
3. Two users book the last room at the same moment. Show three correct solutions and say when each is best.

## Rubric

- Lists the main queries and keys before naming a product
- Justifies the store with transactions, volume or access pattern
- Defaults to something simple and says what would change the decision
- Designs keys that avoid hot or unbounded partitions
- Prevents a concurrent-update bug with a specific mechanism
- Keeps one source of truth and derives other copies safely
- Mentions operating cost, replica lag and migrations

## Sources

- [PostgreSQL: transaction isolation](https://www.postgresql.org/docs/current/transaction-iso.html)
- [DynamoDB: partition key best practices](https://docs.aws.amazon.com/amazondynamodb/latest/developerguide/bp-partition-key-design.html)
- [Apache Cassandra: data modelling introduction](https://cassandra.apache.org/doc/latest/cassandra/developing/data-modeling/intro.html)
- [MongoDB: data model design](https://www.mongodb.com/docs/manual/core/data-model-design/)
- [MongoDB: limits](https://www.mongodb.com/docs/manual/reference/limits/)
- [Google Cloud: Spanner overview](https://cloud.google.com/spanner/docs/overview)
