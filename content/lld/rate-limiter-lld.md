# Rate limiter: token bucket and sliding window

Build the in-process library: given a key, say yes or no, and how long to wait. The distributed version is a system design question; its core is the same.

## Requirements

| Question | Answer assumed here |
|---|---|
| What is limited? | Any string key: user, API key, IP address |
| Same limit for everyone? | No. A function maps the key to its rule |
| Are bursts allowed? | Depends on the rule, so support two algorithms |
| Can one request cost more than 1? | Yes, a `cost` |
| Several limits at once? | Yes, such as 5 per second *and* 100 per hour |
| When over the limit? | Refuse at once and give `retry_after`. No waiting inside |
| Do refused requests count? | No |
| Out of scope | Several servers, HTTP headers, saving to disk |

Rules that must always hold:

1. Two threads can never spend the same token.
2. A request refused by one limit uses nothing from the others.
3. Forgetting an idle key never gives it extra allowance.

## Choosing an algorithm

| Algorithm | State per key | Behaviour | Choose when |
|---|---|---|---|
| Fixed window | One counter | Up to twice the limit around a window edge | Rough daily quotas |
| Sliding window log | One timestamp per accepted unit | Exact | Low limits, such as 5 logins per minute |
| Sliding window counter | Two counters | Close estimate | High limits with many keys |
| Token bucket | One number and a time | Allows a burst, then a steady rate | Default for APIs |

A token bucket of 10 refilled at 10 per second can pass almost 20 requests in one second: a full burst, then the refill. If the promise is "never more than 10 in *any* second", use the log.

The sliding window counter weights the previous window. Cloudflare's example: limit 50 per minute, 42 requests in the last minute, 18 so far, 15 seconds in. The estimate is 42 x 45/60 + 18 = 49.5, so the next request would exceed it.

## Entities and relationships

```mermaid
classDiagram
  class RateLimiter {
    -limits
    -lock
    -clock
    +allow(key, cost) Decision
    +sweep() int
  }
  class Limit {
    <<interface>>
    +check(now, cost) Decision
    +commit(now, cost)
    +idle(now) bool
  }
  class Decision {
    allowed
    remaining
    retryAfter
  }
  RateLimiter "1" *-- "many" Limit : one per key
  RateLimiter ..> Decision
  Limit <|.. TokenBucket
  Limit <|.. SlidingWindowLog
  Limit <|.. AllOf
  AllOf "1" *-- "many" Limit : all must agree
```

## Key design decisions

| Decision | Alternative | Why this one |
|---|---|---|
| `check` and `commit` are separate | One `try_acquire` | `AllOf` can ask every limit before spending from any |
| Clock is passed in, read under the lock | System time inside the algorithm | Tests never sleep, and time never runs backwards between threads |
| Refill worked out on demand | A timer thread adding tokens | A million idle keys cost no CPU |
| Whole nanoseconds, no floats | Fractional tokens | Rounding could refuse a request that is exactly on time |
| A factory builds the limit for a new key | One global setting | Free and paid plans need no extra code in the limiter |
| `sweep` is called by the owner | A hidden background thread | The library starts no threads, and tests decide when it runs |

**Whole-number bucket.** With 5 requests per second, a token is worth 200,000,000 ns. The bucket stores *credit in nanoseconds*: waiting 200 ms earns exactly one token, and spending one subtracts it. The time to wait is the missing credit.

Use a **monotonic** clock in production. A wall clock can jump when it is corrected, which would refill or freeze every bucket.

## Solution

