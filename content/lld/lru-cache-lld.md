# In-memory cache: pluggable eviction and thread safety

The DSA version asks for O(1) `get` and `put`. The design version asks for more: change the eviction rule without rewriting the cache, and survive many threads.

## Requirements

| Question | Answer assumed here |
|---|---|
| What limits the size? | Number of entries. Limits in bytes come later |
| Which eviction rules? | LRU (least recently used) and LFU (least frequently used), with others possible |
| How are LFU ties broken? | The least recently used among the least frequent |
| Does updating a key count as a use? | Yes |
| What does a miss return? | A default, not an exception |
| Many threads? | Yes, in one process |
| Should the caller learn what was evicted? | Yes, `put` returns it, so the caller can log it or write it back |
| Out of scope | Expiry, loading missing values, sharing across servers |

Rules that must always hold:

1. The cache never exceeds its capacity.
2. The store and the policy know exactly the same keys.

The second rule is the source of most bugs here.

## Entities and relationships

```mermaid
classDiagram
  class Cache {
    -capacity
    -store
    -lock
    +get(key) value
    +put(key, value) evicted
    +remove(key) bool
  }
  class EvictionPolicy {
    <<interface>>
    +added(key)
    +used(key)
    +removed(key)
    +evict() key
  }
  class LruPolicy {
    -order
  }
  class LfuPolicy {
    -counts
    -buckets
    -lowest
  }
  Cache "1" *-- "1" EvictionPolicy : owns
  EvictionPolicy <|.. LruPolicy
  EvictionPolicy <|.. LfuPolicy
```

The cache owns the values. The policy sees only keys and answers one question: *who goes next?*

## Key design decisions

| Decision | Alternative | Why this one |
|---|---|---|
| The policy tracks keys in its own structures | One node type shared by cache and policy | Adds one extra hash lookup and a copy of each key, but policies stay independent |
| Strategy by composition | `LruCache` and `LfuCache` subclasses | Locking and capacity are written once |
| `evict()` chooses *and* forgets the key | Choose, then a separate `removed` call | Fewer steps that can be half done |
| Evict **before** adding the new key | Add, then evict | With LFU a new key has count 1, so evicting afterwards could remove the key just added |
| Each cache gets its own policy object | Sharing one | A shared policy would mix keys from two caches |

**LRU** is a hash map plus a doubly linked list. Python's `OrderedDict` is exactly that. In C++, a `std::list` with a map of iterators works because `splice` moves a node in O(1) without invalidating iterators.

**LFU** keeps one LRU-ordered bucket per use count and remembers the lowest count:

```mermaid
flowchart LR
  L["lowest = 1"] --> B1["count 1: d, e"]
  B1 -->|"d is used"| B2["count 2: a, d"]
  B2 --> B5["count 5: b"]
```

- On use, move the key from bucket `n` to `n + 1`. If `n` was the lowest and is now empty, the lowest is `n + 1`.
- On add, the count is 1, so the lowest is 1.
- After an explicit `remove`, the lowest bucket may vanish. The code then searches for the new lowest at the next eviction. That costs time in the number of distinct counts, but only after a removal. Everything else is O(1) on average.

## Solution

