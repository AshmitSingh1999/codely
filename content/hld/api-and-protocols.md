# API design: REST, gRPC, WebSocket, SSE

## The problem

An API is the hardest part of a system to change, because other people's code depends on it. Two separate decisions matter: which protocol carries the calls, and what the contract promises about retries, paging, errors and versions. Interviewers often care more about the second.

## Options

| Option | Good for | Costs |
|---|---|---|
| REST over HTTP with JSON | Public APIs, browsers, cacheable reads | Verbose; several calls for one screen; schema is optional |
| gRPC | Internal service calls, strict schemas, streaming | Browsers need gRPC-Web and a proxy; payloads are not human-readable |
| GraphQL | Many clients needing different shapes of the same data | Query cost control, harder HTTP caching, N+1 fetches |
| Server-sent events (SSE) | Server-to-client updates: progress, prices, token streams | One direction, text only |
| WebSocket | Frequent messages both ways: chat, games, shared editing | Stateful connections, own reconnect and resume logic |
| Long polling | Fallback when streaming is blocked | More requests and held connections |
| Webhooks | Server-to-server events for partners | Retries, signatures and duplicates |

## How to choose

```mermaid
flowchart TB
  Q1{"Must the server push?"} -->|"no"| Q2{"Who calls it?"}
  Q1 -->|"yes"| Q3{"Does the client also send often?"}
  Q2 -->|"public or browser"| REST["REST"]
  Q2 -->|"internal services"| G["gRPC"]
  Q3 -->|"no"| S["SSE"]
  Q3 -->|"yes"| W["WebSocket"]
```

Default to REST at the edge and gRPC inside, and be ready to defend plain REST everywhere for a small team. Choose SSE before WebSocket when traffic is one-way: it is ordinary HTTP and the browser reconnects by itself.

If updates every 30 seconds are acceptable, polling is a legitimate answer. It keeps servers stateless.

## The contract

**Idempotency.** HTTP defines GET, PUT and DELETE as idempotent; POST is not. A client that times out on "create payment" cannot tell whether it worked, so it must be able to retry safely:

```
POST /v1/payments
Idempotency-Key: 7f3c...
{"amount_minor": 49900, "currency": "INR", "order_id": "o_81"}
```

Store the key with a hash of the request and the response. Same key and same body returns the stored response. Same key with a different body is an error. Insert the key under a unique constraint *before* doing the work, or two simultaneous retries can both charge. Stripe's published behaviour is a good reference: it replays the first result, including failures, and may remove keys once they are at least 24 hours old.

**Pagination.** Offset paging is simple and supports page numbers, but deep pages scan and discard rows, and inserts shift items between pages. Cursor paging continues from the last sort key:

```
GET /v1/orders?limit=50&cursor=eyJ0Ijo...
{"items": [...], "next_cursor": "..."}
```

Sort on something unique, such as `(created_at, id)`. Make the cursor opaque so you can change it later, cap the page size, and add paging on day one, because adding it later silently truncates results for existing clients.

**Errors.** Return a stable machine-readable code, a human message and a request ID. Clients must know whether to retry: 400 no, 409 after resolving the conflict, 429 and 503 yes, after a delay with jitter.

**Versioning.** Adding an optional field is safe. Removing or renaming one, or tightening validation, is not. Prefer additive change. When you must break, run versions side by side and measure usage before removal.

**Long work.** Return 202 with an operation ID, then let the client poll or subscribe.

## Numbers worth knowing

- Over HTTP/1.1, browsers allow about 6 SSE connections per domain across all tabs. HTTP/2 negotiates concurrent streams, with 100 as the default MDN cites.
- gRPC-Web supports unary calls and server streaming, not client or bidirectional streaming.
- For an idle WebSocket, memory and file descriptors are the limit rather than CPU. Hosts holding tens to hundreds of thousands are plausible after tuning, but treat that as approximate and load test it.

## Failure modes

- **Retry storms.** Clients retry immediately in step and keep a struggling service down. Use capped exponential backoff with jitter and a retry budget.
- **Mass reconnect.** Restarting a WebSocket host drops all its clients at once. Drain slowly and add random reconnect delay.
- **Lost messages on reconnect.** The socket does not replay anything. Give messages sequence numbers and let the client resume from the last one. SSE has an event ID for this, but your server must keep the history.
- **Uneven gRPC load.** Many calls share one long-lived HTTP/2 connection, so a connection-level balancer sends them all to one backend. Balance per request at layer 7 or in the client.
- **Chatty APIs.** Ten sequential calls at 100 ms each cost a mobile user a second. Offer a batch or an aggregated endpoint.
- **Missing authorisation on object IDs.** Being logged in does not mean you may read order 82. Check ownership on every call.

## What a senior candidate says

> "I will expose REST publicly because partners can use it without tooling. Order status is one-way, so I will use SSE rather than WebSocket and avoid owning a stateful protocol. If we add live chat with the driver, that changes and I would introduce WebSocket for that feature only."

> "Every create call takes an idempotency key. The network guarantees neither delivery nor single delivery, so I design for the retry rather than hoping it does not happen."

## Practice prompts

1. Design the API for booking a seat, including the hold, its expiry, payment and a client that times out during confirm.
2. A dashboard shows live prices to 500,000 browsers. Choose a protocol and explain what happens when one server restarts.
3. A partner complains that your order list skips records. Diagnose it and migrate them without breaking others.

## Rubric

- Chooses a protocol from direction, client type and message rate
- Defines clear resources, methods and status codes
- Handles retries with idempotency keys and explains the concurrent-retry race
- Uses cursor pagination with a unique sort key
- Separates retryable from non-retryable errors
- Explains reconnect, resume and draining for long-lived connections
- Describes how the API evolves without breaking clients

## Sources

- [Stripe: idempotent requests](https://docs.stripe.com/api/idempotent_requests)
- [Google AIP-158: pagination](https://google.aip.dev/158)
- [MDN: using server-sent events](https://developer.mozilla.org/en-US/docs/Web/API/Server-sent_events/Using_server-sent_events)
- [gRPC-Web repository](https://github.com/grpc/grpc-web)
- [gRPC: load balancing](https://grpc.io/blog/grpc-load-balancing/)
- [RFC 9110: HTTP semantics, idempotent methods](https://www.rfc-editor.org/rfc/rfc9110.html#section-9.2.2)