```python
import threading
import time
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass

SECOND = 1_000_000_000  # all times are whole nanoseconds
MS = 1_000_000


@dataclass(frozen=True)
class Decision:
    allowed: bool
    remaining: int
    retry_after: int  # nanoseconds; 0 when allowed


class Limit(ABC):
    """State for one key. Not thread-safe: RateLimiter calls it under its lock."""

    @abstractmethod
    def check(self, now: int, cost: int) -> Decision:
        """Answers without spending. `remaining` is what is left if the caller commits."""

    @abstractmethod
    def commit(self, now: int, cost: int) -> None:
        """Spends. Call only after check allowed the same now and cost."""

    @abstractmethod
    def idle(self, now: int) -> bool:
        """True when this state equals a brand-new one, so it can be dropped."""


class TokenBucket(Limit):
    def __init__(self, capacity: int, refill_every: int, now: int) -> None:
        """Holds up to `capacity` tokens and earns one every `refill_every` ns."""
        if capacity < 1 or refill_every < 1:
            raise ValueError("capacity and refill_every must be positive")
        self._capacity = capacity
        self._refill_every = refill_every
        self._credit = capacity * refill_every  # starts full
        self._updated = now

    def _credit_at(self, now: int) -> int:
        return min(self._capacity * self._refill_every, self._credit + now - self._updated)

    def check(self, now: int, cost: int) -> Decision:
        if cost > self._capacity:
            raise ValueError("cost can never fit in this bucket")
        left = self._credit_at(now) - cost * self._refill_every
        if left < 0:
            return Decision(False, (left + cost * self._refill_every) // self._refill_every, -left)
        return Decision(True, left // self._refill_every, 0)

    def commit(self, now: int, cost: int) -> None:
        self._credit = self._credit_at(now) - cost * self._refill_every
        self._updated = now

    def idle(self, now: int) -> bool:
        return self._credit_at(now) == self._capacity * self._refill_every


class SlidingWindowLog(Limit):
    """At most `limit` units in any period of `window` ns."""

    def __init__(self, limit: int, window: int) -> None:
        if limit < 1 or window < 1:
            raise ValueError("limit and window must be positive")
        self._limit = limit
        self._window = window
        self._times: deque[int] = deque()  # one per accepted unit, oldest first

    def _expire(self, now: int) -> None:
        while self._times and self._times[0] <= now - self._window:
            self._times.popleft()

    def check(self, now: int, cost: int) -> Decision:
        if cost > self._limit:
            raise ValueError("cost can never fit in this window")
        self._expire(now)
        excess = len(self._times) + cost - self._limit
        if excess > 0:  # wait until that many old units have left
            return Decision(False, self._limit - len(self._times), self._times[excess - 1] + self._window - now)
        return Decision(True, -excess, 0)

    def commit(self, now: int, cost: int) -> None:
        self._times.extend([now] * cost)

    def idle(self, now: int) -> bool:
        self._expire(now)
        return not self._times


class AllOf(Limit):
    def __init__(self, *limits: Limit) -> None:
        if not limits:
            raise ValueError("at least one limit is needed")
        self._limits = limits

    def check(self, now: int, cost: int) -> Decision:
        answers = [limit.check(now, cost) for limit in self._limits]
        return Decision(
            all(a.allowed for a in answers),
            min(a.remaining for a in answers),
            max(a.retry_after for a in answers),
        )

    def commit(self, now: int, cost: int) -> None:
        for limit in self._limits:
            limit.commit(now, cost)

    def idle(self, now: int) -> bool:
        return all(limit.idle(now) for limit in self._limits)


class RateLimiter:
    def __init__(self, new_limit: Callable[[str, int], Limit], clock: Callable[[], int] = time.monotonic_ns) -> None:
        """new_limit(key, now) builds the state for a key seen for the first time."""
        self._new_limit = new_limit
        self._clock = clock
        self._limits: dict[str, Limit] = {}
        self._lock = threading.Lock()

    def allow(self, key: str, cost: int = 1) -> Decision:
        if cost < 1:
            raise ValueError("cost must be at least 1")
        with self._lock:
            now = self._clock()  # read inside the lock, so time never goes backwards
            limit = self._limits.get(key)
            if limit is None:
                limit = self._limits[key] = self._new_limit(key, now)
            decision = limit.check(now, cost)
            if decision.allowed:
                limit.commit(now, cost)
            return decision

    def sweep(self) -> int:
        """Drops idle keys and returns how many. Call it from time to time."""
        with self._lock:
            now = self._clock()
            idle = [key for key, limit in self._limits.items() if limit.idle(now)]
            for key in idle:
                del self._limits[key]
            return len(idle)


class FakeClock:
    def __init__(self) -> None:
        self.now = 0

    def __call__(self) -> int:
        return self.now


# Token bucket: a burst of 3, then one token every 200 ms.
clock = FakeClock()
bucket = RateLimiter(lambda key, now: TokenBucket(3, 200 * MS, now), clock)
assert [bucket.allow("ann").remaining for _ in range(3)] == [2, 1, 0]
assert bucket.allow("ann") == Decision(False, 0, 200 * MS)
assert bucket.allow("bob").allowed  # keys are separate
clock.now = 200 * MS - 1
assert bucket.allow("ann") == Decision(False, 0, 1)
clock.now = 200 * MS
assert bucket.allow("ann").allowed
clock.now = 60 * SECOND
assert bucket.allow("ann", cost=3).allowed  # a long wait earns 3, not 300
assert bucket.allow("ann", cost=2).retry_after == 400 * MS

# Sliding window: at most 3 in any second.
clock = FakeClock()
window = RateLimiter(lambda key, now: SlidingWindowLog(3, SECOND), clock)
for at in (0, 400 * MS, 900 * MS):
    clock.now = at
    assert window.allow("ann").allowed
assert window.allow("ann") == Decision(False, 0, 100 * MS)
assert window.allow("ann", cost=2).retry_after == 500 * MS  # both older ones must leave
clock.now = SECOND
assert window.allow("ann").allowed  # the first has just left
assert not window.allow("ann").allowed

# Both limits must agree, and a refusal spends nothing.
clock = FakeClock()
both = RateLimiter(lambda key, now: AllOf(SlidingWindowLog(2, SECOND), TokenBucket(3, 3600 * SECOND, now)), clock)
assert both.allow("ann").allowed and both.allow("ann").allowed
for _ in range(5):
    assert not both.allow("ann").allowed  # refused by the window only
clock.now = SECOND
assert both.allow("ann") == Decision(True, 0, 0)  # the third hourly token is still there
refused = both.allow("ann")
assert not refused.allowed and refused.retry_after == 3599 * SECOND

# Limits by plan, bad input, and dropping idle keys.
clock = FakeClock()
plans = RateLimiter(lambda key, now: TokenBucket(5 if key.startswith("pro:") else 1, SECOND, now), clock)
assert plans.allow("pro:x", cost=5).allowed
assert plans.allow("free:y").allowed and not plans.allow("free:y").allowed
for bad_cost in (0, 2):
    try:
        plans.allow("free:y", cost=bad_cost)
        raise AssertionError("expected ValueError")
    except ValueError:
        pass
clock.now = SECOND
assert plans.sweep() == 1  # free:y is full again, pro:x is not
assert not plans.allow("pro:x", cost=2).allowed  # its history survived
clock.now = 5 * SECOND
assert plans.sweep() == 1

# 40 threads compete for 10 tokens while time stands still.
race = RateLimiter(lambda key, now: TokenBucket(10, SECOND, now), FakeClock())
start = threading.Barrier(40)
results = [False] * 40


def call(index: int) -> None:
    start.wait()
    results[index] = race.allow("shared").allowed


threads = [threading.Thread(target=call, args=(i,)) for i in range(40)]
for t in threads:
    t.start()
for t in threads:
    t.join()
assert sum(results) == 10
assert RateLimiter(lambda key, now: TokenBucket(1, SECOND, now)).allow("real clock").allowed
```