```python
import random
import threading
from abc import ABC, abstractmethod
from collections import OrderedDict
from collections.abc import Hashable


class EvictionPolicy[K: Hashable](ABC):
    """Tracks keys only. Not thread-safe: Cache calls it under its lock."""

    @abstractmethod
    def added(self, key: K) -> None: ...

    @abstractmethod
    def used(self, key: K) -> None: ...

    @abstractmethod
    def removed(self, key: K) -> None: ...

    @abstractmethod
    def evict(self) -> K:
        """Chooses a key and forgets it. Called only when at least one key exists."""


class LruPolicy[K: Hashable](EvictionPolicy[K]):
    def __init__(self) -> None:
        self._order: OrderedDict[K, None] = OrderedDict()  # oldest first

    def added(self, key: K) -> None:
        self._order[key] = None

    def used(self, key: K) -> None:
        self._order.move_to_end(key)

    def removed(self, key: K) -> None:
        del self._order[key]

    def evict(self) -> K:
        return self._order.popitem(last=False)[0]


class LfuPolicy[K: Hashable](EvictionPolicy[K]):
    def __init__(self) -> None:
        self._counts: dict[K, int] = {}
        self._buckets: dict[int, OrderedDict[K, None]] = {}  # use count -> keys, oldest first
        self._lowest = 0

    def added(self, key: K) -> None:
        self._place(key, 1)
        self._lowest = 1

    def used(self, key: K) -> None:
        count = self._counts[key]
        self._take(key)
        self._place(key, count + 1)
        if count == self._lowest and count not in self._buckets:
            self._lowest = count + 1

    def removed(self, key: K) -> None:
        self._take(key)

    def evict(self) -> K:
        if self._lowest not in self._buckets:  # only after an explicit removal
            self._lowest = min(self._buckets)
        key = next(iter(self._buckets[self._lowest]))
        self._take(key)
        return key

    def _place(self, key: K, count: int) -> None:
        self._counts[key] = count
        self._buckets.setdefault(count, OrderedDict())[key] = None

    def _take(self, key: K) -> None:
        count = self._counts.pop(key)
        bucket = self._buckets[count]
        del bucket[key]
        if not bucket:
            del self._buckets[count]


class Cache[K: Hashable, V]:
    def __init__(self, capacity: int, policy: EvictionPolicy[K]) -> None:
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        self._capacity = capacity
        self._policy = policy
        self._store: dict[K, V] = {}
        self._lock = threading.Lock()

    def get(self, key: K, default: V | None = None) -> V | None:
        with self._lock:  # a read also changes the eviction order
            if key not in self._store:
                return default
            self._policy.used(key)
            return self._store[key]

    def put(self, key: K, value: V) -> tuple[K, V] | None:
        """Returns the evicted entry, if any."""
        with self._lock:
            if key in self._store:
                self._store[key] = value
                self._policy.used(key)
                return None
            evicted = None
            if len(self._store) == self._capacity:  # make room first
                victim = self._policy.evict()
                evicted = (victim, self._store.pop(victim))
            self._store[key] = value
            self._policy.added(key)
            return evicted

    def remove(self, key: K) -> bool:
        with self._lock:
            if key not in self._store:
                return False
            del self._store[key]
            self._policy.removed(key)
            return True

    def __len__(self) -> int:
        with self._lock:
            return len(self._store)


# LRU: reading "a" saves it, so "b" goes.
lru: Cache[str, int] = Cache(2, LruPolicy())
assert lru.put("a", 1) is None
assert lru.put("b", 2) is None
assert lru.get("a") == 1
assert lru.put("c", 3) == ("b", 2)
assert lru.get("b") is None and lru.get("b", -1) == -1
assert lru.put("a", 10) is None  # an update evicts nothing and counts as a use
assert lru.put("d", 4) == ("c", 3)
assert lru.get("a") == 10

# LFU: "a" was used most; "b" and "c" tie, and "b" is older.
lfu: Cache[str, int] = Cache(3, LfuPolicy())
for name in "abc":
    lfu.put(name, ord(name))
lfu.get("a")
lfu.get("a")
lfu.get("b")
lfu.get("c")
assert lfu.put("d", 0) == ("b", ord("b"))
assert lfu.put("e", 0) == ("d", 0)  # "d" has the lowest count now

# Removing the only key in the lowest bucket must not break eviction.
assert lfu.remove("e") and not lfu.remove("e")
lfu.put("f", 0)
lfu.get("f")
lfu.get("f")
lfu.get("f")  # counts: a=3, c=2, f=4
assert lfu.remove("c")
lfu.put("g", 0)
assert lfu.remove("g")
lfu.put("h", 0)
for _ in range(5):
    lfu.get("h")  # counts: a=3, f=4, h=6
assert lfu.remove("a")
lfu.put("i", 0)
assert lfu.put("j", 0) == ("i", 0)

single: Cache[int, int] = Cache(1, LfuPolicy())
single.put(1, 1)
single.get(1)
assert single.put(2, 2) == (1, 1) and single.get(2) == 2

try:
    Cache(0, LruPolicy())
    raise AssertionError("expected ValueError")
except ValueError:
    pass


def stress(cache: Cache[int, int], seed: int, errors: list[str]) -> None:
    rng = random.Random(seed)
    try:
        for _ in range(2000):
            key = rng.randrange(50)
            action = rng.randrange(10)
            if action < 5:
                value = cache.get(key)
                assert value is None or value == key * 10
            elif action < 9:
                cache.put(key, key * 10)
            else:
                cache.remove(key)
            assert len(cache) <= 16
    except Exception as error:  # a failure inside a thread would otherwise be lost
        errors.append(repr(error))


for policy in (LruPolicy[int](), LfuPolicy[int]()):
    shared: Cache[int, int] = Cache(16, policy)
    errors: list[str] = []
    threads = [threading.Thread(target=stress, args=(shared, seed, errors)) for seed in range(8)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert errors == []
    # Store and policy still agree: 16 new keys push out exactly the old ones.
    before = len(shared)
    evicted = [shared.put(1000 + i, 0) for i in range(16)]
    assert sum(e is not None for e in evicted) == before
    assert len(shared) == 16
```

