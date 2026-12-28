# Concurrency: locks, conditions, thread pools

Concurrency bugs come from shared mutable state. Before choosing a lock, try to remove the sharing: give each thread its own data, pass immutable messages, or let one thread own the state and receive work through a queue. Lock what remains.

| Tool | Use it for |
|---|---|
| Mutex | A rule that spans several reads and writes |
| Condition variable | Waiting until something about protected state becomes true |
| Semaphore | Allowing at most N at once, such as 10 calls to a partner |
| Atomic | One independent counter or flag |
| Read-write lock | Many long reads and rare writes, and only after measuring |
| Blocking queue | Handing work between threads, with backpressure |
| Thread pool | Many short tasks on a bounded number of threads |

## Locks: protect the rule, not the variable

"Never sell more seats than exist" spans a check and an update. Both must happen under the same lock. If two threads check first and lock later, each sees one seat left and both sell it.

```python
import threading


class SeatInventory:
    def __init__(self, seats: int) -> None:
        self._lock = threading.Lock()
        self._left = seats
        self._holders: dict[str, int] = {}

    def reserve(self, user: str, count: int) -> bool:
        if count <= 0:
            raise ValueError("count must be positive")
        with self._lock:  # check and update are one step
            if count > self._left:
                return False
            self._left -= count
            self._holders[user] = self._holders.get(user, 0) + count
            return True

    def snapshot(self) -> tuple[int, dict[str, int]]:
        with self._lock:
            return self._left, dict(self._holders)  # a copy, never the live dict


inventory = SeatInventory(10)
start = threading.Barrier(40)
results = [False] * 40


def buyer(index: int) -> None:
    start.wait()  # release all threads together
    results[index] = inventory.reserve(f"u{index}", 1)


threads = [threading.Thread(target=buyer, args=(i,)) for i in range(40)]
for t in threads:
    t.start()
for t in threads:
    t.join()

left, holders = inventory.snapshot()
assert sum(results) == 10
assert left == 0 and sum(holders.values()) == 10
```

```cpp
#include <atomic>
#include <cassert>
#include <mutex>
#include <stdexcept>
#include <string>
#include <thread>
#include <unordered_map>
#include <utility>
#include <vector>

class SeatInventory {
public:
    explicit SeatInventory(int seats) : left_(seats) {}

    bool reserve(const std::string& user, int count) {
        if (count <= 0) throw std::invalid_argument("count must be positive");
        std::lock_guard<std::mutex> lock(mutex_);  // check and update are one step
        if (count > left_) return false;
        left_ -= count;
        holders_[user] += count;
        return true;
    }
    std::pair<int, std::unordered_map<std::string, int>> snapshot() const {
        std::lock_guard<std::mutex> lock(mutex_);
        return {left_, holders_};  // a copy, never a reference
    }

private:
    mutable std::mutex mutex_;
    int left_;
    std::unordered_map<std::string, int> holders_;
};

int main() {
    SeatInventory inventory(10);
    std::atomic<bool> go{false};
    std::atomic<int> sold{0};
    std::vector<std::thread> threads;
    for (int i = 0; i < 40; ++i)
        threads.emplace_back([&, i] {
            while (!go) std::this_thread::yield();  // release all threads together
            if (inventory.reserve("u" + std::to_string(i), 1)) ++sold;
        });
    go = true;
    for (auto& t : threads) t.join();

    auto [left, holders] = inventory.snapshot();
    int held = 0;
    for (auto& [user, count] : holders) held += count;
    assert(sold == 10);
    assert(left == 0 && held == 10);
}
```

Habits to show:

- Always use `with lock` or `std::lock_guard`, so an exception releases the lock.
- Keep the locked section short. Never do network calls or run callbacks inside it.
- Every access to the protected data takes the lock, *including reads*. In C++, one unlocked read alongside a write is a data race, which is undefined behaviour.
- `threading.Lock` and `std::mutex` are not reentrant. Locking one twice in the same thread blocks forever in Python and is undefined behaviour in C++.

An in-process lock protects one process. With ten servers, the database must enforce the rule.

## What Python's GIL does and does not protect

In the default CPython build, the global interpreter lock lets one thread at a time run Python code.

