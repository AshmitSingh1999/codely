# Resilience: timeouts, retries, breakers, bulkheads, shedding

## The problem

In a distributed system something is always slow or broken. The aim is to stop one failure from becoming everyone's failure. **Slow is often worse than down**: a dead dependency fails fast, while a slow one holds your threads and connections until you are down too.

## Options

| Tool | Protects against | Cost if misused |
|---|---|---|
| Timeout | Waiting forever | Too short: healthy work is cancelled |
| Retry with backoff and jitter | Brief, random faults | Multiplies load during an outage |
| Circuit breaker | Calling something that is clearly failing | Opens on partial failure and blocks good calls |
| Bulkhead | One dependency using every thread | Some capacity sits idle |
| Load shedding | More work than you can finish | Some users get errors, on purpose |
| Fallback | Losing a whole page for one part | Rarely tested code that runs on the worst day |
| Hedged request | Rare slow replies | Extra load; only for safe reads |

They work together. A usual order for one outgoing call:

```mermaid
flowchart LR
  A["Request with a deadline"] --> B["Bulkhead: max 20 in flight"]
  B --> C{"Breaker open?"}
  C -->|"yes"| F["Fallback or fast error"]
  C -->|"no"| D["Call with timeout"]
  D -->|"transient error, budget and time left"| R["Wait with jitter"]
  R --> C
  D -->|"success"| G["Reply"]
  D -->|"give up"| F
```

## Timeouts and deadlines

Every network call needs one, including connecting and waiting for a pooled connection. Start from the dependency's measured latency: a timeout at its p99.9 cancels about 0.1% of healthy calls. Then check it fits the user's budget.

Pass the remaining time downstream. If the user's limit is 1 s and 400 ms is spent, the next service gets under 600 ms. Without this, servers keep working on answers nobody will read.

## Retries

Retry only if all of these hold:

1. The error looks temporary: a timeout, 503, connection reset. Not a 400.
2. Repeating is safe: a read, or a write with an idempotency key.
3. There is time left and the retry budget allows it.

Use capped exponential backoff with random jitter. Without jitter, clients that failed together return together.

**Retry at one layer.** With 3 retries at each of three layers, one click can become 4 x 4 x 4 = 64 database calls. A **retry budget** caps the total, for example retries at no more than 10% of requests, so a full outage adds 10% load instead of 300%.

## Circuit breaker

- **Closed:** calls pass and failures are counted.
- **Open:** calls fail immediately for a while, giving the dependency room.
- **Half-open:** a few trial calls decide whether to close or open again.

Trip on a failure *rate* over a minimum number of calls, not on one error. Count slow calls as failures. Keep one breaker per dependency, or per shard, so one bad shard does not cut off the others.

## Bulkheads and load shedding

A bulkhead gives each dependency its own limit. If recommendations may use at most 20 of 200 threads, their outage cannot stop checkout. At a larger scale, split customers into independent cells so a bad deploy or a harmful tenant affects one cell.

Shedding rejects early, before expensive work. Drop the least important traffic first: prefetches, then browsing, never payment confirmation. Return 429 when this client exceeded its limit and 503 when the service is overloaded, with `Retry-After`.

Keep queues short. If 100 threads each take 100 ms and 1,000 requests are waiting, a new arrival waits about 1 second before starting, perhaps past its deadline.

## How to choose

| Dependency | Suggested handling |
|---|---|
| Optional (recommendations, avatars) | Short timeout, small bulkhead, breaker, leave the section out |
| Required read (price) | Timeout, one retry, slightly old cached value if the business agrees |
| Required write (payment) | Idempotency key, careful retry, a "pending" state, later reconciliation |
| Can finish later (email) | Put it on a queue |

## Numbers worth knowing

- Five required services at 99.9% each give at best 0.999^5 = 99.5%, assuming independent failures. That is about 3.6 hours a month down instead of 43 minutes.
- Threads busy = arrival rate x latency. At 200 requests/s, going from 50 ms to 2 s raises busy threads from 10 to 400.
- A 99.9% target over 30 days allows 43.2 minutes of downtime.

## Failure modes

- **Retry storm.** The dependency recovers, meets the retry wave and falls over again. Budgets, jitter and shedding stop the loop. You may need to cut traffic hard and restore it slowly.
- **Timeout on a write.** You do not know whether it happened. Look it up or retry with the same key; never assume failure.
- **Health check kills everything.** If readiness checks a shared database, one slow query removes every server at once. Check only what restarting or removing *this* server would fix.
- **Fallback overload.** Every cache miss falls back to a database not sized for it. Limit the fallback as well.
- **Untested protection.** Inject latency and errors regularly. A breaker nobody has seen open is a guess.

## What a senior candidate says

> "Recommendations are optional, so 150 ms, 20 concurrent calls, a breaker, and we hide the section on failure. Payment is different: a timeout means *unknown*, so I retry with the same idempotency key and show 'processing' until reconciliation settles it."

> "During overload I would rather serve 80% of users well than 100% badly, so I shed prefetch and browsing traffic at the edge first."

## Practice prompts

1. A dependency goes from 50 ms to 5 s but returns no errors. Trace what happens to your service, then fix it with three changes.
2. Set the timeout and retry policy for a page with a 1-second budget and three calls in sequence.
3. After a 10-minute outage, traffic returns at four times normal. How do you recover?

## Rubric

- Puts a timeout on every remote call and passes the deadline on
- Retries only temporary errors on safe operations, with backoff and jitter
- Prevents retry multiplication with one retry layer or a budget
- Explains breaker states and what trips them
- Isolates dependencies so an optional one cannot take down checkout
- Sheds load early and by priority
- Treats a timed-out write as unknown
- Tests failures deliberately

## Sources

- [AWS Builders' Library: timeouts, retries and backoff with jitter](https://aws.amazon.com/builders-library/timeouts-retries-and-backoff-with-jitter)
- [Google SRE book: addressing cascading failures](https://sre.google/sre-book/addressing-cascading-failures/)
- [Martin Fowler: Circuit Breaker](https://martinfowler.com/bliki/CircuitBreaker.html)
- [Azure Architecture Center: circuit breaker pattern](https://learn.microsoft.com/en-us/azure/architecture/patterns/circuit-breaker)
- [Azure Architecture Center: bulkhead pattern](https://learn.microsoft.com/en-us/azure/architecture/patterns/bulkhead)
