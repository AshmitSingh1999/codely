# Queues and streams: delivery, ordering, backpressure

## The problem

A queue between two services lets the caller finish without waiting, absorbs bursts, and keeps work safe while a consumer is down. In exchange you get delay, duplicates, reordering, and a new system whose backlog someone must watch.

Use one when the user does not need the result now. If they do, a queue only hides the wait.

## Options

| | Work queue (SQS, RabbitMQ) | Log or stream (Kafka, Kinesis) |
|---|---|---|
| Model | A message is a task; removed when done | An ordered record; kept for a set time |
| Readers | Workers compete for messages | Each group reads everything at its own position |
| Replay | Not normally | Yes, move the position back |
| Ordering | Usually weak unless grouped | Within a partition |
| Scaling | Add workers | Add consumers up to the partition count |
| Slow or bad message | Others continue | Can hold up its partition |
| Choose for | Emails, image resizing, one-off jobs | Events with several readers, change feeds, analytics |

The lines blur. Kafka also has share groups, where several consumers cooperate on a partition and acknowledge records one by one.

```mermaid
flowchart LR
  P["Order service"] --> DB[("Orders + outbox, one transaction")]
  DB --> R["Relay"]
  R --> T["orders topic, keyed by order_id"]
  T --> E["Email group"]
  T --> A["Analytics group"]
  E -->|"fails repeatedly"| D["Dead-letter queue"]
```

## Delivery guarantees

| Guarantee | How it happens | Result |
|---|---|---|
| At most once | Acknowledge, then process | A crash loses the message |
| At least once | Process, then acknowledge | A crash repeats the message |
| Exactly once *effect* | At least once, plus idempotent processing | What you usually want |

Kafka can provide exactly-once processing when input and output are both Kafka topics, using transactions and read-committed consumers. That does not cover charging a card or sending an email. For those, make the effect idempotent:

- Record the message ID in the **same transaction** as the change, with a unique constraint.
- Or write so that repeats are harmless: `SET status = 'paid'`, not `balance = balance - 10`.
- Or pass an idempotency key to the outside service.

## Publishing safely

Writing to the database and then publishing is two steps, and a crash between them loses the event. With a **transactional outbox**, you insert the event into an outbox table in the same transaction, and a relay publishes it. The relay may publish twice, so consumers still remove duplicates.

## Ordering

Global order means one partition, and one partition means one consumer's speed. Ask what truly needs order. Usually it is events for **one** order or account, so use that ID as the key.

Order can still break when a failed message is retried later, when workers process one partition in parallel, or when adding partitions changes which one a key maps to. Put a version number on each event and ignore older ones.

## Backpressure

If producers outpace consumers, the backlog grows. Choose what gives:

- **Buffer** short bursts. Know how long until retention or disk runs out.
- **Scale** consumers, up to the partition count or the database's limit.
- **Slow the producer**: limit its rate or return 429.
- **Drop or sample** low-value events such as cursor movements.

Alert on the **age of the oldest message**, not only the count. Ten thousand messages may be two seconds of work or two hours.

## How to choose

- Several independent readers, or replay needed: a log.
- Independent tasks with very different durations: a work queue.
- Low volume, and already on a relational database: a jobs table with `FOR UPDATE SKIP LOCKED` is honest and simple.
- Need the answer now: a direct call with a timeout.

## Numbers worth knowing

- Partitions: at 50,000 messages/s and 1,000/s per consumer you need 50, so create perhaps 80 to leave room to catch up. Measure the consumer rate.
- Recovery: with 3.6M messages waiting, 2,000/s arriving and 3,000/s processed, the backlog shrinks by 1,000/s and clears in an hour. Consumers sized exactly for average load never catch up.
- SQS hides a received message for 30 seconds by default, up to 12 hours. If work takes longer than the timeout, a second worker starts it.
- A common durable Kafka setup is three replicas, `min.insync.replicas=2` and `acks=all`.

## Failure modes

- **Poison message.** One bad message fails forever and blocks its partition. Retry a few times with backoff, then move it to a dead-letter queue with the error. Alert on that queue and have a tested way to replay it.
- **Slow processing causes repeats.** The broker assumes the consumer died and gives its work away. Extend the timeout, or fetch smaller batches.
- **Hot partition.** One big seller fills one partition while others idle. Use a finer key if order allows.
- **Retention loss.** A consumer is down for longer than the log is kept. Its data is gone.
- **Replay sends email again.** Side effects need duplicate protection that lasts as long as the replay window.
- **Schema change breaks readers.** Add optional fields only, and check compatibility before deploy.

## What a senior candidate says

> "Checkout writes the order and an outbox row in one transaction, then returns. Email and analytics read the topic separately, so an email outage never blocks an order. Delivery is at least once, so each consumer records event IDs."

> "I key by order ID, because only events within one order need sequence. That gives up global order, which nobody asked for."

## Practice prompts

1. A worker charges a card, then crashes before acknowledging. Walk through what happens next in your design.
2. Lag has grown for 20 minutes. What do you check, in what order?
3. Choose a queue, a log or a direct call for: password reset email, fraud check at checkout, search index updates, nightly invoices.

## Rubric

- Justifies asynchrony by what the user does not need to wait for
- Chooses queue or log from readers, replay and ordering
- Says at least once, and makes consumers idempotent
- Closes the database-and-publish gap with an outbox or change capture
- Orders by a business key instead of globally
- Handles poison messages, and has an owner for the dead-letter queue
- Estimates partitions and time to clear a backlog
- Monitors message age and plans for overload

## Sources

- [Apache Kafka: design](https://kafka.apache.org/43/design/design/)
- [Apache Kafka: topic configuration](https://kafka.apache.org/41/configuration/topic-configs/)
- [Amazon SQS: FIFO delivery logic](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/FIFO-queues-understanding-logic.html)
- [Amazon SQS: queue parameters](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-configure-queue-parameters.html)
- [Red Hat Developer: avoiding dual writes](https://developers.redhat.com/articles/2021/07/30/avoiding-dual-writes-event-driven-applications)