```cpp
#include <algorithm>
#include <atomic>
#include <cassert>
#include <chrono>
#include <cstdint>
#include <deque>
#include <functional>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <thread>
#include <unordered_map>
#include <utility>
#include <vector>

using Nanos = std::int64_t;  // all times are whole nanoseconds
constexpr Nanos SECOND = 1'000'000'000;
constexpr Nanos MS = 1'000'000;

struct Decision {
    bool allowed;
    std::int64_t remaining;
    Nanos retryAfter;  // 0 when allowed
    bool operator==(const Decision& o) const {
        return allowed == o.allowed && remaining == o.remaining && retryAfter == o.retryAfter;
    }
};

// State for one key. Not thread-safe: RateLimiter calls it under its lock.
class Limit {
public:
    virtual ~Limit() = default;
    // Answers without spending. `remaining` is what is left if the caller commits.
    virtual Decision check(Nanos now, std::int64_t cost) = 0;
    // Spends. Call only after check allowed the same now and cost.
    virtual void commit(Nanos now, std::int64_t cost) = 0;
    // True when this state equals a brand-new one, so it can be dropped.
    virtual bool idle(Nanos now) = 0;
};

// Holds up to `capacity` tokens and earns one every `refillEvery` ns.
class TokenBucket : public Limit {
public:
    TokenBucket(std::int64_t capacity, Nanos refillEvery, Nanos now)
        : capacity_(capacity), refillEvery_(refillEvery), updated_(now) {
        if (capacity < 1 || refillEvery < 1) throw std::invalid_argument("capacity and refillEvery must be positive");
        if (capacity > INT64_MAX / 4 / refillEvery) throw std::invalid_argument("bucket takes too long to fill");
        credit_ = capacity * refillEvery;  // starts full
    }
    Decision check(Nanos now, std::int64_t cost) override {
        if (cost > capacity_) throw std::invalid_argument("cost can never fit in this bucket");
        Nanos credit = creditAt(now), left = credit - cost * refillEvery_;
        if (left < 0) return {false, credit / refillEvery_, -left};
        return {true, left / refillEvery_, 0};
    }
    void commit(Nanos now, std::int64_t cost) override {
        credit_ = creditAt(now) - cost * refillEvery_;
        updated_ = now;
    }
    bool idle(Nanos now) override { return creditAt(now) == capacity_ * refillEvery_; }

private:
    Nanos creditAt(Nanos now) const { return std::min(capacity_ * refillEvery_, credit_ + (now - updated_)); }

    std::int64_t capacity_;
    Nanos refillEvery_, credit_ = 0, updated_;
};

// At most `limit` units in any period of `window` ns.
class SlidingWindowLog : public Limit {
public:
    SlidingWindowLog(std::int64_t limit, Nanos window) : limit_(limit), window_(window) {
        if (limit < 1 || window < 1) throw std::invalid_argument("limit and window must be positive");
    }
    Decision check(Nanos now, std::int64_t cost) override {
        if (cost > limit_) throw std::invalid_argument("cost can never fit in this window");
        expire(now);
        auto used = static_cast<std::int64_t>(times_.size());
        std::int64_t excess = used + cost - limit_;
        if (excess > 0)  // wait until that many old units have left
            return {false, limit_ - used, times_[static_cast<std::size_t>(excess - 1)] + window_ - now};
        return {true, -excess, 0};
    }
    void commit(Nanos now, std::int64_t cost) override {
        times_.insert(times_.end(), static_cast<std::size_t>(cost), now);
    }
    bool idle(Nanos now) override {
        expire(now);
        return times_.empty();
    }

private:
    void expire(Nanos now) {
        while (!times_.empty() && times_.front() <= now - window_) times_.pop_front();
    }

    std::int64_t limit_;
    Nanos window_;
    std::deque<Nanos> times_;  // one per accepted unit, oldest first
};

class AllOf : public Limit {
public:
    AllOf(std::unique_ptr<Limit> first, std::unique_ptr<Limit> second) {
        limits_.push_back(std::move(first));
        limits_.push_back(std::move(second));
    }
    Decision check(Nanos now, std::int64_t cost) override {
        Decision worst = limits_[0]->check(now, cost);
        for (std::size_t i = 1; i < limits_.size(); ++i) {
            Decision next = limits_[i]->check(now, cost);
            worst.allowed = worst.allowed && next.allowed;
            worst.remaining = std::min(worst.remaining, next.remaining);
            worst.retryAfter = std::max(worst.retryAfter, next.retryAfter);
        }
        return worst;
    }
    void commit(Nanos now, std::int64_t cost) override {
        for (auto& limit : limits_) limit->commit(now, cost);
    }
    bool idle(Nanos now) override {
        return std::all_of(limits_.begin(), limits_.end(), [now](auto& limit) { return limit->idle(now); });
    }

private:
    std::vector<std::unique_ptr<Limit>> limits_;
};

Nanos steadyNow() {
    return std::chrono::duration_cast<std::chrono::nanoseconds>(std::chrono::steady_clock::now().time_since_epoch())
        .count();
}

class RateLimiter {
public:
    using Clock = std::function<Nanos()>;
    using NewLimit = std::function<std::unique_ptr<Limit>(const std::string& key, Nanos now)>;

    // newLimit(key, now) builds the state for a key seen for the first time.
    explicit RateLimiter(NewLimit newLimit, Clock clock = steadyNow)
        : newLimit_(std::move(newLimit)), clock_(std::move(clock)) {}

    Decision allow(const std::string& key, std::int64_t cost = 1) {
        if (cost < 1) throw std::invalid_argument("cost must be at least 1");
        std::lock_guard<std::mutex> lock(mutex_);
        Nanos now = clock_();  // read inside the lock, so time never goes backwards
        auto it = limits_.find(key);
        if (it == limits_.end()) it = limits_.emplace(key, newLimit_(key, now)).first;
        Decision decision = it->second->check(now, cost);
        if (decision.allowed) it->second->commit(now, cost);
        return decision;
    }

    // Drops idle keys and returns how many. Call it from time to time.
    int sweep() {
        std::lock_guard<std::mutex> lock(mutex_);
        Nanos now = clock_();
        int dropped = 0;
        for (auto it = limits_.begin(); it != limits_.end();) {
            if (it->second->idle(now)) {
                it = limits_.erase(it);
                ++dropped;
            } else {
                ++it;
            }
        }
        return dropped;
    }

private:
    NewLimit newLimit_;
    Clock clock_;
    std::unordered_map<std::string, std::unique_ptr<Limit>> limits_;
    std::mutex mutex_;
};

int main() {
    Nanos now = 0;
    auto clock = [&now] { return now; };

    // Token bucket: a burst of 3, then one token every 200 ms.
    RateLimiter bucket([](const std::string&, Nanos t) { return std::make_unique<TokenBucket>(3, 200 * MS, t); }, clock);
    for (int left = 2; left >= 0; --left) assert(bucket.allow("ann") == (Decision{true, left, 0}));
    assert(bucket.allow("ann") == (Decision{false, 0, 200 * MS}));
    assert(bucket.allow("bob").allowed);  // keys are separate
    now = 200 * MS - 1;
    assert(bucket.allow("ann") == (Decision{false, 0, 1}));
    now = 200 * MS;
    assert(bucket.allow("ann").allowed);
    now = 60 * SECOND;
    assert(bucket.allow("ann", 3).allowed);  // a long wait earns 3, not 300
    assert(bucket.allow("ann", 2).retryAfter == 400 * MS);

    // Sliding window: at most 3 in any second.
    RateLimiter window([](const std::string&, Nanos) { return std::make_unique<SlidingWindowLog>(3, SECOND); }, clock);
    for (Nanos at : {Nanos{0}, 400 * MS, 900 * MS}) {
        now = at;
        assert(window.allow("ann").allowed);
    }
    assert(window.allow("ann") == (Decision{false, 0, 100 * MS}));
    assert(window.allow("ann", 2).retryAfter == 500 * MS);  // both older ones must leave
    now = SECOND;
    assert(window.allow("ann").allowed);  // the first has just left
    assert(!window.allow("ann").allowed);

    // Both limits must agree, and a refusal spends nothing.
    now = 0;
    RateLimiter both(
        [](const std::string&, Nanos t) {
            return std::make_unique<AllOf>(std::make_unique<SlidingWindowLog>(2, SECOND),
                                           std::make_unique<TokenBucket>(3, 3600 * SECOND, t));
        },
        clock);
    assert(both.allow("ann").allowed);
    assert(both.allow("ann").allowed);
    for (int i = 0; i < 5; ++i) assert(!both.allow("ann").allowed);  // refused by the window only
    now = SECOND;
    assert(both.allow("ann") == (Decision{true, 0, 0}));  // the third hourly token is still there
    Decision refused = both.allow("ann");
    assert(!refused.allowed && refused.retryAfter == 3599 * SECOND);

    // Limits by plan, bad input, and dropping idle keys.
    now = 0;
    RateLimiter plans(
        [](const std::string& key, Nanos t) {
            return std::make_unique<TokenBucket>(key.rfind("pro:", 0) == 0 ? 5 : 1, SECOND, t);
        },
        clock);
    assert(plans.allow("pro:x", 5).allowed);
    assert(plans.allow("free:y").allowed);
    assert(!plans.allow("free:y").allowed);
    for (int badCost : {0, 2}) {
        bool rejected = false;
        try {
            plans.allow("free:y", badCost);
        } catch (const std::invalid_argument&) {
            rejected = true;
        }
        assert(rejected);
    }
    now = SECOND;
    assert(plans.sweep() == 1);                // free:y is full again, pro:x is not
    assert(!plans.allow("pro:x", 2).allowed);  // its history survived
    now = 5 * SECOND;
    assert(plans.sweep() == 1);

    // 40 threads compete for 10 tokens while time stands still.
    RateLimiter race([](const std::string&, Nanos t) { return std::make_unique<TokenBucket>(10, SECOND, t); },
                     [] { return Nanos{0}; });
    std::atomic<bool> go{false};
    std::atomic<int> allowed{0};
    std::vector<std::thread> threads;
    for (int i = 0; i < 40; ++i)
        threads.emplace_back([&] {
            while (!go) std::this_thread::yield();
            if (race.allow("shared").allowed) ++allowed;
        });
    go = true;
    for (auto& t : threads) t.join();
    assert(allowed == 10);

    RateLimiter real([](const std::string&, Nanos t) { return std::make_unique<TokenBucket>(1, SECOND, t); });
    assert(real.allow("real clock").allowed);
}
```

