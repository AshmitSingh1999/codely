# Design an LLM chat service

## Requirements

**Functional**

1. Send a message and watch the answer appear as it is generated.
2. Keep conversations: list, reopen, edit, regenerate and stop.
3. Reconnect during an answer without losing text.

**Non-functional**

| Target | Value |
|---|---|
| Time to first token (TTFT) | p95 under 1 s for normal prompts |
| Streaming speed | About 40 tokens per second per user, faster than most people read |
| Availability | 99.9% for chat; history readable even when no GPU is available |
| Durability | An accepted user message is never lost |
| Safety and privacy | Checks on input and output; no data shared between users |

**Out of scope:** training, model choice, voice and images, billing.

## Estimates

Assumptions: 10M daily users, 10 messages each, peak 3x; 2,000 input tokens per request including history; 300 output tokens; a load test showing that one 8-GPU replica sustains 10,000 output tokens per second with this traffic. That last number varies widely by model and hardware, so measure it.

```
requests       = 100M / 86,400            = 1,157 per second, 3,500 at peak
output tokens  = 3,500 x 300              = 1.05M per second
input tokens   = 3,500 x 2,000            = 7M per second before caching
replicas       = 1.05M / 10,000 = 105, at 70% load = 150 replicas = 1,200 GPUs
time per answer= 0.5 s + 300 / 40         = 8 s
open streams   = 3,500 x 8                = 28,000, about 190 per replica
new text       = 100M x 2 KB              = 200 GB per day = 73 TB per year
```

**Memory for attention.** For each token in context, the model keeps keys and values, called the KV cache. For an example model with 80 layers, 8 KV heads of size 128 and 2-byte values:

```
per token      = 2 x 80 x 8 x 128 x 2 B   = 328 KB
2,300 tokens   = 0.75 GB
32,768 tokens  = 10.7 GB
```

With about 450 GB free on a replica, that is 600 typical conversations but only 41 very long ones.

**Conclusions**

- GPUs dominate cost, so the design should keep them busy without missing the TTFT target.
- Request count is a poor measure of load. One long prompt can cost as much memory as 14 normal ones.

## API

- `POST /v1/conversations/{id}/messages {client_message_id, parent_id, text}` returns 202 with `{message_id, generation_id}`.
- `GET /v1/generations/{id}/stream` returns server-sent events (SSE): `token`, `done`, `error`, each with an increasing `id`.
- `POST /v1/generations/{id}/cancel`
- `GET /v1/conversations?cursor=...` and `GET /v1/conversations/{id}/messages?cursor=...`

`client_message_id` is unique in a conversation, so a retried POST returns the existing generation instead of paying for a second one. A 429 includes `Retry-After`.

SSE beats WebSocket here because tokens flow one way over plain HTTP, and reconnecting with a last event ID is standard.

## Data model

| Data | Key | Store and reason |
|---|---|---|
| Messages | partition `conversation_id`, sort `message_id` (time-ordered); parent_id, role, text, status, token count | Wide-column store: append and read one conversation |
| Conversation list | partition `user_id`, sort `updated_at` descending | Same store, separate table |
| Generation state | `generation_id`: owner, status, lease, fence | Same store with conditional writes |
| Live stream | `gen:{generation_id}`, TTL 10 minutes after finish | In-memory log, append and range read |
| Token quota | `quota:{user_id}:{tier}` | In-memory counter with expiry |

`parent_id` makes a conversation a tree. Editing creates a sibling message and leaves history intact.

## High-level design

```mermaid
flowchart LR
  U["Client"] --> G["API gateway"]
  G --> O["Chat orchestrator"]
  O --> M[("Conversations")]
  O --> S["Safety checks"]
  O --> R["Model router and queues"]
  R --> W["GPU replicas"]
  W -->|"tokens"| O
  O --> L[("Live stream log")]
  L -->|"SSE"| G
```

**Write path.** The gateway authenticates and reserves token quota. The orchestrator saves the user message and a `queued` generation, and returns 202. It then builds the prompt, runs input checks, and sends it to the router. As tokens arrive, it checks them and appends them to the live log. At the end it saves the full answer, then marks the generation done.

**Read path.** The gateway reads the live log and sends events. Old conversations come from the message store.

## Deep dives

### 1. Streaming and resume

| Option | Behaviour on a dropped connection |
|---|---|
| Pipe model output straight to the client | Text lost; work wasted or repeated |
| Save only the finished answer | Nothing lost at the end, but no live resume |
| Append to a short-lived log; clients read from it | Resume on any gateway |

Pick the third. The orchestrator appends a chunk every 100 ms, not every token: 28,000 streams x 10 = 280,000 appends per second at peak, spread over log shards by `generation_id`. That is a quarter of the writes that per-token appends would need.

On reconnect, the browser sends `Last-Event-ID`. Any gateway reads the log after that ID, then follows it. If the log has expired, return the saved message. Send an SSE comment about every 15 s, as the HTML standard suggests, so proxies do not close quiet connections, and disable proxy buffering.

Closing a tab does not cancel, because answers take about 8 s and users return. The **Stop** button does cancel, and must reach the GPU so its memory is freed.

If the orchestrator dies, its 15 s generation lease expires. A sweeper saves the partial text as `interrupted` and offers "Regenerate". Do not silently run it again and join the two: sampling can produce a different answer, so the halves may not match.

> **What a senior candidate says:** "I separate the generation from the connection. The connection is disposable; the generation costs money."

### 2. GPU batching, queueing and caching

A request has two phases. **Prefill** processes the whole prompt and is compute-heavy. **Decode** produces a token at a time and is mostly limited by memory speed. GPUs are efficient only when many requests share each step.