| It does | It does not |
|---|---|
| Keep the interpreter's own data from being corrupted | Make your multi-step logic atomic |
| Make single operations such as `list.append(x)` or `d[k] = v` appear atomic in CPython | Protect `count += 1`, or `if k not in d: d[k] = v` |
| Get released while a thread waits for I/O | Let pure Python code use several cores |

Consequences:

- Threads help with waiting (HTTP calls, disk, database). For CPU-heavy Python, use processes, or native libraries that release the GIL.
- A racy `count += 1` may pass every test you write, because a switch must land between its steps. Passing tests do not make it correct.
- Free-threaded builds, available since 3.13 and officially supported but still optional in 3.14, can run without the GIL. Built-in containers there use internal locks, but compound operations are as unsafe as ever.

Use a lock whenever a rule covers more than one operation, and the code is right on every build.

## Avoiding deadlock

Deadlock needs four things at once: exclusive locks, holding one while waiting for another, no way to take a lock back, and a cycle of waiting. Break any one. Breaking the cycle is usually easiest.

Transferring A to B while someone else transfers B to A is the standard example. Fix it with one global lock order, here by account ID. In C++17, `std::scoped_lock` takes several mutexes with built-in deadlock avoidance.

```python
import threading


class Account:
    def __init__(self, account_id: int, balance: int) -> None:
        self.id = account_id
        self.balance = balance
        self.lock = threading.Lock()


def transfer(source: Account, target: Account, amount: int) -> bool:
    if amount <= 0:
        raise ValueError("amount must be positive")
    if source is target:
        raise ValueError("accounts must differ")  # would lock the same lock twice
    first, second = sorted((source, target), key=lambda a: a.id)
    with first.lock, second.lock:  # every thread locks the lower ID first
        if source.balance < amount:
            return False
        source.balance -= amount
        target.balance += amount
        return True


a, b = Account(1, 1000), Account(2, 1000)


def shuffle(source: Account, target: Account) -> None:
    for _ in range(500):
        transfer(source, target, 3)


threads = [threading.Thread(target=shuffle, args=pair, daemon=True) for pair in [(a, b), (b, a)] * 4]
for t in threads:
    t.start()
for t in threads:
    t.join(timeout=10)
assert not any(t.is_alive() for t in threads), "deadlock"
assert a.balance + b.balance == 2000
assert a.balance >= 0 and b.balance >= 0
```

```cpp
#include <cassert>
#include <mutex>
#include <stdexcept>
#include <thread>
#include <vector>

struct Account {
    explicit Account(long long balance) : balance(balance) {}
    std::mutex mutex;
    long long balance;
};

bool transfer(Account& source, Account& target, long long amount) {
    if (amount <= 0) throw std::invalid_argument("amount must be positive");
    if (&source == &target) throw std::invalid_argument("accounts must differ");  // same mutex twice
    std::scoped_lock lock(source.mutex, target.mutex);  // acquires both without deadlock
    if (source.balance < amount) return false;
    source.balance -= amount;
    target.balance += amount;
    return true;
}

int main() {
    Account a(1000), b(1000);
    auto shuffle = [](Account& source, Account& target) {
        for (int i = 0; i < 500; ++i) transfer(source, target, 3);
    };
    std::vector<std::thread> threads;
    for (int i = 0; i < 4; ++i) {
        threads.emplace_back([&] { shuffle(a, b); });
        threads.emplace_back([&] { shuffle(b, a); });
    }
    for (auto& t : threads) t.join();
    assert(a.balance + b.balance == 2000);
    assert(a.balance >= 0 && b.balance >= 0);
}
```

Other defences: hold only one lock at a time; copy data, unlock, then call out; use a timeout and back off, though two threads can then retry in step (livelock), so add randomness.

## Condition variables and a bounded blocking queue

A condition variable lets a thread sleep until protected state changes. Three rules prevent almost every bug:

1. Wait in a loop, or use the predicate form. Wake-ups can be spurious, and another thread may act first.
2. Change the state while holding the mutex.
3. Decide how waiting ends at shutdown, and wake *everyone* then.

The bound matters. An unbounded queue turns a slow consumer into an out-of-memory crash; a full queue makes producers wait, which is backpressure.

