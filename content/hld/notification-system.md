# Design a notification system

Most of the work is done by providers you do not control. The design problem is what you send, in what order, how many times, and what you do when a provider is slow or silent.

## Requirements

**Functional**

1. Internal services request a notification by push, email or SMS using a template.
2. Users choose channels per category and set quiet hours.
3. Marketing can schedule a campaign to millions of users.
4. Track each notification: accepted, sent, delivered, failed or suppressed.

**Non-functional**

- Critical messages, such as login codes, reach the provider within 2 seconds at p99, even during a campaign.
- An accepted request is not lost.
- Duplicates are rare. No system can rule them out when a provider call times out.
- An opt-out takes effect within a minute, including for messages already queued.

**Out of scope:** the in-app notification centre, template editor, audience selection, and delivery beyond the provider.

## Estimates

Assumptions: 100M users, 5 notifications each a day, split 80% push, 15% email and 5% SMS, 1.5 devices per user, 500 bytes per log record kept 90 days, one campaign of 50M pushes in 10 minutes.

```
total     = 100M x 5            = 500M per day = 5,800 per second
push      = 400M x 1.5 devices  = 600M per day = 6,900 per second
email     = 500M x 0.15         = 75M per day  = 870 per second
SMS       = 500M x 0.05         = 25M per day  = 290 per second
campaign  = 50M / 600 s         = 83,000 per second
          = 83,000 x 1.5        = 125,000 push calls per second
log       = 500M x 500 B        = 250 GB per day, x 90 = 22.5 TB
```

**Conclusions.** The campaign is about 14 times the average rate. On a shared queue, one campaign would delay every login code behind it, so isolation is the main requirement. The log needs partitioning and expiry.

## API

```
POST /v1/notifications
  {event_key, user_id, category, template_id, params, priority, expires_at}
  -> 202 {notification_id}
GET  /v1/notifications/{id}              status per channel
PUT  /v1/users/{id}/preferences          {category, channel, enabled}
POST /v1/campaigns                       {audience_id, template_id, send_at, rate_limit}
POST /v1/callbacks/{provider}            delivery events, signature checked
```

`event_key` names the business event, for example `order-981:shipped`. It comes from the caller, because only the caller knows whether two requests mean the same thing. 202 means stored, not sent.

## Data model

| Data | Key | Notes |
|---|---|---|
| `notifications` | partition `user_id`, sort `created_at, notification_id` | Payload, category, expires_at; TTL 90 days |
| `dedupe` | `source, event_key, user_id` | notification_id; TTL 7 days, longer than any retry |
| `sends` | partition `notification_id`, sort `channel, target_id` | state, attempts, provider_message_id, lease_until |
| `preferences` | partition `user_id`, sort `category, channel` | Cached with a 60 s TTL |
| `devices` | partition `user_id`, sort `token_hash` | platform, last_seen |
| `suppressions` | hash of address or number | Hard bounce, complaint, opt-out |
| `scheduled` | partition `minute, shard` (0-63), sort `notification_id` | Delayed work |

Access is always by a known key and records expire, so a partitioned key-value store suits these. Preferences and campaigns are small and would also be fine in a relational database. An index on `provider_message_id` lets callbacks find their send.

## High-level design

```mermaid
flowchart LR
  S["Internal services"] --> API["Notification API"]
  API --> DB["Store: notification + dedupe"]
  DB -. "change stream" .-> RT["Router: preferences, quiet hours, template"]
  RT --> QC["Critical queues per channel"]
  RT --> QN["Normal queues per channel"]
  CP["Campaign planner"] --> QB["Bulk queues per channel"]
  QC --> W["Channel workers"]
  QN --> W
  QB --> W
  W --> PR["APNs, FCM, email, SMS providers"]
  PR -. "callbacks" .-> CB["Callback handler"]
  CB --> DB
```

**Write path.** The API writes the notification and the dedupe row in one conditional transaction, then returns 202. If the row exists, it returns the original ID. The change stream feeds the router, so there is no gap between saving and queuing.

**Send path.** The router loads preferences, chooses channels, and creates one `sends` row and one queue message per target. Rows have fixed keys, so a repeated event creates nothing new. A worker claims the row, checks expiry and opt-out again, calls the provider and saves the result. The second check matters because a message may have waited for hours.

**Status path.** Callbacks may arrive out of order, as Twilio's documentation warns, and sometimes never. States have ranks, so a late "sent" cannot overwrite "delivered".

## Deep dives

### 1. Protecting critical messages

| Option | For | Against |
|---|---|---|
| One queue with a priority field | Simple | Busy workers and shared provider quota still block urgent work |
| Separate queues, shared workers | Critical is picked first | Slow bulk calls can hold every worker |
| Separate queues, workers and quota | Real isolation | Some capacity sits idle |

**Choice: separate queues and workers per channel and priority.** With 3 channels and 3 priorities that is 9 queues. Provider quota must be divided too: if an account allows 1,000 SMS per second, reserve 200 for critical and let bulk use only what remains.

Campaigns are throttled at the planner, which reads the audience in pages of 1,000 users and saves its position, so it can pause or resume after a crash. FCM's guidance is to ramp up over at least 60 seconds and avoid the busy minutes around :00, :15, :30 and :45. Put `expires_at` on everything: a login code that expires in 5 minutes should be dropped, not sent late.

> Senior line: "Priority is about isolation, not sorting. If a campaign and a login code share a worker pool or a quota, they share a failure."