```cpp
#include <algorithm>
#include <atomic>
#include <cassert>
#include <list>
#include <memory>
#include <mutex>
#include <optional>
#include <random>
#include <stdexcept>
#include <string>
#include <thread>
#include <unordered_map>
#include <utility>
#include <vector>

// Tracks keys only. Not thread-safe: Cache calls it under its lock.
template <typename K>
class EvictionPolicy {
public:
    virtual ~EvictionPolicy() = default;
    virtual void added(const K& key) = 0;
    virtual void used(const K& key) = 0;
    virtual void removed(const K& key) = 0;
    virtual K evict() = 0;  // chooses a key and forgets it; needs at least one key
};

template <typename K>
class LruPolicy : public EvictionPolicy<K> {
public:
    void added(const K& key) override { where_[key] = order_.insert(order_.end(), key); }
    void used(const K& key) override { order_.splice(order_.end(), order_, where_.at(key)); }
    void removed(const K& key) override {
        auto it = where_.find(key);
        order_.erase(it->second);
        where_.erase(it);
    }
    K evict() override {
        K key = order_.front();
        removed(key);
        return key;
    }

private:
    std::list<K> order_;  // oldest first
    std::unordered_map<K, typename std::list<K>::iterator> where_;
};

template <typename K>
class LfuPolicy : public EvictionPolicy<K> {
public:
    void added(const K& key) override {
        place(key, 1);
        lowest_ = 1;
    }
    void used(const K& key) override {
        long long count = entries_.at(key).count;
        take(key);
        place(key, count + 1);
        if (count == lowest_ && !buckets_.count(count)) lowest_ = count + 1;
    }
    void removed(const K& key) override { take(key); }
    K evict() override {
        if (!buckets_.count(lowest_)) {  // only after an explicit removal
            lowest_ = buckets_.begin()->first;
            for (const auto& bucket : buckets_) lowest_ = std::min(lowest_, bucket.first);
        }
        K key = buckets_.at(lowest_).front();
        take(key);
        return key;
    }

private:
    struct Entry {
        long long count;
        typename std::list<K>::iterator position;
    };
    void place(const K& key, long long count) {
        auto& bucket = buckets_[count];
        entries_[key] = Entry{count, bucket.insert(bucket.end(), key)};
    }
    void take(const K& key) {
        auto it = entries_.find(key);
        auto bucket = buckets_.find(it->second.count);
        bucket->second.erase(it->second.position);
        if (bucket->second.empty()) buckets_.erase(bucket);
        entries_.erase(it);
    }

    std::unordered_map<K, Entry> entries_;
    std::unordered_map<long long, std::list<K>> buckets_;  // use count -> keys, oldest first
    long long lowest_ = 0;
};

template <typename K, typename V>
class Cache {
public:
    Cache(std::size_t capacity, std::unique_ptr<EvictionPolicy<K>> policy)
        : capacity_(capacity), policy_(std::move(policy)) {
        if (capacity == 0) throw std::invalid_argument("capacity must be at least 1");
    }

    std::optional<V> get(const K& key) {
        std::lock_guard<std::mutex> lock(mutex_);  // a read also changes the eviction order
        auto it = store_.find(key);
        if (it == store_.end()) return std::nullopt;
        policy_->used(key);
        return it->second;  // a copy: a reference could dangle after an eviction
    }

    // Returns the evicted entry, if any.
    std::optional<std::pair<K, V>> put(const K& key, V value) {
        std::lock_guard<std::mutex> lock(mutex_);
        auto it = store_.find(key);
        if (it != store_.end()) {
            it->second = std::move(value);
            policy_->used(key);
            return std::nullopt;
        }
        std::optional<std::pair<K, V>> evicted;
        if (store_.size() == capacity_) {  // make room first
            K victim = policy_->evict();
            auto old = store_.find(victim);
            evicted.emplace(victim, std::move(old->second));
            store_.erase(old);
        }
        store_.emplace(key, std::move(value));
        policy_->added(key);
        return evicted;
    }

    bool remove(const K& key) {
        std::lock_guard<std::mutex> lock(mutex_);
        if (store_.erase(key) == 0) return false;
        policy_->removed(key);
        return true;
    }

    std::size_t size() const {
        std::lock_guard<std::mutex> lock(mutex_);
        return store_.size();
    }

private:
    const std::size_t capacity_;
    std::unique_ptr<EvictionPolicy<K>> policy_;
    std::unordered_map<K, V> store_;
    mutable std::mutex mutex_;
};

void stress(std::unique_ptr<EvictionPolicy<int>> policy) {
    Cache<int, int> cache(16, std::move(policy));
    std::atomic<int> errors{0};
    std::vector<std::thread> threads;
    for (unsigned seed = 0; seed < 8; ++seed)
        threads.emplace_back([&cache, &errors, seed] {
            std::mt19937 rng(seed);
            for (int i = 0; i < 2000; ++i) {
                int key = static_cast<int>(rng() % 50);
                unsigned action = rng() % 10;
                if (action < 5) {
                    auto value = cache.get(key);
                    if (value && *value != key * 10) ++errors;
                } else if (action < 9) {
                    cache.put(key, key * 10);
                } else {
                    cache.remove(key);
                }
                if (cache.size() > 16) ++errors;
            }
        });
    for (auto& t : threads) t.join();
    assert(errors == 0);
    // Store and policy still agree: 16 new keys push out exactly the old ones.
    std::size_t before = cache.size(), evicted = 0;
    for (int i = 0; i < 16; ++i)
        if (cache.put(1000 + i, 0)) ++evicted;
    assert(evicted == before);
    assert(cache.size() == 16);
}

int main() {
    using Evicted = std::pair<std::string, int>;

    // LRU: reading "a" saves it, so "b" goes.
    Cache<std::string, int> lru(2, std::make_unique<LruPolicy<std::string>>());
    assert(!lru.put("a", 1));
    assert(!lru.put("b", 2));
    assert(lru.get("a") == 1);
    assert(lru.put("c", 3) == Evicted("b", 2));
    assert(!lru.get("b"));
    assert(!lru.put("a", 10));  // an update evicts nothing and counts as a use
    assert(lru.put("d", 4) == Evicted("c", 3));
    assert(lru.get("a") == 10);

    // LFU: "a" was used most; "b" and "c" tie, and "b" is older.
    Cache<std::string, int> lfu(3, std::make_unique<LfuPolicy<std::string>>());
    lfu.put("a", 1);
    lfu.put("b", 2);
    lfu.put("c", 3);
    lfu.get("a");
    lfu.get("a");
    lfu.get("b");
    lfu.get("c");
    assert(lfu.put("d", 0) == Evicted("b", 2));
    assert(lfu.put("e", 0) == Evicted("d", 0));  // "d" has the lowest count now

    // Removing the only key in the lowest bucket must not break eviction.
    assert(lfu.remove("e"));
    assert(!lfu.remove("e"));
    lfu.put("f", 0);
    for (int i = 0; i < 3; ++i) lfu.get("f");  // counts: a=3, c=2, f=4
    assert(lfu.remove("c"));
    lfu.put("g", 0);
    assert(lfu.remove("g"));
    lfu.put("h", 0);
    for (int i = 0; i < 5; ++i) lfu.get("h");  // counts: a=3, f=4, h=6
    assert(lfu.remove("a"));
    lfu.put("i", 0);
    assert(lfu.put("j", 0) == Evicted("i", 0));

    Cache<int, int> single(1, std::make_unique<LfuPolicy<int>>());
    single.put(1, 1);
    single.get(1);
    assert(single.put(2, 2) == std::make_pair(1, 1));
    assert(single.get(2) == 2);

    bool rejected = false;
    try {
        Cache<int, int> bad(0, std::make_unique<LruPolicy<int>>());
    } catch (const std::invalid_argument&) {
        rejected = true;
    }
    assert(rejected);

    stress(std::make_unique<LruPolicy<int>>());
    stress(std::make_unique<LfuPolicy<int>>());
}
```

