# Design a news feed

The central question is when to do the work: when somebody posts, or when somebody reads. Skewed follower counts mean one answer does not fit every account.

## Requirements

**Functional**

1. Publish a post with text and optional media.
2. Follow and unfollow accounts.
3. Read a home feed of posts from followed accounts, newest first, with endless scrolling.

**Non-functional**

- Feed p99 under 300 ms at the server.
- A new post reaches most followers' feeds within 10 seconds.
- Authors see their own posts immediately.
- Feed reads are 99.95% available. A slightly stale feed beats an error.
- Deleted posts stop appearing within 10 seconds, or 10 minutes in the worst case if a cache invalidation is lost. Blocks apply on the next read.

**Out of scope:** machine-learned ranking, ads, comments, media transcoding, search. I will show where ranking would plug in.

## Estimates

Assumptions: 100M daily users, 150M active in the last 30 days, 10 feed opens a day, 1 user in 5 posts once a day, 200 followers on average, peak 3x average.

```
feed reads  = 100M x 10             = 1B per day = 11,600 per second, 35,000 at peak
posts       = 100M / 5              = 20M per day = 231 per second, about 700 at peak
fan-out     = 20M x 200             = 4B entries per day = 46,000 per second, 139,000 at peak
post rows   = 20M x 1 KB            = 20 GB per day = 7.3 TB per year
feed memory = 500 entries x 100 B   = 50 KB per user
            = 50 KB x 150M          = 7.5 TB, or 15 TB with one replica
hydration   = 35,000 x 20 posts     = 700,000 post lookups per second at peak
```

The 100 bytes per entry includes sorted-set overhead and is approximate.

**Conclusions.** Reads are 50 times posts, so precomputing pays off. The average hides the problem: one post by an account with 50M followers is 50M entries, which is 50M / 139,000 = 360 seconds of the entire peak fan-out capacity. Feed memory is expensive, so store IDs only, and only for active users.

## API

```
POST   /v1/posts            {text, media_ids[]}   Idempotency-Key: <uuid>   -> 201 {post_id}
DELETE /v1/posts/{id}
PUT    /v1/following/{user_id}        DELETE /v1/following/{user_id}
GET    /v1/feed?cursor=<opaque>&limit=20  -> {posts[], next_cursor}
```

The cursor encodes the last `(created_ms, post_id)` seen. Offsets fail here: new posts arriving at the top shift every page and cause repeats.

## Data model

| Data | Key | Store and reason |
|---|---|---|
| `posts` | partition `post_id` | Key-value store; fetched in batches by ID |
| `posts_by_author` | partition `author_id, month`, sort `post_id` descending | Wide-column; serves profiles and read-time merging |
| `followers` | partition `followee_id, bucket`, sort `follower_id` | Read by fan-out |
| `following` | partition `follower_id`, sort `followee_id` | Read when merging and filtering |
| Home feed | Redis sorted set `feed:{user_id}` | At most 500 entries, removed after 30 days without a visit |
| Author cache | Redis list `recent:{author_id}` | Last 100 post IDs, TTL 1 hour |

Post IDs are 64-bit and time-ordered. `bucket` is `hash(follower_id) mod 64` for huge accounts and 0 for everyone else, so no partition holds 50M rows.

In the feed set, the score is the creation time in milliseconds and the member is `post_id:author_id`. Do not use the ID as the score: Redis scores are doubles, exact only up to 2^53, so 64-bit IDs would be rounded.

The feed is a **derived view**. Losing it costs time, not data, because it can be rebuilt from `following` and `posts_by_author`.

## High-level design

```mermaid
flowchart LR
  A["Author"] --> PS["Post service"]
  PS --> PD["Post store"]
  PD -. "change stream" .-> Q["Fan-out log"]
  Q --> FW["Fan-out workers"]
  FW --> G["Follow graph"]
  FW --> FC["Redis: feed:{user_id}"]
  U["Reader"] --> FS["Feed service"]
  FS --> FC
  FS --> RC["Redis: recent:{author_id}"]
  FS --> PC["Post cache"]
  PC --> PD
```

**Write path.** The post service commits the post and returns 201. The change stream emits an event, so a crash after commit cannot lose the fan-out. A planner checks the follower count. For a normal account it splits followers into chunks of 1,000, and each worker adds the entry to those feeds and trims them to 500. `ZADD` with the same member twice changes nothing, so a repeated chunk is harmless.

**Read path.** The feed service reads a page of IDs from `feed:{user_id}`, merges recent posts from any celebrity accounts followed, and loads the posts by batch from the post cache (TTL 10 minutes). It drops deleted posts and blocked authors, then returns 20. Media URLs point to a CDN.

## Deep dives

### 1. Fan-out on write or on read

| Option | Read cost | Write cost | Problem |
|---|---|---|---|
| On write (push) | One lookup | One write per follower | Celebrities; work wasted on inactive users |
| On read (pull) | Query every followed account | One write | Following 500 accounts means 500 lookups per open |
| Hybrid | One lookup plus a few | Bounded | Two code paths |

