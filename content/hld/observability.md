# Observability: metrics, logs, traces, SLOs

## The problem

Monitoring answers questions you prepared: "is the error rate high?" Observability lets you answer new ones: "why are only Android users in one region slow since 14:05?" In a design interview, spend two minutes here: say what you would measure, what would wake someone, and how they would find the cause.

## Options: the signals

| Signal | Answers | Strength | Weakness |
|---|---|---|---|
| Metrics | Is something wrong, and how much? | Cheap to keep, fast to alert on | No detail about one request |
| Logs | What exactly happened here? | Full detail | Costly at volume; hard to search if unstructured |
| Traces | Where did the time go? | Shows the path across services | Needs context passed everywhere; usually sampled |
| Profiles | Which code uses the CPU or memory? | Points at a function | Not tied to business meaning |

The value is in moving between them: an alert from a metric leads to an example trace, whose ID finds the logs.

```mermaid
flowchart LR
  A["SLO alert: checkout errors"] --> M["Dashboard: only region B"]
  M --> T["Trace: payment call takes 3 s"]
  T --> L["Logs for that trace ID: pool exhausted"]
  L --> F["Roll back the change"]
```

## What to measure

- **Services, the four golden signals:** latency, traffic, errors, and saturation (how full the scarcest resource is).
- **Queues:** age of the oldest message, arrival and completion rate, dead letters.
- **Caches and databases:** hit rate, replica lag, connections in use, slow queries.
- **Business:** orders per minute. This catches failures where every response is a cheerful 200.

Track latency of failures separately from successes. Fast errors can make an average look better during an outage.

**Percentiles, not averages.** If 98 requests take 50 ms and 2 take 5 s, the average is 149 ms and describes nobody. Do not average the p99 of ten servers either; the result has no meaning. Record histograms, add the buckets, then compute the percentile.

## SLOs and error budgets

| Term | Meaning | Example |
|---|---|---|
| SLI | What you measure | Share of checkout requests that succeed in under 500 ms |
| SLO | Your internal target | 99.9% over 30 days |
| SLA | A contract with penalties | 99.5%, or credits are due |
| Error budget | Failure you may spend | 0.1% of requests |

Measure close to the user, at the load balancer or client. The budget settles arguments: while it is healthy, ship; when it is spent, put reliability work first.

## Alerting

**Page on symptoms, investigate causes.** "Users cannot check out" deserves a page. "CPU at 85%" is a dashboard, unless something will certainly break soon, such as a disk filling in four hours.

**Burn rate** is how fast you use the budget. A rate of 1 spends it exactly over the period. Google's SRE workbook suggests this start for a 99.9% target:

| Burn rate | Long window | Short window | Budget used | Action |
|---|---|---|---|---|
| 14.4 | 1 hour | 5 minutes | 2% | Page |
| 6 | 6 hours | 30 minutes | 5% | Page |
| 1 | 3 days | 6 hours | 10% | Ticket |

Both windows must exceed the rate. The long one ignores blips; the short one ends the alert soon after recovery. With very little traffic one failure can trip this, so add synthetic requests or use longer windows.

## How to choose

- **Label or log field?** Metric labels need few values: region, route, status class. User ID, order ID and raw URL belong in logs and traces.
- **Head or tail sampling?** Head sampling decides at the start, is cheap, and misses rare errors. Tail sampling waits for the whole trace so it can keep slow and failed ones, but must buffer all spans of a trace together.
- **Log level?** One structured event per request with trace ID, route, status, duration and tenant is worth more than ten lines of text.
- **Retention?** Keep detail briefly and summaries for long. Audit records follow legal rules, not debugging needs.

## Numbers worth knowing

- 99.9% over 30 days leaves 43.2 minutes; 99.99% leaves 4.3. Few people can respond by hand within the second.
- A burn rate of 14.4 for one hour uses 14.4 / 720 = 2% of a 30-day budget.
- Cardinality multiplies: 50 routes x 5 status classes x 20 servers x 12 buckets = 60,000 series. Adding 10,000 user IDs makes it 600 million.
- Logs: 10,000 requests/s x 1 KB = 10 MB/s, about 864 GB a day before copies and indexing.

## Failure modes

- **Cardinality explosion.** Someone adds a user ID label and the metrics system runs out of memory. Limit labels at collection and review new ones.
- **Alert fatigue.** People ignore pages that need no action. Every page needs an owner, a runbook and a real decision; delete the rest.
- **Broken traces.** Context is lost at a queue or thread pool. Put the trace context in message headers.
- **Secrets in logs.** Tokens and personal data are copied everywhere. Allow named fields; do not rely on blocking bad ones.
- **Telemetry takes down the app.** A blocked log write stalls requests. Buffer with a limit, drop when full, and count the drops.
- **Monitoring fails with the system.** Host it separately, and alert when data stops arriving.

## What a senior candidate says

> "Our promise is that 99.9% of checkouts succeed within 500 ms, measured at the load balancer. I page on burn rate against that. CPU and pool usage are on the dashboard for whoever is investigating, not on the pager."

> "I would release to 5% first and compare its error rate and p99 with the old version. The same signals that page us also stop a bad rollout."

## Practice prompts

1. Define two SLIs and SLOs for a chat service. How do you measure "message delivered" when the phone is offline?
2. p50 is normal and p99 has tripled. What do you look at, in order?
3. The logging bill has doubled. Cut it by half without losing the ability to debug errors.

## Rubric

- Names specific signals for this system, including one business metric
- Uses percentiles, and does not average them
- Defines an SLI, SLO and error budget close to the user
- Pages on user-visible symptoms with burn rate, not on CPU
- Connects metrics, traces and logs with a shared trace ID
- Controls cardinality, sampling and retention cost
- Protects personal data and keeps telemetry from hurting the service

## Sources

- [Google SRE book: monitoring distributed systems](https://sre.google/sre-book/monitoring-distributed-systems/)
- [Google SRE workbook: alerting on SLOs](https://sre.google/workbook/alerting-on-slos/)
- [OpenTelemetry: sampling](https://opentelemetry.io/docs/concepts/sampling/)
- [Prometheus: histograms and summaries](https://prometheus.io/docs/practices/histograms/)
- [Prometheus: instrumentation and label use](https://prometheus.io/docs/practices/instrumentation/)
