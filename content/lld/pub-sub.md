# In-memory pub/sub queue

Publishers add messages to a topic. Each consumer group receives every message, and the consumers inside a group share them. The marks are in the delivery guarantee: say exactly when a message can be repeated and when it can be lost.

## Requirements

| Question | Answer assumed here |
|---|---|
| Who gets a message? | Every group, and one consumer at a time inside a group |
| From where does a new group read? | From the end: only messages published after it joined |
| How does a consumer wait? | `poll` blocks until there is a message or a timeout |
| What if a consumer crashes? | Its message is delivered again when its lease ends |
| Is order guaranteed? | First deliveries are handed out in order. Processing order is not guaranteed |
| What if a group is slow? | The topic has a capacity. `publish` fails when it is full |
| Out of scope | Disk, network, several machines, exactly-once |

## The guarantee, stated precisely

For each group, a message published after the group joined is **delivered at least once, provided that** the process stays alive and some consumer of the group keeps polling.

| Event | Result |
|---|---|
| Acknowledged | Never delivered to that group again |
| No acknowledgement before the lease ends | Available to any consumer of the group, with `attempt` one higher |
| Processed, but the consumer crashed before `ack` | **Processed twice.** Consumers must tolerate this |
| `ack` after the message was delivered to someone else | Returns false and changes nothing |
| `ack` after the lease ended, but before redelivery | Accepted: nobody else has the message |
| The process dies | Everything is lost, because nothing is on disk |

The consumer must `ack` *after* its work. Acknowledging first gives at-most-once: a crash in between loses the message.

The lease works like the visibility timeout in Amazon SQS. The groups with shared messages resemble Redis Streams groups and Kafka's share groups. Classic Kafka consumer groups differ: each partition belongs to one consumer, which commits a single offset.

## Entities and relationships

```mermaid
classDiagram
  class Broker {
    -topics
    +topic(name) Topic
    +close()
  }
  class Topic {
    -log
    -base
    -groups
    -lock
    +publish(payload) offset
    +subscribe(group, leaseMs) Group
    +close()
  }
  class Group {
    -next
    -leases
    +poll(timeout) Delivery
    +ack(delivery) bool
    +nack(delivery) bool
    +committed() offset
  }
  class Lease {
    attempt
    deadline
  }
  class Delivery {
    offset
    payload
    attempt
  }
  class Clock {
    <<interface>>
    +now() int
    +waitUntil(condition, deadline)
  }
  Broker "1" *-- "many" Topic
  Topic "1" *-- "many" Group
  Group "1" *-- "many" Lease : one per unfinished message
  Group ..> Delivery
  Topic --> Clock
```

One group in the middle of its work. `next` is 6, and offsets 2 and 4 are leased:

| Offset | 0 | 1 | 2 | 3 | 4 | 5 | 6 | 7 |
|---|---|---|---|---|---|---|---|---|
| State | done | done | leased | done | leased | done | new | new |

The committed offset is 2, the lowest unfinished one. "Done" needs no storage: it means below `next` and not leased.

## Key design decisions

| Decision | Alternative | Why this one |
|---|---|---|
| One shared log, with an offset per group | A queue per group | Each message is stored once, and a new group costs almost nothing |
| A lease per message | Only one committed offset per group | With one offset, a slow message blocks its finished neighbours, or a crash repeats all of them |
| `attempt` identifies the delivery | `ack(offset)` | A consumer that lost its lease could acknowledge work that another consumer is still doing |
| A full topic refuses | Drop the oldest message | Dropping would break the guarantee silently. Now the publisher decides |
| Expired leases are found during `poll` | A background thread | If nobody polls, nobody could receive it anyway |
| The clock also does the waiting | Only `now()` is injected | Tests of timeouts would otherwise need real sleeps |

## Solution

