# How to run a 45-minute design round

## The problem

A design round is an open question with a hard stop. Most weak answers fail on control rather than knowledge: twenty minutes on requirements, a generic diagram, and no time left for the part that was actually difficult. The framework below gives each phase a time limit and an output. Interviewers reorder or skip phases, so treat it as a default and follow their lead.

## The timeline

These times are approximate; published guides differ by a few minutes per phase.

| Minutes | Phase | Leave this phase with |
|---|---|---|
| 0-6 | Requirements | 3 features, explicit exclusions, 3 measurable quality targets |
| 6-10 | Estimates | Peak read and write rate, storage per year, one conclusion |
| 10-14 | API and entities | 3-5 calls, core entities and their keys |
| 14-24 | High-level design | A diagram that serves every feature end to end |
| 24-40 | Deep dives | 2-3 hard problems, each with options and a decision |
| 40-45 | Wrap-up | Weakest point, what you would monitor, what breaks at 10x |

```mermaid
flowchart LR
  R["Requirements"] --> E["Estimates"] --> A["API and data"] --> H["High-level design"] --> D["Deep dives"] --> W["Wrap-up"]
  D -. "new constraint" .-> H
```

If the round is 60 minutes, give the extra time to deep dives.

## Requirements that decide something

Ask questions whose answers would change the design. "How many users?" is weaker than "Is a feed that is 30 seconds stale acceptable?", because the second answer decides whether you can cache and fan out asynchronously.

Turn adjectives into targets:

| Vague | Usable |
|---|---|
| Fast | p99 read under 200 ms, measured at the server |
| Highly available | 99.95%, and reads must survive losing one zone |
| Consistent | A seat is never sold twice; the seat map may lag by 5 seconds |
| Durable | An acknowledged upload survives the loss of any one machine |

Consistency is usually a property of one operation, not of the whole system. Saying that out loud is an early senior signal.

If the interviewer replies "you decide", state an assumption, write it down and move on.

## High-level design: walk one request

Start with the smallest system that works: client, gateway, service, database. Then trace the main write and the main read through it. Add a component only when you can name the requirement it serves. "Peak is 70k reads per second and most hit recent posts, so I am adding a cache here" is a reason. "We will also use Kafka" is not.

## How to choose deep dives

Offer the choice: "I see three hard parts: fan-out for large accounts, ordering, and cache invalidation. I would start with fan-out because it drives cost. Does that suit you?"

Pick the parts where:

1. The estimate broke the simple design.
2. A wrong result is expensive, such as double payment or overselling.
3. Load is skewed, such as one celebrity or one flash sale.

Use the same five moves each time: state the problem, give two or three options, compare them against *this* system's requirements, decide, and name the cost you accept.

| Question type | Likely deep dives |
|---|---|
| Read-heavy (feed, video) | Caching, fan-out, CDN, hot keys |
| Contended writes (tickets, seats) | Locking, reservation expiry, idempotency |
| Real-time (chat, rides) | Connection routing, ordering, presence |
| Money | Idempotency, ledger, reconciliation |
| Pipelines (crawler, clicks) | Partitioning, duplicates, late data |

## Numbers worth knowing

- 45 minutes is really about 40 after introductions, so practise at 40.
- Aim for 5-8 boxes in the first diagram. More than that usually means you are adding parts without reasons.
- Have the complete simple design on the board by about minute 24, which is halfway.

These are working rules, not measured facts.

## Failure modes

- **Reciting a memorised design.** One changed requirement exposes it. Derive each component from a requirement.
- **Estimating without a conclusion.** If the number changes nothing, say so and stop calculating.
- **Naming products instead of properties.** Say "a partitioned log that retains messages for replay", then "Kafka, for example".
- **Ignoring hints.** "What if that node dies?" is an invitation to change direction. Take it.
- **Defending a flaw.** "You are right, that loses the write. I would commit first and publish from an outbox" scores better than arguing.
- **Only the happy path.** For every arrow, be ready to say what happens on a timeout.

## What a senior candidate says

> "There are two reasonable options. Writing to every follower's feed makes reads cheap but costs a million writes for one celebrity post. Building the feed at read time is the reverse. Reads are 200 times writes, so I will precompute for normal accounts and merge celebrity posts at read time. The cost is two code paths and a threshold to tune."

The structure is options, cost of each, the number that decides, the choice, and the price paid. Volunteer operations as well: how you would roll the change out, which metric would page someone, and how you would migrate old data.

A useful close: "The weakest part is the single-region write path. With more time I would design failover, and I would want to know the acceptable data-loss window first."

## Practice prompts

1. Take "Design a notification system". In 6 minutes, write three features, three exclusions and three measurable targets.
2. For "Design ticket booking", list three possible deep dives and justify which comes first.
3. Record a 40-minute answer to "Design a URL shortener". Mark when the first complete diagram appeared and how many components had a stated reason.

## Rubric

- Narrows scope and states exclusions within about 6 minutes
- Converts vague goals into measurable, per-operation targets
- Uses at least one estimate to justify a design choice
- Has a complete end-to-end design by about the halfway point
- Proposes and prioritises the deep dives rather than waiting to be asked
- Compares at least two options and names the cost of the chosen one
- Responds to hints by changing the design
- Closes with the main weakness, monitoring and next steps

## Sources

- [AlgoMaster: answering framework](https://algomaster.io/learn/system-design-interviews/answering-framework)
- [Architect handbook: a framework for system design interviews](https://herrera-ignacio.github.io/architect-handbook/legacy/system-design/interview-framework)
- [Design Gurus: system design interview framework](https://designgurus.io/system-design-interview/framework)