| Option | Effect |
|---|---|
| Static batches | Everyone waits for the longest answer |
| Continuous batching | Requests join and leave after any step |

Pick continuous batching, introduced in the Orca paper as iteration-level scheduling. Two risks remain:

- **A long prefill stalls everyone's stream.** Split prefills into chunks and mix them with decode steps. vLLM's documentation, for example, describes the balance: a larger token budget per step helps TTFT; a smaller one helps the gap between tokens.
- **KV memory runs out.** The server must evict a request and recompute it later. Admit by estimated tokens, not by request count.

**Prefix caching.** Every turn resends the same history. If the replica still holds its KV blocks, only the new part needs prefill. At an assumed 60% hit rate, 7M input tokens per second becomes 2.8M. This needs two things:

1. **Stable prompt order:** system text, then tools, then history, then the new message. A timestamp at the top destroys every match.
2. **Routing by conversation:** consistent hashing on `conversation_id`. If that replica's queue exceeds 500 ms, choose the least-loaded one and accept a cache miss.

Separate cached data by tenant. Otherwise response time can reveal that someone else recently sent the same text. vLLM supports this with a per-request salt.

**Queueing.** Keep short queues per priority class: paid interactive, free interactive, background. If expected wait exceeds 5 s, reject with 429 or offer a smaller model.

> **What a senior candidate says:** "I route for cache hits but limit the loyalty. A warm cache behind a long queue is slower than a cold replica."

### 3. Context, token limits, cost and safety

History eventually exceeds the context window, and long prompts cost more well before that.

| Option | Weakness |
|---|---|
| Drop the oldest messages | Forgets early facts suddenly |
| Summarise older messages | Extra call; details lost |
| Search past messages and insert relevant ones | Can miss; changes the prefix each turn |

Default to recent messages verbatim plus a summary. Example budget of 8,000 tokens: 1,000 system, 1,000 summary, 5,000 recent, 1,000 reserved for the answer. When recent history reaches 5,000, summarise the oldest part down to 2,500 remaining. Doing this in occasional large steps, not every turn, keeps the prefix stable and the cache useful. Always store the full original.

**Rate limiting.** Requests per minute would treat 50 tokens and 50,000 equally. Use a token bucket per user: on arrival, atomically reserve input tokens plus the maximum output, then refund what was not used. Weight output tokens higher, since they cost more GPU time. Reservations expire after 5 minutes, in case of a crash. Also cap concurrent generations, for example 2 per free user.

**Cost.** At an assumed $2.50 per GPU-hour, 1,200 GPUs x 24 x $2.50 = $72,000 per day, or $0.0007 per message. The main levers are cache hits, answer length and smaller models for easy requests.

**Safety.** Check input before the model runs. For output, waiting for the full answer breaks streaming, and checking after display is too late. Hold back a small window, about 30 tokens, check it, then release it. At 40 tokens per second this adds about 0.75 s before the first text, so use a smaller first window if the TTFT target is tight. Treat retrieved pages and tool results as untrusted: OWASP notes that no complete defence against prompt injection is known. Limit what tools can do, run them with the user's own permissions, and ask before risky actions.

> **What a senior candidate says:** "The model is an untrusted component. It can suggest a tool call; ordinary code decides whether it is allowed."

## Failure modes

- **GPU replica dies.** Its KV cache is lost. Requests with no output yet retry elsewhere; partial ones become `interrupted`. Expect extra prefill load while caches warm.
- **Live log shard down.** New generations use another shard. Running ones continue, and clients poll for the saved answer.
- **Quota store down.** Use a small local limit per gateway. Unlimited access could be expensive; blocking everyone is unnecessary.
- **Safety service down.** Refuse to answer rather than skip the check, and run it with spare capacity.
- **Traffic exceeds GPUs.** New machines take minutes to load a model, so shed background work first, then shorten answers, then reject free users.

## Trade-offs

- The live log adds a component and up to 100 ms, but makes gateways replaceable.
- Bigger batches lower cost per token and slow each user's stream.
- Summaries save money and lose detail.

## Follow-ups

- **How do you release a new model?** Send 1% of conversations, keep each on one version, and compare quality scores, TTFT, cost and refusals.
- **Two tabs send at once?** A conditional write allows one active generation per conversation; the second gets a 409.
- **What do you monitor?** TTFT, time between tokens, queue wait, KV memory use, cache hit rate, interrupted rate and cost per message.
- **Delete my data?** Remove messages, summaries and logs, let caches expire quickly, and state how long backups last.

## Rubric

- Estimates in tokens and streams, not only requests
- Separates TTFT from streaming speed and explains prefill and decode
- Makes a stream resumable and defines what cancel does
- Explains continuous batching and KV memory limits
- Routes for prefix-cache hits without creating hot replicas
- Manages context explicitly and stores the original history
- Limits by tokens with reserve and refund
- Handles safety while streaming and treats model output as untrusted

## Sources

- [HTML standard: server-sent events](https://html.spec.whatwg.org/multipage/server-sent-events.html)
- [Orca: distributed serving for generative models (PDF)](https://www.cs.princeton.edu/~ravian/COS597_F24/papers/orca.pdf)
- [PagedAttention and vLLM paper](https://arxiv.org/abs/2309.06180)
- [vLLM: optimisation and tuning](https://docs.vllm.ai/en/latest/configuration/optimization.html)
- [vLLM: automatic prefix caching](https://docs.vllm.ai/en/latest/design/prefix_caching.html)
- [OWASP: prompt injection](https://genai.owasp.org/llmrisk/llm01-prompt-injection/)