```python
import threading
from collections import deque


class Closed(Exception):
    pass


class BoundedQueue[T]:
    def __init__(self, capacity: int) -> None:
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        self._capacity = capacity
        self._items: deque[T] = deque()
        self._closed = False
        lock = threading.Lock()
        self._not_full = threading.Condition(lock)  # both conditions share one lock
        self._not_empty = threading.Condition(lock)

    def put(self, item: T) -> None:
        with self._not_full:
            self._not_full.wait_for(lambda: self._closed or len(self._items) < self._capacity)
            if self._closed:
                raise Closed
            self._items.append(item)
            self._not_empty.notify()

    def get(self) -> T:
        """Blocks for an item. After close, drains what is left and then raises Closed."""
        with self._not_empty:
            self._not_empty.wait_for(lambda: self._closed or self._items)
            if not self._items:
                raise Closed
            item = self._items.popleft()
            self._not_full.notify()
            return item

    def close(self) -> None:
        with self._not_full:
            self._closed = True
            self._not_full.notify_all()
            self._not_empty.notify_all()


queue: BoundedQueue[int] = BoundedQueue(capacity=3)
received: list[list[int]] = [[] for _ in range(3)]


def consume(out: list[int]) -> None:
    while True:
        try:
            out.append(queue.get())
        except Closed:
            return


def produce(first: int) -> None:
    for value in range(first, first + 100):
        queue.put(value)


consumers = [threading.Thread(target=consume, args=(out,)) for out in received]
producers = [threading.Thread(target=produce, args=(i * 100,)) for i in range(4)]
for t in consumers + producers:
    t.start()
for t in producers:
    t.join()
queue.close()
for t in consumers:
    t.join()

assert sorted(value for out in received for value in out) == list(range(400))
try:
    queue.put(1)
    raise AssertionError("expected Closed")
except Closed:
    pass
```

```cpp
#include <algorithm>
#include <cassert>
#include <condition_variable>
#include <deque>
#include <mutex>
#include <optional>
#include <stdexcept>
#include <thread>
#include <utility>
#include <vector>

template <typename T>
class BoundedQueue {
public:
    explicit BoundedQueue(std::size_t capacity) : capacity_(capacity) {
        if (capacity == 0) throw std::invalid_argument("capacity must be at least 1");
    }

    // Returns false if the queue has been closed.
    bool put(T item) {
        std::unique_lock<std::mutex> lock(mutex_);
        notFull_.wait(lock, [&] { return closed_ || items_.size() < capacity_; });
        if (closed_) return false;
        items_.push_back(std::move(item));
        lock.unlock();
        notEmpty_.notify_one();
        return true;
    }

    // Blocks for an item. After close, drains what is left and then returns nullopt.
    std::optional<T> get() {
        std::unique_lock<std::mutex> lock(mutex_);
        notEmpty_.wait(lock, [&] { return closed_ || !items_.empty(); });
        if (items_.empty()) return std::nullopt;
        T item = std::move(items_.front());
        items_.pop_front();
        lock.unlock();
        notFull_.notify_one();
        return item;
    }

    void close() {
        {
            std::lock_guard<std::mutex> lock(mutex_);
            closed_ = true;
        }
        notFull_.notify_all();
        notEmpty_.notify_all();
    }

private:
    const std::size_t capacity_;
    std::mutex mutex_;
    std::condition_variable notFull_, notEmpty_;
    std::deque<T> items_;
    bool closed_ = false;
};

int main() {
    BoundedQueue<int> queue(3);
    std::vector<std::vector<int>> received(3);
    std::vector<std::thread> consumers, producers;
    for (auto& out : received)
        consumers.emplace_back([&queue, &out] {
            while (auto item = queue.get()) out.push_back(*item);
        });
    for (int p = 0; p < 4; ++p)
        producers.emplace_back([&queue, p] {
            for (int i = 0; i < 100; ++i) queue.put(p * 100 + i);
        });
    for (auto& t : producers) t.join();
    queue.close();
    for (auto& t : consumers) t.join();

    std::vector<int> all;
    for (auto& out : received) all.insert(all.end(), out.begin(), out.end());
    std::sort(all.begin(), all.end());
    assert(all.size() == 400);
    for (int i = 0; i < 400; ++i) assert(all[i] == i);
    assert(!queue.put(1));
}
```

Why two conditions? With one, `notify` might wake another producer when only a consumer can proceed, and that wake-up is lost. One condition works if you always `notify_all`, at the cost of waking threads for nothing.

