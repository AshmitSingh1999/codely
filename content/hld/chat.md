# Design a chat system (WhatsApp)

Chat looks like a messaging queue with a user interface. The hard parts are finding the right connection among millions, agreeing on order, and never losing a message to a phone that is switched off.

## Requirements

**Functional**

1. One-to-one and group messages, with groups of up to 1,024 members.
2. Sent, delivered and read status.
3. Offline delivery on reconnect, across several devices per user.

**Non-functional**

- p99 under 500 ms from send to receipt when both sides are online.
- A message shown as "sent" survives the loss of any one machine.
- Everyone in a conversation sees the same order. There is no order across conversations.
- No visible duplicates, although the network may deliver twice.
- End-to-end encrypted: the server handles only ciphertext.

**Out of scope:** voice and video calls, the encryption protocol itself, backups, contact discovery. Media is uploaded encrypted to object storage and the message carries a link and key.

## Estimates

Assumptions: 100M daily users, 40 messages each, 300 bytes stored per message, 3 recipient devices on average, 30% connected at peak, peak 3x average.

```
messages    = 100M x 40            = 4B per day = 46,000 per second, 139,000 at peak
deliveries  = 139,000 x 3          = 417,000 per second at peak
raw volume  = 4B x 300 B           = 1.2 TB per day
connections = 100M x 0.3           = 30M
gateways    = 30M / 500,000        = 60 at full load, 60 / 0.6 = 100 with headroom
offline     = 12B deliveries x 10% = 1.2B rows waiting about a day
            = 1.2B x 300 B         = 360 GB
heartbeats  = 30M / 30 s           = 1M per second
```

The 500,000 connections per gateway is a planning figure. WhatsApp reported passing 2 million on one server in 2012, and later running nearer 1 million to keep spare capacity.

**Conclusions.** Connections, not storage, set the gateway count. Heartbeats would be the busiest traffic in the system, so they must stop at the gateway. If messages are deleted after delivery, waiting data is small.

## API

One persistent WebSocket per device carries these frames:

```
-> send    {conversation_id, client_msg_id, ciphertext}   # one per device in 1:1 chats
<- sent    {client_msg_id, seq}
<- message {conversation_id, seq, sender, ciphertext}
-> ack     {conversation_id, delivered_up_to}
-> read    {conversation_id, read_up_to}
<- receipt {conversation_id, user_id, delivered_up_to, read_up_to}
```

Creating groups and uploading media use ordinary HTTPS.

## Data model

| Data | Key | Notes |
|---|---|---|
| `messages` | partition `conversation_id, bucket`, sort `seq` | bucket = seq / 10,000, so at most 10,000 x 300 B = 3 MB; deleted once every device acks, or after 30 days |
| `send_dedupe` | partition `conversation_id`, sort `sender_device, client_msg_id` | value is `seq`; TTL 30 days |
| `inbox` | partition `device_id`, sort `conversation_id, seq` | One row per undelivered message; TTL 30 days |
| `members` | partition `conversation_id`, sort `user_id` | joined_seq, delivered_up_to, read_up_to |
| Session registry | Redis `conn:{device_id}` | gateway_id, connection epoch |
| Gateway lease | Redis `gw:{gateway_id}` | TTL 15 s, renewed every 5 s |

The access pattern is append and range scan by one key, at high write rates, so a partitioned key-value or wide-column store fits. It must support conditional writes across a few rows. Each write goes to a majority of three replicas before "sent" is returned.

Keep only undelivered data, as WhatsApp does: its policy describes deleting messages once delivered and holding undelivered ones for up to 30 days. A product such as Slack or Discord needs full server history instead. Discord partitions messages by channel and a time window.

## High-level design

```mermaid
flowchart LR
  A["Sender"] <--> G1["Gateway 1"]
  G1 --> CS["Conversation service, sharded by conversation_id"]
  CS --> MS["Message store"]
  MS -. "change stream" .-> D["Delivery workers"]
  D --> IB["Inbox store"]
  D --> R["Redis session registry"]
  D --> G2["Gateway 2"]
  G2 <--> B["Recipient"]
  D -. "no live session" .-> P["Push service"]
```

**Write path.** Gateway 1 forwards the frame to the shard owning the conversation. That shard assigns `seq`, commits the message and dedupe row together, then returns "sent". The change stream drives delivery, so a crash after commit cannot strand a message.

**Delivery path.** A worker writes an `inbox` row for each recipient device first, then looks up `conn:{device_id}` and sends to that gateway. The device stores the message locally and acks. Only the ack deletes the inbox row. With no live session, the worker requests a push notification that wakes the app.

For groups, the inbox row holds a pointer to one shared ciphertext rather than 1,023 copies. WhatsApp's published design allows this, since groups use sender keys. In one-to-one chats, the sender encrypts separately for each device, so the row holds that device's ciphertext.

## Deep dives

### 1. Finding the connection

| Option | For | Against |
|---|---|---|
| Hash the device to a gateway | No lookup | Adding a gateway moves live connections |
| Publish to every gateway | No state | 100 times the traffic |
| Registry of device to gateway | Any gateway can take any device | Entries can be stale |

**Choice: registry.** Refreshing each entry on every heartbeat would mean 1M Redis writes per second. Instead, only connect and disconnect write to it, and each gateway renews one lease. An entry counts only while its gateway's lease is alive.