## Concurrency considerations

- **`get` is a write.** It changes the order. A read-write lock with `get` on the read side corrupts the list. This is the most common mistake in this problem.
- **One mutex is a fair start.** Each call holds it briefly. Measure before going further.
- **Under contention, shard.** Use 16 caches, each with its own lock and policy, and pick one by the key's hash. Eviction is then per shard, so the order is approximate and a skewed shard evicts early.
- **Or record reads lazily.** Caffeine, a Java cache, puts reads into small buffers and applies them to the policy in batches. It may drop some records when buffers fill. Slightly wrong order is a fair price for fast reads.
- **Callbacks stay outside the lock.** `put` returns the evicted entry instead of calling a listener, so slow work cannot block others or call back into the cache and deadlock.
- **Returned values are shared.** In Python, `get` returns the same object that is stored. Cache immutable values, or copy.

## Likely extensions

| Request | How the design takes it |
|---|---|
| FIFO or random eviction | A new policy. For FIFO, `used` does nothing |
| Time to live | Store `(value, expires_at)` with an injected clock. Check it in `get`, and remove expired keys. Not an eviction policy, since expired data must go even when there is room |
| Limit in bytes | The cache sums weights and evicts in a loop until the new entry fits. Refuse an entry larger than the whole cache |
| Load on miss | `get_or_load(key, loader)` with one shared future per key, so 100 callers trigger one load. Run the loader outside the lock |
| Hit rate metrics | Counters in `Cache`, since every policy needs them |
| Old LFU favourites that never leave | Halve the counts from time to time, or use a policy such as W-TinyLFU, which combines a recency window with estimated frequency |