```python
import threading
import time
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass


FOREVER = 2**63 - 1  # a deadline that never comes; all times are whole milliseconds


class Clock(ABC):
    @abstractmethod
    def now(self) -> int: ...

    @abstractmethod
    def wait_until(self, condition: threading.Condition, deadline: int) -> None:
        """Waits, with the condition's lock held, for a notify or the deadline. May return early."""


class SystemClock(Clock):
    def now(self) -> int:
        return time.monotonic_ns() // 1_000_000

    def wait_until(self, condition: threading.Condition, deadline: int) -> None:
        condition.wait(None if deadline == FOREVER else max(0, deadline - self.now()) / 1000)

class Closed(Exception):
    pass


class TopicFull(Exception):
    pass


@dataclass(frozen=True)
class Delivery:
    offset: int
    payload: str
    attempt: int  # 1 for the first delivery; also proves which delivery an ack belongs to


@dataclass
class Lease:
    attempt: int
    deadline: int


class Group:
    """One consumer group's position in a topic. All its state is guarded by the topic's lock."""

    def __init__(self, topic: "Topic", start: int, lease_ms: int) -> None:
        self._topic = topic
        self._lease_ms = lease_ms
        self._next = start  # the next offset nobody in this group has seen
        self._leases: dict[int, Lease] = {}  # delivered but not acknowledged

    def poll(self, timeout_ms: int = FOREVER) -> Delivery | None:
        """Returns None on timeout. After close, drains the group and then raises Closed."""
        topic = self._topic
        with topic.changed:
            start = topic.clock.now()
            give_up = FOREVER if timeout_ms == FOREVER else start + timeout_ms
            while True:
                now = topic.clock.now()
                delivery = self._take(now)
                if delivery:
                    return delivery
                if topic.closed and not self._leases:
                    raise Closed
                if now >= give_up:
                    return None
                next_expiry = min((lease.deadline for lease in self._leases.values()), default=FOREVER)
                topic.clock.wait_until(topic.changed, min(give_up, next_expiry))

    def ack(self, delivery: Delivery) -> bool:
        """False if this delivery was already acknowledged or has been replaced by a newer one."""
        with self._topic.changed:
            lease = self._leases.get(delivery.offset)
            if lease is None or lease.attempt != delivery.attempt:
                return False
            del self._leases[delivery.offset]
            self._topic.trim()
            if self._topic.closed:
                self._topic.changed.notify_all()  # pollers may be waiting for the group to drain
            return True

    def nack(self, delivery: Delivery) -> bool:
        """Processing failed: make the message available again now."""
        with self._topic.changed:
            lease = self._leases.get(delivery.offset)
            if lease is None or lease.attempt != delivery.attempt:
                return False
            lease.deadline = self._topic.clock.now()
            self._topic.changed.notify_all()
            return True

    def committed(self) -> int:
        """Every offset below this one is finished for this group."""
        with self._topic.changed:
            return self.position()

    def position(self) -> int:  # call with the lock held
        return min(self._leases, default=self._next)

    def _take(self, now: int) -> Delivery | None:
        expired = [offset for offset, lease in self._leases.items() if lease.deadline <= now]
        if expired:
            offset = min(expired)  # redeliver before handing out new messages
            attempt = self._leases[offset].attempt + 1
        elif self._next < self._topic.end():
            offset, attempt = self._next, 1
            self._next += 1
        else:
            return None
        self._leases[offset] = Lease(attempt, now + self._lease_ms)
        return Delivery(offset, self._topic.payload(offset), attempt)


class Topic:
    def __init__(self, capacity: int, clock: Clock) -> None:
        self._capacity = capacity
        self._log: deque[str] = deque()
        self._base = 0  # offset of _log[0]
        self._groups: dict[str, Group] = {}
        self.clock = clock
        self.closed = False
        self.changed = threading.Condition()  # one lock for the log and every group

    def publish(self, payload: str) -> int:
        """Returns the offset. Raises TopicFull if the slowest group is `capacity` messages behind."""
        with self.changed:
            if self.closed:
                raise Closed
            if len(self._log) >= self._capacity:
                raise TopicFull
            offset = self.end()
            self._log.append(payload)
            self.trim()  # with no groups, nobody will ever read it
            self.changed.notify_all()  # every group gets its own copy
            return offset

    def subscribe(self, group: str, lease_ms: int = 30_000) -> Group:
        """Joins the group, creating it at the end of the log if it is new."""
        if lease_ms < 1:
            raise ValueError("lease_ms must be positive")
        with self.changed:
            if self.closed:
                raise Closed
            if group not in self._groups:
                self._groups[group] = Group(self, self.end(), lease_ms)
            return self._groups[group]

    def close(self) -> None:
        with self.changed:
            self.closed = True
            self.changed.notify_all()

    # The methods below are for Group and are called with the lock held.

    def end(self) -> int:
        return self._base + len(self._log)

    def payload(self, offset: int) -> str:
        return self._log[offset - self._base]

    def trim(self) -> None:
        """Forgets messages that every group has finished."""
        keep_from = min((group.position() for group in self._groups.values()), default=self.end())
        while self._base < keep_from:
            self._log.popleft()
            self._base += 1


class Broker:
    def __init__(self, capacity: int = 10_000, clock: Clock | None = None) -> None:
        if capacity < 1:
            raise ValueError("capacity must be positive")
        self._capacity = capacity
        self._clock = clock or SystemClock()
        self._topics: dict[str, Topic] = {}
        self._lock = threading.Lock()

    def topic(self, name: str) -> Topic:
        with self._lock:
            if name not in self._topics:
                self._topics[name] = Topic(self._capacity, self._clock)
            return self._topics[name]

    def close(self) -> None:
        with self._lock:
            topics = list(self._topics.values())
        for topic in topics:
            topic.close()


class FakeClock(Clock):
    """Time moves only when a test says so. Also shows which deadlines threads are waiting for."""

    def __init__(self) -> None:
        self._now = 0
        self._parked: dict[int, tuple[threading.Condition, int]] = {}  # ticket -> what it waits for
        self._next_ticket = 0
        self._changed = threading.Condition()

    def now(self) -> int:
        with self._changed:
            return self._now

    def wait_until(self, condition: threading.Condition, deadline: int) -> None:
        with self._changed:
            if self._now >= deadline:
                return
            ticket = self._next_ticket
            self._next_ticket += 1
            self._parked[ticket] = (condition, deadline)
            self._changed.notify_all()
        condition.wait()
        with self._changed:
            self._parked.pop(ticket, None)
            self._changed.notify_all()

    def advance(self, ms: int) -> None:
        with self._changed:
            self._now += ms
            woken = {condition for condition, _ in self._parked.values()}
            self._parked.clear()
        for condition in woken:
            with condition:  # free only once the waiter is really waiting, so no wake-up is lost
                condition.notify_all()

    def await_parked(self, deadlines: list[int]) -> None:
        """Blocks until exactly these deadlines are being waited for."""
        with self._changed:
            assert self._changed.wait_for(lambda: sorted(d for _, d in self._parked.values()) == deadlines, timeout=10)

def raises(error: type[Exception], action: Callable[[], object]) -> bool:
    try:
        action()
    except error:
        return True
    return False


# Each group sees every message; members of one group share them.
clock = FakeClock()
broker = Broker(clock=clock)
orders = broker.topic("orders")
assert broker.topic("orders") is orders
assert orders.publish("before anyone listens") == 0
email = orders.subscribe("email", lease_ms=100)
stock = orders.subscribe("stock", lease_ms=100)
assert [orders.publish(p) for p in ("a", "b", "c")] == [1, 2, 3]
assert orders.subscribe("email") is email  # a second member joins the same group
a, b, c = email.poll(), email.poll(), email.poll()
assert a and b and c and [a.payload, b.payload, c.payload] == ["a", "b", "c"]
assert email.poll(timeout_ms=0) is None
assert stock.poll() == Delivery(1, "a", 1)

# Acks may arrive in any order; the committed offset moves over finished messages only.
assert email.committed() == 1
assert email.ack(b) and email.committed() == 1
assert email.ack(a) and email.committed() == 3
assert not email.ack(a)  # a repeated ack is harmless

# No ack before the lease ends: delivered again, and the first consumer's ack is now stale.
clock.advance(99)
assert email.poll(timeout_ms=0) is None
clock.advance(1)
c2 = email.poll()
assert c2 == Delivery(3, "c", 2)
assert not email.ack(c) and email.committed() == 3
assert email.nack(c2)
c3 = email.poll()
assert c3 == Delivery(3, "c", 3) and email.ack(c3) and email.committed() == 4
clock.advance(100)
late = stock.poll()
assert late == Delivery(1, "a", 2)
clock.advance(100)
assert stock.ack(late)  # late, but nobody else has the message yet, so it counts


# Blocking poll: woken by a message, by an expired lease, and by its own timeout.
def poll_in_thread(group: Group, timeout_ms: int) -> tuple[threading.Thread, list[Delivery | None]]:
    out: list[Delivery | None] = []
    thread = threading.Thread(target=lambda: out.append(group.poll(timeout_ms)))
    thread.start()
    return thread, out


clock = FakeClock()
jobs = Broker(clock=clock).topic("jobs")
workers = jobs.subscribe("workers", lease_ms=50)
poller, out = poll_in_thread(workers, FOREVER)
clock.await_parked([FOREVER])  # it is really waiting
jobs.publish("x")
poller.join()
assert out == [Delivery(0, "x", 1)]
poller, out = poll_in_thread(workers, FOREVER)
clock.await_parked([50])  # waiting for the lease, because the first consumer never acknowledged
clock.advance(50)
poller.join()
assert out == [Delivery(0, "x", 2)]
poller, out = poll_in_thread(workers, 20)
clock.await_parked([70])
clock.advance(20)
poller.join()
assert out == [None]

# A full topic refuses instead of dropping messages that a slow group still needs.
clock = FakeClock()
small = Broker(capacity=2, clock=clock).topic("small")
fast, slow = small.subscribe("fast"), small.subscribe("slow")
small.publish("1")
small.publish("2")
for _ in range(2):
    message = fast.poll()
    assert message and fast.ack(message)
assert raises(TopicFull, lambda: small.publish("3"))
message = slow.poll()
assert message and slow.ack(message)
assert small.publish("3") == 2

# After close, a poller waits until the last delivered message is settled.
small.close()
assert raises(Closed, lambda: small.publish("4"))
second, third = slow.poll(), slow.poll()
assert second and third and slow.ack(second)
poller, out = poll_in_thread(slow, 1000)
clock.await_parked([1000])
slow.nack(third)
poller.join()
assert out[0] == Delivery(2, "3", 2) and slow.ack(out[0])
assert raises(Closed, slow.poll)

# 4 publishers, 2 groups of 3 consumers. Time stands still, so no lease ends and nothing repeats.
events = Broker(clock=FakeClock()).topic("events")
received: dict[str, list[list[str]]] = {name: [[] for _ in range(3)] for name in ("audit", "search")}


def consume(group: Group, mine: list[str]) -> None:
    while True:
        try:
            delivery = group.poll()
        except Closed:
            return
        assert delivery
        mine.append(delivery.payload)
        assert group.ack(delivery)


def produce(first: int) -> None:
    for i in range(first, first + 100):
        events.publish(str(i))


consumers = [
    threading.Thread(target=consume, args=(events.subscribe(name), mine)) for name in received for mine in received[name]
]
producers = [threading.Thread(target=produce, args=(p * 100,)) for p in range(4)]
for t in consumers + producers:
    t.start()
for t in producers:
    t.join()
events.close()
for t in consumers:
    t.join()
for shares in received.values():
    assert sorted(int(p) for mine in shares for p in mine) == list(range(400))

assert Broker().topic("real clock").subscribe("g").poll(timeout_ms=1) is None
```

