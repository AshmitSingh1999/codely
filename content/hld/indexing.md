# Indexing: B-tree, LSM, composite and covering indexes

## The problem

Without an index, finding one row means reading the table. An index is a second, ordered copy of some columns that points back to the rows. Every index speeds up some reads and taxes every write, so the interview question is which few indexes serve the queries you listed.

## Options: storage structures

| Structure | How it works | Choose when | Cost |
|---|---|---|---|
| B-tree | Sorted pages in a shallow tree, updated in place | Default. Equality, ranges, sorting | Random writes; page splits |
| LSM tree | Writes go to memory and a log, are flushed as sorted files, and merged later | Very heavy writes, reads mostly by key | Reads may check several files; compaction uses disk and CPU |
| Hash | Key maps to a bucket | Equality only | No ranges or ordering |
| Inverted index | Word maps to a list of documents | Text search, tags | Costly updates |
| Spatial (R-tree, geohash) | Groups nearby points | "Within 2 km" | Needs a second exact distance check |

LSM engines use Bloom filters to skip files that cannot hold a key. This helps point reads, not general ranges.

```mermaid
flowchart LR
  W["Write"] --> L["Log on disk"]
  W --> M["Memtable: sorted, in memory"]
  M -->|"flush when full"| S["Sorted files, newest first"]
  S -->|"compaction"| C["Fewer, larger files"]
  R["Read"] --> M
  R -->|"Bloom filter skips files"| S
```

## Options: index shapes

| Shape | What it gives |
|---|---|
| Composite `(a, b, c)` | One index for queries that fix `a`, then `b`, then range or sort on `c` |
| Covering | Holds every column the query needs, so the table is mostly not read |
| Partial | Indexes only some rows, such as `WHERE status = 'pending'` |
| Unique | Enforces a rule as well as speeding lookups |

## Column order in a composite index

Take "latest 20 paid orders for a customer":

```sql
SELECT id, total FROM orders
WHERE customer_id = 42 AND status = 'paid'
ORDER BY created_at DESC LIMIT 20;

CREATE INDEX ON orders (customer_id, status, created_at DESC) INCLUDE (id, total);
```

A useful starting rule is **equality columns first, then the sort or range column**. All matching rows then sit together, already ordered, and the database stops after 20.

- Put `created_at` first and the scan walks through every customer's orders.
- With two range conditions, only the first in index order reliably narrows the scan. The second is a filter.
- `(customer_id, status)` also serves queries on `customer_id` alone, so a separate index on that column is usually redundant.
- Queries that skip the leading column are a poor fit. PostgreSQL can sometimes "skip scan" when that column has few distinct values. Do not design around it.
- "Most selective column first" is weak advice when all the columns are compared by equality. What other queries can share the index matters more.

## Clustered or not

In MySQL InnoDB, the table itself is stored in primary key order, and each secondary index entry carries the primary key. So a lookup by secondary index does two searches, and a long primary key makes every index larger. Random UUID keys also scatter inserts across the tree; time-ordered IDs keep them near the end.

In PostgreSQL, rows live in a separate heap and indexes point into it. An index-only scan still visits the heap for pages not marked all-visible, so its benefit drops on tables that change constantly.

## How to choose

1. Write the top five queries with their frequency.
2. Design one composite index per important query, then merge those sharing a prefix.
3. Check the plan with realistic data. On a small table a full scan is correct.
4. Remove indexes nobody uses.

Do not index a column just because it appears in `WHERE`. If a condition matches a large share of rows, a full scan is often cheaper than jumping around the table.

## Numbers worth knowing

- With roughly 300 entries per page, three levels address 300^3 = 27 million entries and four address about 8 billion. A lookup is a few page reads, and the upper levels are usually in memory (approximate).
- An index entry of 40 bytes over 500 million rows is 20 GB before overhead. Compare that with memory.
- Inserting a row into a table with six indexes means about seven structures to update, not one.

## Failure modes

- **Index not used.** A function on the column (`lower(email)`), a type mismatch, or a leading wildcard (`LIKE '%son'`) defeats a plain B-tree. Use an expression index, or a text index.
- **Stale statistics.** The planner misjudges row counts and picks a bad plan. Compare estimated and actual rows.
- **Blocking build.** A normal PostgreSQL index build blocks writes. `CREATE INDEX CONCURRENTLY` avoids that, but takes longer and can leave an invalid index to drop if it fails.
- **Write slowdown.** In PostgreSQL, changing an indexed column rules out the cheaper heap-only update (BRIN indexes excepted). Avoid indexing a counter that changes constantly.
- **Compaction falling behind.** In an LSM store, files pile up, reads slow down and disk fills. Watch pending compaction and keep spare disk.
- **Deep pagination.** `OFFSET 100000` still reads the skipped rows. Continue from the last seen `(created_at, id)` instead.

## What a senior candidate says

> "The main query is a customer's recent paid orders, so I want customer and status first, then time descending. It reads 20 entries whether the customer has 50 orders or 50,000. The cost is one more structure on every insert, which is fine at 350 writes per second."

> "For telemetry I would take an LSM store. We write constantly and read by device and time. I accept that compaction needs spare disk and I/O, and I would alert on it."

## Practice prompts

1. Queries: orders by customer by date; orders by status by date; one order by ID. What is the smallest set of indexes?
2. A query was 5 ms yesterday and is 4 s today with no deploy. List your first four checks.
3. A table takes 20,000 inserts per second and has nine indexes. How do you decide which to drop, and how do you drop them safely?

## Rubric

- Starts from queries and their frequency, not from columns
- Orders a composite index by equality, then sort or range, and explains why
- Explains covering indexes and their limits
- Compares B-tree and LSM by read and write cost
- Names the cost on writes, memory and disk
- Checks the plan rather than guessing
- Builds or removes indexes safely in production

## Sources

- [PostgreSQL: multicolumn indexes](https://www.postgresql.org/docs/current/indexes-multicolumn.html)
- [PostgreSQL: index-only scans and covering indexes](https://www.postgresql.org/docs/current/indexes-index-only-scans.html)
- [PostgreSQL: CREATE INDEX](https://www.postgresql.org/docs/current/sql-createindex.html)
- [PostgreSQL: heap-only tuples](https://www.postgresql.org/docs/current/storage-hot.html)
- [MySQL: clustered and secondary indexes](https://dev.mysql.com/doc/refman/8.0/en/innodb-index-types.html)
