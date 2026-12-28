# Design a distributed job scheduler

## Requirements

**Functional**

1. Create a job that runs once at a time, or repeatedly on a cron schedule.
2. Run it on a pool of workers, with retries, a timeout and a visible history.
3. Pause, cancel and trigger a job by hand.

**Non-functional**

| Target | Value |
|---|---|
| Punctuality | 99% of runs start within 5 s of their time; within 60 s during an on-the-hour spike |
| Reliability | An accepted run is not lost; it executes at least once |
| Availability | 99.95% for scheduling; losing one zone delays runs, never drops them |
| Fairness | One tenant cannot starve the others |

**Out of scope:** dependencies between jobs (workflow graphs), building user code, sub-second timing.

Settle one thing early: exactly-once execution of arbitrary code is not possible to promise, because a worker can finish the work and die before reporting it. The promise is one *run record* per scheduled time, at-least-once *execution*, and tools that make repeats harmless.

## Estimates

Assumptions: 20M active jobs averaging 5 runs per day; 5 s average run; 1 KB per job and per run record; the first second of an hour receives 10 times an average minute's runs.

```
runs            = 20M x 5            = 100M per day = 1,157 per second
average minute  = 100M / 1,440       = 69,400 runs
hourly spike    = 69,400 x 10        = 694,000 due at the same second
to start in 60 s= 694,000 / 60       = 11,600 per second
worker slots    = 1,157 x 5 s        = 5,800 average; 11,600 x 5 s = 58,000 in a spike
job definitions = 20M x 1 KB         = 20 GB
run history     = 100M x 1 KB        = 100 GB per day = 3 TB for 30 days
```

**Conclusions**

- The average is easy; the spike is ten times larger and sets the design.
- 11,600 starts per second, each with several writes, is too much for one primary to handle comfortably. Split over 64 shards it is about 180 per shard.
- Job definitions are small. Run history is what needs partitions and expiry.

## API

- `POST /v1/jobs {schedule: "0 9 * * *", timezone: "Asia/Kolkata", target, payload, timeout_s, max_attempts, missed_policy, overlap_policy}` with an `Idempotency-Key`.
- `PATCH /v1/jobs/{id} {paused: true}` and `DELETE /v1/jobs/{id}`
- `POST /v1/jobs/{id}/runs` starts one now.
- `GET /v1/jobs/{id}/runs?cursor=...` lists history.
- Worker calls: `claim`, `heartbeat(run_id, fence)`, `finish(run_id, fence, result)`.

## Data model

Relational shards. Creating the run and advancing the schedule must happen in one transaction, and the constraints do much of the work. Shard key: `hash(job_id) mod 64`, so a job and its runs live together.

| Table | Key and indexes |
|---|---|
| `jobs` | PK `job_id`; schedule, timezone, next_run_at, paused, version; index on `(next_run_at)` where not paused |
| `runs` | PK `(run_id, scheduled_for)`; unique `(job_id, scheduled_for)`; state, attempt, fence, lease_until |
| `outbox` | Runs waiting to be sent to the queue |

`runs` is partitioned by day of `scheduled_for`, so expiry means dropping a partition. Both unique keys contain the partition column, which PostgreSQL requires, and messages carry both values.

## High-level design

```mermaid
flowchart LR
  A["API"] --> D[("Job shards")]
  S["Schedulers, one owner per shard"] -->|"find due, create run"| D
  S --> Q["Ready queues, per tenant class"]
  Q --> W["Workers"]
  W -->|"claim, heartbeat, finish"| D
  E[("Lease store")] --- S
  R["Reaper"] -->|"expired leases"| D
```

**Schedule path.** Every second, a shard's owner selects due jobs. In one transaction it inserts the run, sets `next_run_at` to the next occurrence and adds an outbox row. A relay sends the run's key to a queue.

**Execute path.** A worker receives a `run_id`, claims it in the database, runs it, heartbeats, and records the result. The queue only signals that work exists. The database decides who owns it, so a duplicated message is harmless and a lost one is resent by the reaper.

**Read path.** History reads go to a replica of the job's shard.

## Deep dives

### 1. Finding due jobs at scale

| Option | Good | Bad |
|---|---|---|
| Scan or index one table | Very simple; fine for small systems | One primary takes every start |
| Load upcoming jobs into in-memory timers | Precise | Edits and crashes make memory wrong |
| Index on `next_run_at` per shard, polled every second | Durable, simple, scales with shards | Up to a second of delay |

Pick the sharded index:

```sql
SELECT job_id, next_run_at FROM jobs
WHERE next_run_at <= now() AND NOT paused
ORDER BY next_run_at LIMIT 500
FOR UPDATE SKIP LOCKED;
```

At 180 starts per second per shard, one batch of 500 covers over 2 s of spike work, and the loop repeats immediately while batches come back full.

Each shard has one owner, holding a 10 s lease in etcd or similar. This lease is for efficiency only. If a paused owner wakes up and competes with the new one, row locks and the unique `(job_id, scheduled_for)` constraint still allow only one run per time. Because `SKIP LOCKED` ignores rows held by others, two schedulers can even share a shard safely.