```cpp
#include <algorithm>
#include <cassert>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <deque>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <stdexcept>
#include <string>
#include <thread>
#include <utility>
#include <vector>

using Millis = std::int64_t;
constexpr Millis FOREVER = INT64_MAX;  // a deadline that never comes

class Clock {
public:
    virtual ~Clock() = default;
    virtual Millis now() = 0;
    // Waits, with `lock` held, for a notify or the deadline. May return early.
    virtual void waitUntil(std::condition_variable& condition, std::unique_lock<std::mutex>& lock, Millis deadline) = 0;
};

class SystemClock : public Clock {
public:
    Millis now() override {
        using namespace std::chrono;
        return duration_cast<milliseconds>(steady_clock::now().time_since_epoch()).count();
    }
    void waitUntil(std::condition_variable& condition, std::unique_lock<std::mutex>& lock, Millis deadline) override {
        if (deadline == FOREVER) condition.wait(lock);
        else condition.wait_until(lock, std::chrono::steady_clock::time_point(std::chrono::milliseconds(deadline)));
    }
};

struct Closed : std::runtime_error {
    Closed() : std::runtime_error("topic is closed") {}
};
struct TopicFull : std::runtime_error {
    TopicFull() : std::runtime_error("topic is full") {}
};

struct Delivery {
    std::int64_t offset;
    std::string payload;
    int attempt;  // 1 for the first delivery; also proves which delivery an ack belongs to
    bool operator==(const Delivery& o) const {
        return offset == o.offset && payload == o.payload && attempt == o.attempt;
    }
};

class Topic;

// One consumer group's position in a topic. All its state is guarded by the topic's lock.
class Group {
public:
    Group(Topic& topic, std::int64_t start, Millis leaseMs) : topic_(topic), leaseMs_(leaseMs), next_(start) {}

    // Returns nullopt on timeout. After close, drains the group and then throws Closed.
    std::optional<Delivery> poll(Millis timeoutMs = FOREVER);
    // False if this delivery was already acknowledged or has been replaced by a newer one.
    bool ack(const Delivery& delivery);
    // Processing failed: make the message available again now.
    bool nack(const Delivery& delivery);
    // Every offset below this one is finished for this group.
    std::int64_t committed();

private:
    friend class Topic;
    struct Lease {
        int attempt;
        Millis deadline;
    };
    // The methods below are called with the lock held.
    std::int64_t position() const { return leases_.empty() ? next_ : leases_.begin()->first; }
    std::optional<Delivery> take(Millis now);
    Lease* current(const Delivery& delivery) {
        auto it = leases_.find(delivery.offset);
        return it != leases_.end() && it->second.attempt == delivery.attempt ? &it->second : nullptr;
    }

    Topic& topic_;
    const Millis leaseMs_;
    std::int64_t next_;                     // the next offset nobody in this group has seen
    std::map<std::int64_t, Lease> leases_;  // delivered but not acknowledged, lowest offset first
};

class Topic {
public:
    Topic(std::size_t capacity, Clock& clock) : capacity_(capacity), clock_(clock) {}

    // Returns the offset. Throws TopicFull if the slowest group is `capacity` messages behind.
    std::int64_t publish(std::string payload) {
        std::int64_t offset;
        {
            std::lock_guard<std::mutex> lock(mutex_);
            if (closed_) throw Closed();
            if (log_.size() >= capacity_) throw TopicFull();
            offset = end();
            log_.push_back(std::move(payload));
            trim();  // with no groups, nobody will ever read it
        }
        changed_.notify_all();  // every group gets its own copy
        return offset;
    }

    // Joins the group, creating it at the end of the log if it is new.
    Group& subscribe(const std::string& name, Millis leaseMs = 30'000) {
        if (leaseMs < 1) throw std::invalid_argument("leaseMs must be positive");
        std::lock_guard<std::mutex> lock(mutex_);
        if (closed_) throw Closed();
        auto& group = groups_[name];
        if (!group) group = std::make_unique<Group>(*this, end(), leaseMs);
        return *group;
    }

    void close() {
        {
            std::lock_guard<std::mutex> lock(mutex_);
            closed_ = true;
        }
        changed_.notify_all();
    }

private:
    friend class Group;
    // The methods below are called with the lock held.
    std::int64_t end() const { return base_ + static_cast<std::int64_t>(log_.size()); }
    const std::string& payload(std::int64_t offset) const { return log_[static_cast<std::size_t>(offset - base_)]; }
    // Forgets messages that every group has finished.
    void trim() {
        std::int64_t keepFrom = end();
        for (auto& [name, group] : groups_) keepFrom = std::min(keepFrom, group->position());
        for (; base_ < keepFrom; ++base_) log_.pop_front();
    }

    const std::size_t capacity_;
    Clock& clock_;
    std::mutex mutex_;  // one lock for the log and every group
    std::condition_variable changed_;
    std::deque<std::string> log_;
    std::int64_t base_ = 0;  // offset of log_[0]
    std::map<std::string, std::unique_ptr<Group>> groups_;
    bool closed_ = false;
};

std::optional<Delivery> Group::poll(Millis timeoutMs) {
    std::unique_lock<std::mutex> lock(topic_.mutex_);
    Millis giveUp = timeoutMs == FOREVER ? FOREVER : topic_.clock_.now() + timeoutMs;
    while (true) {
        Millis now = topic_.clock_.now();
        if (auto delivery = take(now)) return delivery;
        if (topic_.closed_ && leases_.empty()) throw Closed();
        if (now >= giveUp) return std::nullopt;
        Millis wakeAt = giveUp;
        for (auto& [offset, lease] : leases_) wakeAt = std::min(wakeAt, lease.deadline);
        topic_.clock_.waitUntil(topic_.changed_, lock, wakeAt);
    }
}

bool Group::ack(const Delivery& delivery) {
    std::lock_guard<std::mutex> lock(topic_.mutex_);
    if (!current(delivery)) return false;
    leases_.erase(delivery.offset);
    topic_.trim();
    if (topic_.closed_) topic_.changed_.notify_all();  // pollers may be waiting for the group to drain
    return true;
}

bool Group::nack(const Delivery& delivery) {
    std::lock_guard<std::mutex> lock(topic_.mutex_);
    Lease* lease = current(delivery);
    if (!lease) return false;
    lease->deadline = topic_.clock_.now();
    topic_.changed_.notify_all();
    return true;
}

std::int64_t Group::committed() {
    std::lock_guard<std::mutex> lock(topic_.mutex_);
    return position();
}

std::optional<Delivery> Group::take(Millis now) {
    std::int64_t offset;
    int attempt = 1;
    auto expired = std::find_if(leases_.begin(), leases_.end(), [now](auto& entry) { return entry.second.deadline <= now; });
    if (expired != leases_.end()) {
        offset = expired->first;  // redeliver before handing out new messages
        attempt = expired->second.attempt + 1;
    } else if (next_ < topic_.end()) {
        offset = next_++;
    } else {
        return std::nullopt;
    }
    leases_[offset] = Lease{attempt, now + leaseMs_};
    return Delivery{offset, topic_.payload(offset), attempt};
}

// Topics and groups live as long as the broker. Join all consumers before destroying it.
class Broker {
public:
    explicit Broker(Clock& clock, std::size_t capacity = 10'000) : clock_(clock), capacity_(capacity) {
        if (capacity < 1) throw std::invalid_argument("capacity must be positive");
    }
    Topic& topic(const std::string& name) {
        std::lock_guard<std::mutex> lock(mutex_);
        auto& topic = topics_[name];
        if (!topic) topic = std::make_unique<Topic>(capacity_, clock_);
        return *topic;
    }
    void close() {
        std::lock_guard<std::mutex> lock(mutex_);
        for (auto& [name, topic] : topics_) topic->close();
    }

private:
    Clock& clock_;
    const std::size_t capacity_;
    std::mutex mutex_;
    std::map<std::string, std::unique_ptr<Topic>> topics_;
};

// Time moves only when a test says so. Also shows which deadlines threads are waiting for.
class FakeClock : public Clock {
public:
    Millis now() override {
        std::lock_guard<std::mutex> guard(mutex_);
        return now_;
    }
    void waitUntil(std::condition_variable& condition, std::unique_lock<std::mutex>& lock, Millis deadline) override {
        int ticket;
        {
            std::lock_guard<std::mutex> guard(mutex_);
            if (now_ >= deadline) return;
            ticket = nextTicket_++;
            parked_[ticket] = {&condition, lock.mutex(), deadline};
        }
        changed_.notify_all();
        condition.wait(lock);
        {
            std::lock_guard<std::mutex> guard(mutex_);
            parked_.erase(ticket);
        }
        changed_.notify_all();
    }
    void advance(Millis ms) {
        std::map<int, Parked> woken;
        {
            std::lock_guard<std::mutex> guard(mutex_);
            now_ += ms;
            woken.swap(parked_);
        }
        for (auto& [ticket, waiter] : woken) {
            std::lock_guard<std::mutex> guard(*waiter.mutex);  // free only once the waiter is really waiting
            waiter.condition->notify_all();
        }
    }
    // Blocks until exactly these deadlines are being waited for.
    void awaitParked(const std::vector<Millis>& deadlines) {
        std::unique_lock<std::mutex> guard(mutex_);
        bool reached = changed_.wait_for(guard, std::chrono::seconds(10), [&] {
            std::vector<Millis> current;
            for (auto& [ticket, waiter] : parked_) current.push_back(waiter.deadline);
            std::sort(current.begin(), current.end());
            return current == deadlines;
        });
        assert(reached);
    }

private:
    struct Parked {
        std::condition_variable* condition;
        std::mutex* mutex;
        Millis deadline;
    };
    std::mutex mutex_;
    std::condition_variable changed_;
    Millis now_ = 0;
    std::map<int, Parked> parked_;  // ticket -> what it waits for
    int nextTicket_ = 0;
};

template <typename Error, typename F>
bool throws(F action) {
    try {
        action();
    } catch (const Error&) {
        return true;
    }
    return false;
}

int main() {
    // Each group sees every message; members of one group share them.
    {
        FakeClock clock;
        Broker broker(clock);
        Topic& orders = broker.topic("orders");
        assert(&broker.topic("orders") == &orders);
        assert(orders.publish("before anyone listens") == 0);
        Group& email = orders.subscribe("email", 100);
        Group& stock = orders.subscribe("stock", 100);
        assert(orders.publish("a") == 1);
        assert(orders.publish("b") == 2);
        assert(orders.publish("c") == 3);
        assert(&orders.subscribe("email") == &email);  // a second member joins the same group
        Delivery a = *email.poll(), b = *email.poll(), c = *email.poll();
        assert(a.payload == "a" && b.payload == "b" && c.payload == "c");
        assert(!email.poll(0));
        assert(stock.poll() == (Delivery{1, "a", 1}));

        // Acks may arrive in any order; the committed offset moves over finished messages only.
        assert(email.committed() == 1);
        assert(email.ack(b) && email.committed() == 1);
        assert(email.ack(a) && email.committed() == 3);
        assert(!email.ack(a));  // a repeated ack is harmless

        // No ack before the lease ends: delivered again, and the first consumer's ack is now stale.
        clock.advance(99);
        assert(!email.poll(0));
        clock.advance(1);
        Delivery c2 = *email.poll();
        assert(c2 == (Delivery{3, "c", 2}));
        assert(!email.ack(c) && email.committed() == 3);
        assert(email.nack(c2));
        Delivery c3 = *email.poll();
        assert(c3 == (Delivery{3, "c", 3}) && email.ack(c3) && email.committed() == 4);
        clock.advance(100);
        Delivery late = *stock.poll();
        assert(late == (Delivery{1, "a", 2}));
        clock.advance(100);
        assert(stock.ack(late));  // late, but nobody else has the message yet, so it counts
    }

    // Blocking poll: woken by a message, by an expired lease, and by its own timeout.
    {
        FakeClock clock;
        Broker broker(clock);
        Topic& jobs = broker.topic("jobs");
        Group& workers = jobs.subscribe("workers", 50);
        std::optional<Delivery> out;
        std::thread poller([&] { out = workers.poll(); });
        clock.awaitParked({FOREVER});  // it is really waiting
        jobs.publish("x");
        poller.join();
        assert(out == (Delivery{0, "x", 1}));
        poller = std::thread([&] { out = workers.poll(); });
        clock.awaitParked({50});  // waiting for the lease, because the first consumer never acknowledged
        clock.advance(50);
        poller.join();
        assert(out == (Delivery{0, "x", 2}));
        poller = std::thread([&] { out = workers.poll(20); });
        clock.awaitParked({70});
        clock.advance(20);
        poller.join();
        assert(!out);
    }

    // A full topic refuses instead of dropping messages that a slow group still needs.
    {
        FakeClock clock;
        Broker broker(clock, 2);
        Topic& small = broker.topic("small");
        Group& fast = small.subscribe("fast");
        Group& slow = small.subscribe("slow");
        small.publish("1");
        small.publish("2");
        for (int i = 0; i < 2; ++i) assert(fast.ack(*fast.poll()));
        assert(throws<TopicFull>([&] { small.publish("3"); }));
        assert(slow.ack(*slow.poll()));
        assert(small.publish("3") == 2);

        // After close, a poller waits until the last delivered message is settled.
        small.close();
        assert(throws<Closed>([&] { small.publish("4"); }));
        Delivery second = *slow.poll(), third = *slow.poll();
        assert(slow.ack(second));
        std::optional<Delivery> out;
        std::thread poller([&] { out = slow.poll(1000); });
        clock.awaitParked({1000});
        assert(slow.nack(third));
        poller.join();
        assert(out == (Delivery{2, "3", 2}) && slow.ack(*out));
        assert(throws<Closed>([&] { slow.poll(); }));
    }

    // 4 publishers, 2 groups of 3 consumers. Time stands still, so no lease ends and nothing repeats.
    {
        FakeClock clock;
        Broker broker(clock);
        Topic& events = broker.topic("events");
        std::vector<std::vector<int>> received(6);  // 0-2 are "audit", 3-5 are "search"
        std::vector<std::thread> consumers, producers;
        for (int i = 0; i < 6; ++i)
            consumers.emplace_back([&group = events.subscribe(i < 3 ? "audit" : "search"), &mine = received[i]] {
                try {
                    while (true) {
                        Delivery delivery = group.poll().value();
                        mine.push_back(std::stoi(delivery.payload));
                        assert(group.ack(delivery));
                    }
                } catch (const Closed&) {
                }
            });
        for (int p = 0; p < 4; ++p)
            producers.emplace_back([&events, p] {
                for (int i = 0; i < 100; ++i) events.publish(std::to_string(p * 100 + i));
            });
        for (auto& t : producers) t.join();
        broker.close();
        for (auto& t : consumers) t.join();
        for (int first : {0, 3}) {
            std::vector<int> all;
            for (int i = first; i < first + 3; ++i) all.insert(all.end(), received[i].begin(), received[i].end());
            std::sort(all.begin(), all.end());
            assert(all.size() == 400);
            for (int i = 0; i < 400; ++i) assert(all[i] == i);
        }
    }

    SystemClock realClock;
    Broker real(realClock);
    assert(!real.topic("real clock").subscribe("g").poll(1));
}
```