LRU does badly when a scan reads many keys once, because it pushes out the useful ones. LFU resists scans but adapts slowly when popularity changes. Pick with a replay of real traffic.

## What a senior candidate says

> "The cache owns storage and locking, and the policy only ranks keys. That costs a second hash lookup per call. If profiling said it mattered, I would merge the node types and give up some of the separation."

## Rubric

- Separates storage and locking from the eviction rule
- Implements LRU in O(1) and explains the map plus list
- Implements LFU with count buckets, a lowest count and a tie rule
- Evicts before inserting, so a new LFU key is not its own victim
- Keeps store and policy in step on update, removal and eviction
- Knows that `get` changes state and needs the lock
- Offers sharding with its trade-off, only if contention is shown
- Tests ties, updates, removal, capacity 1 and concurrent use

## Sources

- [Python: OrderedDict and LRU recipes](https://docs.python.org/3/library/collections.html)
- [cppreference: list splice](https://en.cppreference.com/w/cpp/container/list/splice)
- [Einziger, Friedman, Manes: TinyLFU](https://arxiv.org/abs/1512.00727)
- [High Scalability: design of a modern cache](https://highscalability.com/design-of-a-modern-cache/)
- [Caffeine wiki: efficiency](https://github.com/ben-manes/caffeine/wiki/Efficiency)
