# Load balancing and stateless scaling

## The problem

One server has a capacity limit and will eventually fail. Running many solves both, but only if any server can handle any request, traffic is spread by real load, and broken servers stop receiving work quickly. The balancer is the easy part. Making servers interchangeable is the real work.

```mermaid
flowchart LR
  C["Clients"] --> D["DNS or anycast"]
  D --> L1["Load balancer A"]
  D --> L2["Load balancer B"]
  L1 --> S1["App 1"]
  L1 --> S2["App 2"]
  L2 --> S2
  L2 --> S3["App 3"]
  S1 --> R[("Shared session store")]
  S2 --> R
  S3 --> R
```

## Options: where to balance

| Layer | Sees | Choose when | Cost |
|---|---|---|---|
| DNS | Hostname only | Steering between regions | Clients cache answers, so failover is slow |
| Layer 4 (TCP/UDP) | Addresses and ports | High throughput, non-HTTP protocols | Balances connections, not requests |
| Layer 7 (HTTP) | Path, headers, cookies | Routing by path, retries, TLS termination, HTTP/2 and gRPC | More CPU and latency per request |
| Client-side | Service registry | Internal calls that want no extra hop | Logic in every client |

A common stack is DNS or anycast to a region, layer 4 in front, layer 7 behind it, and a mesh or client-side balancing between services. Do not draw all of that for a small system.

## Options: how to pick a server

| Algorithm | Works when | Breaks when |
|---|---|---|
| Round robin | Requests cost about the same | Some queries cost 1,000 times more |
| Weighted round robin | Servers differ in size | Fixed weights go out of date |
| Least connections | Request length varies | A server failing fast looks idle and attracts traffic |
| Two random choices | Several balancers with slightly old load data | Very stale data makes it no better than random |
| Consistent hashing | The same key should reach the same server | One hot key overloads one server |

Google's SRE book reports that simple round robin left up to a 2x CPU gap between the least and most loaded tasks, and that least-loaded was about as bad in practice. What worked was weighting by utilisation and errors reported by the backends.

Two random choices means: pick two servers at random and send to the less busy one. Picking the global minimum from stale data makes every balancer rush to the same server; sampling two avoids most of that.

## How to choose

- Short, similar HTTP requests: round robin at layer 7.
- Mixed or slow requests: least outstanding requests, or two choices.
- gRPC: layer 7 or client-side, because one connection carries many calls.
- Per-key local cache or per-room state: consistent hashing, plus a plan for hot keys.
- WebSocket: least connections. New servers stay empty until clients reconnect, so scale out early.

## Making servers stateless

Move anything a second request needs out of process memory:

| State | Where it goes |
|---|---|
| Session | Shared store, or a short-lived signed token |
| Uploaded file | Object storage |
| Scheduled job | Queue or a scheduler with a lease |
| Local cache | May stay, if losing it only costs time |

Sticky sessions are a stopgap. They create uneven load, and losing a server logs its users out. Signed tokens avoid a lookup but are hard to revoke before they expire, so keep them short and pair them with a revocable refresh token.

## Numbers worth knowing

- With 4 servers in 2 zones at 60% each, losing a zone needs 120% from the survivors. To survive losing one of *n* zones, stay below (n - 1) / n: 50% for two zones, about 66% for three.
- Checks every 5 seconds with 3 failures needed means about 15 seconds of errors before removal. Detecting failures on live traffic shortens this.
- The SRE book suggests 10 to 150 seconds for a server to drain before it exits.

## Failure modes

- **The balancer itself.** Run at least two, with a floating address, anycast or DNS across them.
- **Checks that are too deep.** If the health check queries the database, one slow database marks every server unhealthy and turns a slowdown into an outage. Keep liveness shallow. Many balancers can keep sending to all backends when most look unhealthy; decide whether you want that.
- **Black-hole servers.** A broken instance returns errors in 1 ms and wins every least-loaded comparison. Count recent errors as load, and eject outliers.
- **Cascading overload.** One server dies, the rest take its traffic and die in turn. Keep headroom, shed excess requests early and cap retries.
- **Cold starts.** A new server with empty caches gets a full share immediately. Ramp its weight up.
- **Deploys that drop requests.** Fail readiness, wait for the balancer to notice, finish in-flight work, then exit.
- **Autoscaling the wrong thing.** Scaling on CPU does nothing if threads are waiting on the database, and more app servers can exhaust its connections. Scale on concurrency or queue depth, and cap the pool.

## What a senior candidate says

> "The app tier is stateless, so adding servers is easy. That moves the bottleneck to the database, so scaling out further needs a connection pooler and a cache first."

> "I would start with least outstanding requests because our searches vary from 5 ms to 2 seconds. Round robin would be simpler, and I would accept it if the costs were similar."

## Practice prompts

1. You have 3 zones and 30 servers. Peak needs 18 servers' worth of capacity. Is losing a zone safe? What if a deploy is taking out 10% at the same time? (Check: 20 remain after the zone loss, so yes; with 3 more out, 17 remain, so no.)
2. After a release, one instance returns HTTP 500 in 2 ms and gets most of the traffic. Explain why and give two fixes.
3. Move a service from sticky in-memory sessions to stateless with no forced logouts.

## Rubric

- Separates layer 4 from layer 7 and chooses with a reason
- Matches the algorithm to request cost and connection lifetime
- Moves session and file state out of the app servers
- Removes the balancer as a single point of failure
- Designs health checks that do not cause cascading failure
- Calculates headroom for a zone loss
- Covers draining, slow start and safe deploys
- Identifies the next bottleneck after scaling out

## Sources

- [Google SRE book: load balancing in the datacenter](https://sre.google/sre-book/load-balancing-datacenter/)
- [Google SRE book: load balancing at the frontend](https://sre.google/sre-book/load-balancing-frontend/)
- [Marc Brooker: the power of two random choices](https://brooker.co.za/blog/2012/01/17/two-random.html)
- [gRPC: load balancing](https://grpc.io/blog/grpc-load-balancing/)