**Choice: hybrid.** Push for accounts under 100,000 followers and pull above. At the threshold, one post costs 100,000 / 139,000 = 0.7 seconds of fleet capacity, which is bearable. The threshold is a starting guess to tune from fan-out lag.

Skip followers who have not visited for 30 days. When one returns, build the feed by pull, serve it, then store it.

This matches public accounts of Twitter's 2013-era design: timelines in Redis capped at 800 entries, no storage for users inactive for 30 days, and a plan to merge very large accounts at read time.

An account crossing the threshold can lose or repeat posts. Record `push` or `pull` on each post when it is published, and have the read path pull only the `pull` ones. After an account drops below the threshold, keep checking it for 30 days so its earlier posts are still found.

> Senior line: "Reads outnumber posts 50 to 1, so I precompute. I stop precomputing at the point where one post would delay everyone else's."

### 2. Merging at read time without a hot spot

A reader who follows 30 large accounts needs 30 `recent:{author_id}` lists. Fetch them in parallel, merge with the pushed page by `(created_ms, post_id)`, and take the top 20. It is a merge of sorted lists.

The risk is concentrated reads. If 20% of peak feed opens include one celebrity, that is 7,000 reads per second on one key, all on one shard.

- **More Redis replicas:** easy, but adds memory for every key to help a few.
- **In-process cache in the feed service, TTL 5 seconds:** with 200 servers, at most 200 / 5 = 40 reads per second for that key.

**Choice: in-process cache.** Five extra seconds fits within the 10-second freshness target. Merge concurrent misses so that only one request per server goes to Redis. The celebrity's post row is just as hot, so cache it the same way.

If a list does not answer within 50 ms, return the feed without that author, and mark the response as partial so the client refreshes soon.

> Senior line: "I moved the celebrity's cost from 50 million writes to one hot key, and a hot key is a problem I can cache."

### 3. Deletes, unfollows and your own posts

A deleted post's ID may be in thousands of feeds.

- **Remove it everywhere:** another full fan-out, and it can race with the original one.
- **Filter when loading posts:** one check on data already being fetched.

**Choice: filter on read.** The post row becomes a tombstone, and a consumer of the change stream writes that tombstone over the cached copy, retrying until it succeeds. The 10-minute TTL is the last resort. If the product needs a stricter promise, check a compact set of recently deleted IDs on every page.

Blocks and unfollows use the reader's `following` and block lists at read time, and a background job tidies the feed. Filtering shortens pages, so fetch 30 IDs to return 20, and continue if still short.

For read-your-own-writes, the feed service always merges the reader's own `recent` list, which the post service updates directly after commit.

> Senior line: "Feed entries are hints. The post row decides whether something may be shown."

## Failure modes

- **Fan-out lag grows.** Feeds are late but still served. Use separate queues for small and large fan-outs so that ordinary posts do not wait behind a 90,000-follower one. Alert on the age of the oldest event.
- **Redis feed shard dies.** Promote the replica. If both are lost, rebuild feeds on demand by pull, with a concurrency limit, and show a popular-posts page to the rest.
- **Post cache cold.** 700,000 lookups per second would hit the store. At a 95% hit rate it expects 35,000. Shed load and warm the cache before restoring traffic.
- **Follow graph slow.** Fan-out waits in the log; reads continue from existing feeds.
- **Duplicate events.** Sorted-set writes are idempotent.

## Trade-offs

- Hybrid fan-out costs a second code path and a threshold, in return for bounded writes.
- Storing IDs costs a hydration step, in return for small feeds and instant edits.
- A 500-entry cap means deep scrolling falls back to a slower pull query.
- Fan-out is eventually consistent; two followers may see a post seconds apart.

The weakest part is hydration, at 700,000 lookups per second. It drives cost, so I would measure it first.

## Follow-ups

- **Where does ranking go?** Collect about 500 candidates, score them after the merge, and save the ranked list under a session ID for 10 minutes so that pages stay stable.
- **What happens on a new follow?** Merge that author's recent posts into the feed in the background.
- **How do you show "new posts available"?** Poll a cheap endpoint for the newest score. Persistent connections are only worth it if you already run them.
- **How do you go multi-region?** Replicate posts and the follow graph, and run fan-out in each region into its own Redis. Feeds need no replication.
- **What if the average follower count doubles?** Fan-out writes double to 278,000 per second at peak; reads and feed memory stay the same.

## Rubric

- Uses the read-to-write ratio to justify precomputing
- Calculates fan-out volume and shows what one celebrity post costs
- Chooses a hybrid with a threshold, and admits it needs tuning
- Skips inactive users and can rebuild their feeds
- Uses cursor pagination and explains why offsets fail
- Treats the feed as a derived view and filters on the source of truth
- Handles the hot key created by read-time merging
- Makes fan-out durable and idempotent

## Sources

- [High Scalability: the architecture Twitter uses to deal with 150M active users](https://highscalability.com/the-architecture-twitter-uses-to-deal-with-150m-active-users/)
- [InfoQ: Timelines at Scale](https://www.infoq.com/presentations/Twitter-Timeline-Scalability)
- [Discord: how Discord stores trillions of messages, on merging duplicate requests](https://discord.com/blog/how-discord-stores-trillions-of-messages)