## Concurrency considerations

- **Check and spend are one step.** If the lock covered only the spend, two threads could both see the last token.
- **One lock for all keys** is simple and held briefly. Under contention, split keys by hash into 16 or 64 limiters, each with its own lock. A key always maps to the same one, so limits stay exact.
- **A lock per key is harder than it looks.** While one thread holds a key's lock, `sweep` can delete that entry, and a third thread then creates a second state for the same key. The key now has double allowance.
- **`sweep` holds the lock while it visits every key.** With millions of keys, sweep one shard at a time.
- **Why dropping keys is safe:** only a state equal to a new one is dropped. Without `sweep`, an attacker who changes keys can fill memory.
- **Several servers.** Each process would allow the full limit. Keep the state in a shared store such as Redis, run check and spend as one atomic script, and use the store's clock. Decide what happens when the store is down: allow traffic for a product API, but be stricter for login attempts.

## Likely extensions

| Request | How the design takes it |
|---|---|
| Sliding window counter | A new `Limit` with two counters. `idle` means both are zero |
| Limit per user *and* per IP | `AllOf` covers one key only. Two keys need `RateLimiter` to look up both states under one lock, then check all and commit all |
| Change limits while running | Replace the state for that key. Decide whether spent tokens carry over |
| Wait instead of refusing | A wrapper that sleeps for `retry_after` with a maximum. Several waiters may wake together and must check again |
| Limit requests in progress | A different tool: a semaphore, because capacity returns when work *ends*, not with time |
| HTTP | An adapter turns a refusal into 429 with `Retry-After`, rounding seconds *up* |

## What a senior candidate says

> "I would use a token bucket for the public API, because a client loading a page sends ten calls at once and that is fine. For login I want an exact window. Both sit behind the same interface, so the endpoint configuration decides."

## Rubric

- Asks about bursts, keys, plans and what happens on refusal
- Compares algorithms by accuracy, memory and burst behaviour
- Refills on demand rather than with a timer
- Injects a monotonic clock and tests without sleeping
- Makes check and spend atomic
- Combines limits without spending on a refusal
- Returns a correct `retry_after`
- Bounds memory for idle keys, and explains why dropping them is safe

## Sources

- [Cloudflare: counting things, a lot of different things](https://blog.cloudflare.com/counting-things-a-lot-of-different-things/)
- [Amazon API Gateway: request throttling with a token bucket](https://docs.aws.amazon.com/apigateway/latest/developerguide/api-gateway-request-throttling.html)
- [Python: time.monotonic](https://docs.python.org/3/library/time.html)