## Concurrency considerations

- **`poll` sleeps until the first of three events:** a new message, its own timeout, or the earliest lease ending. If it forgot the third, a crashed consumer's message could wait for ever while others sleep.
- **It checks again after every wake-up.** All groups share one condition, so many wake-ups are for somebody else.
- **`notify_all`, not `notify`.** One message is work for every group. A single wake-up could go to a consumer whose group has nothing to do.
- **One lock per topic** guards the log and all its groups, because trimming needs every group's position. Payloads are processed outside it.
- **A busy topic wakes many threads.** With hundreds of consumers, give each group its own condition on the same lock.
- **Closing drains.** `poll` raises `Closed` only when the group has nothing new and nothing leased, so a message whose consumer dies during shutdown is still delivered again.
- **Choose the lease well.** Too short repeats work that is still running. Too long delays recovery. Long jobs should extend their lease.

`poll` and `ack` look at every lease in the group. That is fine for hundreds in progress. For more, keep a heap of deadlines.

## Likely extensions

| Request | How the design takes it |
|---|---|
| Dead-letter topic | When `attempt` passes a limit, publish the message to another topic and drop the lease. Without this, one bad message blocks trimming and the topic fills up |
| Delay before a retry | `nack` sets the deadline to now plus a growing delay |
| Order per customer | Split the topic into partitions by key, with one consumer per partition at a time |
| Read old messages again | Keep messages for a set time instead of trimming, and add `seek(offset)` |
| Long jobs | `extend(delivery)` moves the deadline if the attempt is still current |
| Publisher waits instead of failing | A blocking `publish` that waits for `trim`, with a timeout |
| Survive a restart | Append the log and the acknowledgements to disk before replying |
| Exactly-once effects | The consumer stores the topic, group and offset in the same transaction as its result, and skips ones it has seen |

## What a senior candidate says

> "I promise at-least-once and make consumers idempotent. Exactly-once *delivery* is not something a queue can promise alone, because the crash can come between doing the work and saying so."

## Rubric

- Clarifies groups, start position, ordering and what happens when a topic is full
- Stores one log with a position per group
- States at-least-once with its conditions, and shows how a duplicate happens
- Redelivers after a lease ends and rejects a stale acknowledgement
- Blocks without busy waiting and also wakes for expiring leases
- Computes the committed offset correctly when acknowledgements arrive out of order
- Bounds memory without silently breaking the guarantee
- Tests time-based behaviour with a controlled clock

## Sources

- [Amazon SQS: visibility timeout](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-visibility-timeout.html)
- [Redis: streaming with consumer groups](https://redis.io/docs/latest/develop/use-cases/streaming/)
- [Apache Kafka: KIP-932, share groups](https://cwiki.apache.org/confluence/spaces/KAFKA/pages/255070434/KIP-932+Queues+for+Kafka)
- [Confluent: Kafka message delivery guarantees](https://docs.confluent.io/kafka/design/delivery-semantics.html)
- [Python: threading, condition objects](https://docs.python.org/3/library/threading.html)