### 2. Retries without repeats

Queues deliver at least once, and any crash can repeat work. The worst case is ambiguous: the provider call times out, so the message may or may not have gone.

First, claim the row: set `state = sending` and `lease_until = now + 60 s`, only if the state is `pending` or the lease has expired. That stops two workers from sending together. It does not solve the crash between the provider accepting and the worker saving.

- **At most once:** never retry an unclear result. No duplicates, some losses.
- **At least once:** retry it. Few losses, some duplicates.

**Choice: by category.** Retry login codes and security alerts, because a second identical code does no harm. For marketing, treat an unclear result as sent. For payment alerts, retry and include the event reference so that a repeat is recognisable. Use the provider's idempotency key if it offers one. APNs can also merge repeats on the screen through `apns-collapse-id`.

| Channel | Retry | Do not retry |
|---|---|---|
| Push, FCM | 429: obey `retry-after`, otherwise wait 60 s; 500: back off from 10 s | 404 unregistered: delete the token |
| Push, APNs | 5xx: after 15 minutes | 410: token inactive, delete it |
| Email | Temporary bounce: back off over hours | Hard bounce or complaint: suppress the address |
| SMS | Throttled or 5xx: back off, within expiry | Invalid number or opt-out: suppress |

Delete a token only if the device has not registered again since the error. Add jitter to all delays, stop at `expires_at`, then move the message to a dead-letter queue with its reason. Keep waiting messages in a delay queue so they do not occupy workers.

> Senior line: "I can prevent duplicates inside my system. Across a provider timeout I must choose between a possible repeat and a possible loss, and the category decides."

### 3. Preferences, quiet hours and fallback

Preferences could be checked by each calling service or in one place. **Choose one place, the router,** because one forgotten check in one team breaks a promise to the user, and possibly the law. The order is: suppression list, category preference, frequency cap, quiet hours.

Categories have a policy that callers cannot override. Security codes ignore quiet hours and marketing switches; marketing never does.

For quiet hours, calculate the next allowed time in the user's time zone and write to `scheduled`. A scanner reads the current minute's 64 shards and moves due rows to the queues, re-reading the last few minutes to recover from a crash. Store the zone name, not an offset, because clocks change for daylight saving.

The frequency cap is an atomic increment on `cap:{user_id}:{date}` with a 48-hour TTL. Combine low-value events: "5 people liked your post" replaces 5 messages.

Fallback depends on evidence. A provider accepting a push does not show that the phone received it. For a login code, start with SMS, and offer another channel after 30 seconds. For other important alerts, fall back from push to SMS if the app has not confirmed receipt in time.

> Senior line: "Accepted by the provider, delivered to the device and seen by the person are three different facts, and I only alert on the ones I can measure."

## Failure modes

- **Provider down.** A circuit breaker opens for that provider and channel. Critical SMS moves to a second provider; bulk waits. After recovery, restore traffic gradually.
- **Provider slow.** Workers fill with waiting calls. By Little's law, 290 calls per second at 5 seconds each is 1,450 in flight, against 58 at 200 ms. Set timeouts, and give each provider its own pool.
- **Preference store down.** Hold marketing, since a wrong send breaks trust. Send critical categories, which do not depend on it.
- **Buggy caller.** A loop sends a million alerts. Limit each source, cap each user, and keep a kill switch per template.
- **Worker crash.** The lease expires after 60 seconds and the policy above decides whether to retry.

## Trade-offs

- Nine queues cost operational effort in return for isolation.
- Retrying unclear results costs occasional duplicates in return for reliability.
- A central router is a shared dependency, but it enforces policy once.

The weakest part is knowing what was really delivered, because that data belongs to the providers. I would compare rates by provider and country to find silent failures.

## Follow-ups

- **Do you guarantee order?** No. APNs itself may reorder. Put state and time in the text, or collapse older updates into the newest.
- **How do you handle a user with several devices?** One `sends` row per token, so each retries alone. The app clears the others once one is read.
- **How do you protect personal data?** Keep codes out of logs, encrypt addresses, hash suppression keys, and expire records after 90 days.
- **What do you alert on?** Age of the oldest critical message, error rate per provider, delivery-rate drops by country, and dead-letter growth.
- **What if volume grows 10 times?** Add partitions and workers. Provider quotas and SMS cost become the limit before the database does.

## Rubric

- Separates accepted, sent, delivered and seen
- Isolates critical traffic in queues, workers and provider quota
- Uses a caller-supplied event key and explains where duplicates remain
- Gives different retry rules by channel and error type
- Removes dead tokens and suppresses bounced addresses
- Checks preferences centrally and again just before sending
- Handles quiet hours, time zones, expiry and frequency caps
- Plans for a provider outage and a misbehaving caller

## Sources

- [Firebase: best practices when sending FCM messages at scale](https://firebase.google.com/docs/cloud-messaging/scale-fcm)
- [Firebase: managing registration tokens](https://firebase.google.com/docs/cloud-messaging/manage-tokens)
- [Apple: sending notification requests to APNs](https://developer.apple.com/documentation/usernotifications/sending-notification-requests-to-apns)
- [Apple: handling notification responses from APNs](https://developer.apple.com/documentation/usernotifications/handling-notification-responses-from-apns)
- [Twilio: outbound message status in status callbacks](https://www.twilio.com/docs/messaging/guides/outbound-message-status-in-status-callbacks)