Two races matter. A phone moves from Wi-Fi to mobile data and connects to gateway 2 while gateway 1 still thinks it is connected. Then gateway 1 times out and tries to delete the entry. The delete must be conditional on the connection epoch, or it removes the new session. Second, a worker may send to a gateway the device just left. That is safe, because the inbox row remains until acknowledged and the device syncs its inbox on every connect.

> Senior line: "The registry is a hint for speed. The inbox is what guarantees delivery, so a stale route costs latency and never a message."

### 2. Order and duplicates

| Order by | Problem |
|---|---|
| Client clock | Phones have wrong clocks; a reply can sort before its question |
| Server timestamp | Servers disagree by milliseconds, and ties happen |
| Sequence per conversation | Needs one writer at a time |

**Choice: a sequence per conversation.** One shard owns each conversation and hands out 1, 2, 3. If ownership moves while the old owner is still running, both may try to write 58. The insert is conditional on `(conversation, seq)` being absent, so one fails, reloads the latest number and retries.

If "sent" is lost, the client resends with the same `client_msg_id`. The dedupe row, committed in the same transaction, returns the original `seq`. On the receiving side the device ignores any `seq` it has stored. That is at-least-once delivery with idempotent handling, which users experience as exactly once.

A device holding 57 that receives 59 knows 58 is missing. It waits briefly, then syncs. It shows its own unsent messages at the bottom until they receive a number.

> Senior line: "I only promise order within a conversation. Global order would need one coordinator for 139,000 messages a second, and no user could notice it."

### 3. Receipts in groups

One message to a full group creates 1,023 delivered and 1,023 read events. Storing a row for each costs 2,046 writes for one "ok".

- **Row per message per member:** exact times, many writes.
- **Watermark per member:** "Priya has read up to 58" covers every earlier message in one update.

**Choice: watermarks.** They only move forward, so late or repeated receipts are harmless: store the maximum. Clients batch acks for up to a second, and a device acknowledges the highest number with no gaps below it. A user counts as delivered when their first device acks.

A message has two ticks when every member's `delivered_up_to` has reached it, and blue ticks when every `read_up_to` has. WhatsApp's help pages describe the same rule for groups. Only count members with `joined_seq` at or below the message. The cost is losing the exact time each person read each message; if the info screen needs it, store times for recent messages only.

Receipts may lag by seconds and are first to be shed under load.

> Senior line: "Receipts can outnumber messages, so I compress them and give them a weaker guarantee."

## Failure modes

- **Gateway dies.** About 300,000 devices reconnect. Clients wait a random time of up to 60 seconds, which spreads this to 5,000 per second. Unacknowledged messages resend from the inbox.
- **Conversation shard dies.** Another node takes over after its lease expires. Senders see "sending" for a few seconds and retry safely.
- **Registry lost.** Live routing stops. Gateways re-register the sessions they hold; meanwhile, devices poll their inbox every 30 seconds.
- **Push provider down.** Messages wait in the inbox and arrive when the app opens.
- **Device offline beyond 30 days.** Inbox rows expire. The client detects the gap in numbers and tells the user.

## Trade-offs

- One owner per conversation gives order, but a very busy group is limited to one shard.
- Deleting after delivery saves storage and protects privacy, but a new device cannot fetch history from the server.
- Writing the inbox before pushing adds a few milliseconds in return for durability.
- Watermarks lose detail in return for far fewer writes.

The weakest part is regional failover. If a region fails before replicating, "sent" messages may be delayed or lost, so I would ask what loss window is acceptable.

## Follow-ups

- **How would you support channels of 1M members?** Stop writing an inbox row per member. Store the message once, and let clients pull from their last sequence.
- **How does presence work?** Gateways publish changes only to people viewing that chat, with a delay of several seconds to hide brief drops. It is best effort.
- **Why WebSocket and not polling?** Polling 30M clients every 2 seconds is 15M requests per second, mostly empty.
- **What about messages on a second device?** Each device has its own inbox rows and acks. The sender's other devices are recipients too.
- **What do you monitor?** Send-to-ack latency, age of the oldest inbox row for connected devices, reconnect rate, and sequence conflicts.

## Rubric

- Sizes persistent connections separately from message throughput
- Commits durably before telling the sender "sent"
- Limits ordering to a conversation and explains how numbers are assigned
- Deduplicates retries with a client ID and idempotent receivers
- Routes through a registry and handles stale entries and reconnect races
- Delivers offline messages from a durable inbox, removed only on ack
- Reduces group receipts and defines what each tick means
- Plans for a reconnect storm after a gateway failure

## Sources

- [WhatsApp: 1 million is so 2011](https://blog.whatsapp.com/1-million-is-so-2011)
- [High Scalability: how WhatsApp grew to nearly 500 million users](https://highscalability.com/how-whatsapp-grew-to-nearly-500-million-users-11000-cores-an/)
- [WhatsApp privacy policy: messages deleted once delivered](https://www.whatsapp.com/legal/privacy-policy?lang=en)
- [WhatsApp privacy policy, EEA, January 2021 version](https://www.whatsapp.com/legal/privacy-policy-eea/revisions/20210104)
- [WhatsApp help: read receipts](https://faq.whatsapp.com/665923838265756/?cms_platform=android)
- [WhatsApp help: creating a group](https://faq.whatsapp.com/3242937609289432/?cms_platform=web)
- [Engineering at Meta: WhatsApp multi-device](https://engineering.fb.com/2021/07/14/security/whatsapp-multi-device/)
- [Discord: how Discord stores trillions of messages](https://discord.com/blog/how-discord-stores-trillions-of-messages)