In production Python use `queue.Queue(maxsize=...)`. Write your own only when asked.

## A small thread pool

A pool is a queue plus workers. The design points are bounded work, results and *errors* returned to the caller, and a shutdown that finishes accepted tasks.

```python
import threading
from collections import deque
from collections.abc import Callable
from concurrent.futures import Future
from typing import Any


class ThreadPool:
    def __init__(self, workers: int, max_pending: int) -> None:
        if workers < 1 or max_pending < 1:
            raise ValueError("workers and max_pending must be at least 1")
        self._max_pending = max_pending
        self._tasks: deque[tuple[Future, Callable[[], Any]]] = deque()
        self._stopping = False
        lock = threading.Lock()
        self._has_work = threading.Condition(lock)
        self._has_room = threading.Condition(lock)
        self._threads = [threading.Thread(target=self._work) for _ in range(workers)]
        for thread in self._threads:
            thread.start()

    def submit(self, task: Callable[[], Any]) -> Future:
        """Blocks while the queue is full. Do not call from inside a task."""
        future: Future = Future()
        with self._has_room:
            self._has_room.wait_for(lambda: self._stopping or len(self._tasks) < self._max_pending)
            if self._stopping:
                raise RuntimeError("pool is shut down")
            self._tasks.append((future, task))
            self._has_work.notify()
        return future

    def _work(self) -> None:
        while True:
            with self._has_work:
                self._has_work.wait_for(lambda: self._stopping or self._tasks)
                if not self._tasks:
                    return  # stopping, and nothing left to do
                future, task = self._tasks.popleft()
                self._has_room.notify()
            if not future.set_running_or_notify_cancel():
                continue  # cancelled before it started
            try:
                result = task()  # the lock is not held here
            except BaseException as error:
                future.set_exception(error)
            else:
                future.set_result(result)

    def shutdown(self) -> None:
        """Runs accepted tasks, then stops. Do not call from inside a task."""
        with self._has_work:
            self._stopping = True
            self._has_work.notify_all()
            self._has_room.notify_all()
        for thread in self._threads:
            thread.join()


def charge_fails() -> None:
    raise ConnectionError("bank timeout")


pool = ThreadPool(workers=3, max_pending=4)
squares = [pool.submit(lambda n=n: n * n) for n in range(20)]
failed = pool.submit(charge_fails)
assert [f.result(timeout=5) for f in squares] == [n * n for n in range(20)]
assert isinstance(failed.exception(timeout=5), ConnectionError)
assert pool.submit(lambda: "still alive").result(timeout=5) == "still alive"

last = pool.submit(lambda: "drained")
pool.shutdown()
assert last.result(timeout=0) == "drained"
try:
    pool.submit(lambda: None)
    raise AssertionError("expected a failure")
except RuntimeError as error:
    assert "shut down" in str(error)
```