Reduce the spike too: let users write "about hourly", and spread those jobs over the hour by `hash(job_id)`. Never shift a time the user stated exactly.

> **What a senior candidate says:** "Leader election keeps schedulers from doing duplicate work. The unique constraint is what makes duplicate runs impossible. I would not rely on the first for correctness."

### 2. Leases, fencing and at-least-once execution

A worker claims a run with one conditional update:

```sql
UPDATE runs SET state = 'running', worker = :w, attempt = attempt + 1,
       fence = fence + 1, lease_until = now() + interval '60 seconds'
WHERE run_id = :id AND scheduled_for = :t
  AND (state = 'ready' OR (state = 'running' AND lease_until < now()))
RETURNING fence;
```

It heartbeats every 20 s, so it can miss two before the 60 s lease ends. In the worst spike that is 58,000 / 20 = 2,900 updates per second, about 45 per shard.

If a worker dies, the reaper sees the expired lease and queues the run again, or marks it `dead` if no attempts remain. The danger is a worker that was only *paused*: it wakes after its lease ended and continues. Three ways to handle this:

| Option | Limit |
|---|---|
| Very long leases | Real crashes take that long to notice |
| Worker checks its lease before writing | It can pause between the check and the write |
| Fencing token checked by whatever is written to | The target must cooperate |

Pick fencing. Each claim increases `fence`. Our own `finish` call updates only `WHERE fence = :mine`, so a stale worker cannot overwrite the result. Pass the token to the target as well; storage that remembers the highest token rejects older ones. For targets that cannot do that, such as an email API, pass `run_id` as an idempotency key. It stays the same across attempts, whereas the fence changes.

Retry failures with exponential backoff and jitter up to `max_attempts`, then mark the run `dead` and alert its owner. Enforce the timeout from outside the user's code by killing the container.

> **What a senior candidate says:** "The lease tells me when I may give the work to someone else. It does not prove the first worker stopped. The token handles that."

### 3. Missed runs and awkward clocks

After a 3-hour outage, a job that runs every minute has 180 missed times. What should happen depends on the job:

| Policy | Suits |
|---|---|
| Skip missed runs | Cache refresh |
| Run once for the latest missed time | Sync jobs; a sensible default |
| Run all, oldest first, up to a cap of 100 | Hourly billing, where each period matters |

Make it a job setting, and pass `scheduled_for` to the code so a late run processes the right period. Limit catch-up to perhaps 20% of capacity, so old work does not delay new work.

Kubernetes CronJob shows the same choices: a start deadline, after which an occurrence is skipped, and a documented warning that a schedule may occasionally create two Jobs or none, so Jobs should be idempotent.

**Overlap** is separate: if the 09:00 run is still going at 09:05, either allow both, skip the new one, or replace the old one. Default to skip.

**Time zones.** Store the zone name, not an offset, and compute the next time from local rules. When clocks change, 02:30 may not exist or may occur twice. Document one rule: run a skipped time at the next valid moment, and run a repeated time once.

> **What a senior candidate says:** "There is no correct default for missed runs, only a safe one. I would run the latest once and make the choice visible when a job is created."

## Failure modes

- **Scheduler dies.** Its shard leases expire in 10 s and others take over. Due rows are still in the table, only late.
- **Queue lost.** The reaper re-sends runs that stay `ready` for over 60 s.
- **Shard primary fails.** A synchronous replica takes over. That shard's jobs are late; the missed policy applies.
- **Poison job crashes workers.** Attempts are counted at claim time, not on failure, so the count rises even if the worker dies.
- **One tenant floods the system.** Per-tenant concurrency limits, with separate queues for long and short work.

## Trade-offs

- Polling costs up to a second of delay and buys crash safety.
- The database as the authority adds writes per run, but the queue can be replaced or lose messages.
- A shorter lease recovers faster but repeats more work when workers pause.

## Follow-ups

- **How would you support sub-second timing?** The owner loads the next minute into a timing wheel, with the database still deciding claims.
- **Changing a job while it is being scheduled?** Both paths lock the job row, so either the old or the new schedule applies, never a mixture.
- **What do you measure?** Delay between `scheduled_for` and actual start, ready-queue age, lease expiries and dead runs, by tenant.
- **Would you build this?** For a few thousand jobs, one database table and `SKIP LOCKED` is enough. Say so.

## Rubric

- Identifies the on-the-hour spike as the sizing case
- Finds due jobs through an index, in shards, without full scans
- Creates the run and advances the schedule in one transaction
- Prevents duplicate runs with a constraint, not only with a leader
- Explains leases, heartbeats and why fencing is still needed
- Promises at-least-once execution and provides a stable idempotency key
- Offers policies for missed and overlapping runs, and handles time zones
- Protects tenants from each other

## Sources

- [PostgreSQL: SELECT and SKIP LOCKED](https://www.postgresql.org/docs/current/sql-select.html)
- [Martin Kleppmann: distributed locking and fencing tokens](https://martin.kleppmann.com/2016/02/08/how-to-do-distributed-locking.html)
- [Kubernetes: CronJob](https://kubernetes.io/docs/concepts/workloads/controllers/cron-jobs/)
- [PostgreSQL: table partitioning](https://www.postgresql.org/docs/18/ddl-partitioning.html)