```cpp
#include <cassert>
#include <condition_variable>
#include <deque>
#include <functional>
#include <future>
#include <memory>
#include <mutex>
#include <stdexcept>
#include <string>
#include <thread>
#include <type_traits>
#include <utility>
#include <vector>

class ThreadPool {
public:
    ThreadPool(int workers, std::size_t maxPending) : maxPending_(maxPending) {
        if (workers < 1 || maxPending < 1) throw std::invalid_argument("workers and maxPending must be at least 1");
        for (int i = 0; i < workers; ++i) threads_.emplace_back([this] { work(); });
    }
    ~ThreadPool() { shutdown(); }
    ThreadPool(const ThreadPool&) = delete;
    ThreadPool& operator=(const ThreadPool&) = delete;

    // Blocks while the queue is full. Do not call from inside a task.
    template <typename F>
    auto submit(F task) -> std::future<std::invoke_result_t<F&>> {
        // std::function needs a copyable target, so the move-only packaged_task is shared.
        auto job = std::make_shared<std::packaged_task<std::invoke_result_t<F&>()>>(std::move(task));
        auto future = job->get_future();
        {
            std::unique_lock<std::mutex> lock(mutex_);
            hasRoom_.wait(lock, [&] { return stopping_ || tasks_.size() < maxPending_; });
            if (stopping_) throw std::runtime_error("pool is shut down");
            tasks_.push_back([job] { (*job)(); });
        }
        hasWork_.notify_one();
        return future;
    }

    // Runs accepted tasks, then stops. Call from the owning thread only.
    void shutdown() {
        {
            std::lock_guard<std::mutex> lock(mutex_);
            stopping_ = true;
        }
        hasWork_.notify_all();
        hasRoom_.notify_all();
        for (auto& thread : threads_)
            if (thread.joinable()) thread.join();
    }

private:
    void work() {
        while (true) {
            std::function<void()> task;
            {
                std::unique_lock<std::mutex> lock(mutex_);
                hasWork_.wait(lock, [&] { return stopping_ || !tasks_.empty(); });
                if (tasks_.empty()) return;  // stopping, and nothing left to do
                task = std::move(tasks_.front());
                tasks_.pop_front();
            }
            hasRoom_.notify_one();
            task();  // the lock is not held; packaged_task stores any exception
        }
    }

    const std::size_t maxPending_;
    std::mutex mutex_;
    std::condition_variable hasWork_, hasRoom_;
    std::deque<std::function<void()>> tasks_;
    bool stopping_ = false;
    std::vector<std::thread> threads_;  // last, so everything above exists before threads start
};

int main() {
    ThreadPool pool(3, 4);
    std::vector<std::future<int>> squares;
    for (int n = 0; n < 20; ++n) squares.push_back(pool.submit([n] { return n * n; }));
    auto failed = pool.submit([]() -> int { throw std::runtime_error("bank timeout"); });

    for (int n = 0; n < 20; ++n) assert(squares[n].get() == n * n);
    std::string message;
    try {
        failed.get();
    } catch (const std::runtime_error& error) {
        message = error.what();
    }
    assert(message == "bank timeout");

    auto last = pool.submit([] { return std::string("drained"); });
    pool.shutdown();
    assert(last.get() == "drained");
    bool rejected = false;
    try {
        pool.submit([] {});
    } catch (const std::runtime_error&) {
        rejected = true;
    }
    assert(rejected);
}
```

**Pool deadlock.** If every worker runs a task that waits for another task in the same pool, nothing can run. The same happens if tasks submit to a full queue. Use separate pools, or chain work instead of waiting.

**Pool size.** For CPU work, start near the core count. For work that mostly waits, a common starting formula is cores x (1 + wait time / compute time). With 8 cores, 90 ms waiting and 10 ms computing, that is 8 x (1 + 9) = 80. For pure Python under the GIL, treat it as 1 core, not 8. Then cap it at what the database or partner accepts, and measure.

**When full,** choose deliberately: block the caller, reject at once, or drop. A request handler should usually reject quickly.

## What a senior candidate says

> "One lock around the inventory is correct and simple, and holds for microseconds. I would only move to a lock per show if profiling showed contention, because then I also need a lock order."

## Common mistakes

- Locking writes but not reads.
- Using `if` instead of a predicate or loop around `wait`.
- Holding a lock during I/O or while calling listeners.
- Checking `queue.empty()` and then calling `get()`: another thread can take the item in between.
- Swallowing task exceptions so failures vanish.
- Daemon threads for work that must finish; Python stops them abruptly at exit.
- Testing concurrency only with sleeps. Start threads together, repeat, and assert the invariant. Run C++ under ThreadSanitizer.

## Rubric

- States the invariant and guards its check and update with one lock
- Keeps critical sections short and free of I/O and callbacks
- Prevents deadlock with a consistent order or `scoped_lock`
- Waits with a predicate and explains why
- Bounds the queue and says what happens when it is full
- Shuts down cleanly, draining or rejecting work deliberately
- Returns task failures to the caller
- States accurately what the GIL protects and what it does not

## Sources

- [Python: threading](https://docs.python.org/3/library/threading.html)
- [Python FAQ: what kinds of global value mutation are thread-safe](https://docs.python.org/3/faq/library.html)
- [Python: free-threading guide](https://docs.python.org/3/howto/free-threading-python.html)
- [cppreference: condition_variable](https://en.cppreference.com/w/cpp/thread/condition_variable)
- [cppreference: scoped_lock](https://en.cppreference.com/w/cpp/thread/scoped_lock)
- [Modernes C++: Core Guidelines on sharing data between threads](https://www.modernescpp.com/index.php/c-core-guidelines-sharing-data-between-threads/)
