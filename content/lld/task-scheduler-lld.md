# Concurrent task scheduler

Run a task now, after a delay, or repeatedly, on a fixed number of threads. The core is one question: how does a thread sleep until the *next* task, when an earlier one may arrive at any moment?

## Requirements

| Question | Answer assumed here |
|---|---|
| Which kinds of task? | Immediate, delayed, and recurring |
| How exact is the timing? | Never early. Late when every worker is busy |
| What does "every 100 ms" mean? | Planned times 100, 200, 300. They do not drift with the length of the task |
| May a recurring task overlap itself? | No. If a run is late, the missed ones are skipped |
| What does cancel do? | Prevents future runs. It never interrupts a running task |
| What if a task fails? | It is reported. A recurring task continues |
| What happens at shutdown? | Running tasks finish. The caller chooses whether delayed ones still run |
| Out of scope | Surviving a restart, several machines, priorities, cron syntax |

## Entities and relationships

```mermaid
classDiagram
  class Scheduler {
    -heap
    -workers
    -stopping
    -changed
    +schedule(task, delay) Job
    +scheduleEvery(task, period) Job
    +cancel(job) bool
    +shutdown(runPending)
  }
  class Job {
    task
    due
    period
    state
  }
  class State {
    <<enumeration>>
    PENDING
    RUNNING
    DONE
    CANCELLED
  }
  class Clock {
    <<interface>>
    +now() int
    +waitUntil(condition, deadline)
  }
  Scheduler "1" *-- "many" Worker
  Scheduler "1" o-- "many" Job : ordered by due time
  Scheduler --> Clock
  Job --> State
  Clock <|.. SystemClock
  Clock <|.. FakeClock
```

## Key design decisions

| Decision | Alternative | Why this one |
|---|---|---|
| Workers wait on the heap themselves | A dispatcher thread feeding a second queue | One lock, one queue, one thing to shut down |
| Sleep until the earliest due time | Wake every few milliseconds to look | No wasted CPU, and no delay up to the polling interval |
| A heap ordered by time, then by arrival | A sorted list | Adding and removing are O(log n). Equal times run in the order they were added |
| Cancel marks the job, and its entry is skipped later | Search the heap and remove it | Cancel is O(1). The entry uses memory until its time comes |
| Plan from the previous *planned* time | From the time the run finished | The schedule does not drift. Use the other for "pause 1 minute between runs" |
| Reschedule after the run finishes | Before it starts | A job can never overlap itself |
| A failing recurring task continues | Stop it, as Java's `ScheduledThreadPoolExecutor` does | One network error should not end a clean-up job silently. It must be reported, though |
| The clock also does the waiting | Only `now()` is injected | Tests control time and can see what each worker is waiting for |

**Next planned time.** If a job was due at 200 with period 100 and ends at 450, it is 250 late. Round 250 / 100 up to 3 periods, so the next run is at 500. The runs at 300 and 400 are skipped.

## Solution

```python
import heapq
import queue
import sys
import threading
import time
from abc import ABC, abstractmethod
from collections.abc import Callable
from enum import Enum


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

class State(Enum):
    PENDING = "pending"
    RUNNING = "running"
    DONE = "done"
    CANCELLED = "cancelled"


class Job:
    """Returned to the caller as a handle. The scheduler's lock guards every field."""

    def __init__(self, task: Callable[[], None], due: int, period: int) -> None:
        self.task = task
        self.due = due
        self.period = period  # 0 for a one-off task
        self.state = State.PENDING


def report_to_stderr(error: Exception) -> None:
    print(f"task failed: {error!r}", file=sys.stderr)


class Scheduler:
    """Workers wait on one condition variable for the earliest job in a heap."""

    def __init__(
        self, workers: int, clock: Clock | None = None, on_error: Callable[[Exception], None] = report_to_stderr
    ) -> None:
        if workers < 1:
            raise ValueError("workers must be at least 1")
        self._clock = clock or SystemClock()
        self._on_error = on_error  # must not throw
        self._heap: list[tuple[int, int, Job]] = []  # (due, sequence, job): ties run in order of arrival
        self._sequence = 0
        self._stopping = False
        self._changed = threading.Condition()
        self._threads = [threading.Thread(target=self._work, name=f"scheduler-{i}") for i in range(workers)]
        for thread in self._threads:
            thread.start()

    def schedule(self, task: Callable[[], None], delay_ms: int = 0) -> Job:
        """Runs once, as soon as possible after the delay."""
        if delay_ms < 0:
            raise ValueError("delay_ms must not be negative")
        return self._add(task, delay_ms, 0)

    def schedule_every(self, task: Callable[[], None], period_ms: int) -> Job:
        """Runs at start + period, start + 2 x period, ... Never overlaps itself; missed runs are skipped."""
        if period_ms < 1:
            raise ValueError("period_ms must be positive")
        return self._add(task, period_ms, period_ms)

    def cancel(self, job: Job) -> bool:
        """True if this call prevented a future run. Never interrupts a run in progress."""
        with self._changed:
            if job.state in (State.DONE, State.CANCELLED) or (job.state is State.RUNNING and job.period == 0):
                return False
            job.state = State.CANCELLED  # its heap entry is skipped later
            if self._stopping:
                self._changed.notify_all()  # it may have been the last thing workers were waiting for
            return True

    def shutdown(self, run_pending: bool = False) -> None:
        """Refuses new tasks, stops recurring ones, and waits for running ones to finish.

        Delayed one-off tasks are cancelled, or with run_pending they still run at their due time.
        """
        if threading.current_thread() in self._threads:
            raise RuntimeError("a task cannot shut down its own scheduler")
        with self._changed:
            self._stopping = True
            for _, _, job in self._heap:
                if job.period or not run_pending:
                    job.state = State.CANCELLED
            self._changed.notify_all()
        for thread in self._threads:
            thread.join()

    def _add(self, task: Callable[[], None], delay: int, period: int) -> Job:
        with self._changed:
            if self._stopping:
                raise RuntimeError("scheduler is shut down")
            job = Job(task, self._clock.now() + delay, period)
            self._push(job)
            return job

    def _push(self, job: Job) -> None:
        entry = (job.due, self._sequence, job)
        self._sequence += 1
        heapq.heappush(self._heap, entry)
        if self._heap[0] is entry:
            self._changed.notify()  # a new earliest job: one worker must shorten its wait

    def _work(self) -> None:
        while True:
            with self._changed:
                job = self._next_job()
            if job is None:
                return
            try:
                job.task()  # no lock is held
            except Exception as error:
                self._on_error(error)  # a failing task must not kill the worker or its next run
            with self._changed:
                self._finish(job)

    def _next_job(self) -> Job | None:
        """Blocks until a job is due. Returns None when the worker should stop."""
        while True:
            while self._heap and self._heap[0][2].state is State.CANCELLED:
                heapq.heappop(self._heap)
            if not self._heap:
                if self._stopping:
                    self._changed.notify_all()  # others may still wait for a job that is gone
                    return None
                self._clock.wait_until(self._changed, FOREVER)
            elif self._heap[0][0] > self._clock.now():
                self._clock.wait_until(self._changed, self._heap[0][0])
            else:
                job = heapq.heappop(self._heap)[2]
                job.state = State.RUNNING
                if self._heap:
                    self._changed.notify()  # this worker is busy now: another must watch the next job
                return job

    def _finish(self, job: Job) -> None:
        if job.state is State.CANCELLED:
            return
        if job.period == 0 or self._stopping:
            job.state = State.DONE
            return
        late = self._clock.now() - job.due
        periods = max(1, -(-late // job.period))  # round up: the next planned time that is not in the past
        job.due += periods * job.period
        job.state = State.PENDING
        self._push(job)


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


# One worker asleep until 1000 is woken early for a job at 10, and ties keep their order.
clock = FakeClock()
log: list[tuple[str, int]] = []


def note(name: str) -> Callable[[], None]:
    return lambda: log.append((name, clock.now()))


scheduler = Scheduler(1, clock)
clock.await_parked([FOREVER])
scheduler.schedule(note("late"), 1000)
clock.await_parked([1000])
first = scheduler.schedule(note("early 1"), 10)
clock.await_parked([10])  # the wait really became shorter
scheduler.schedule(note("early 2"), 10)
clock.advance(9)
clock.await_parked([10])
assert log == []
clock.advance(1)
clock.await_parked([1000])  # the worker is idle again, so everything due has run
assert log == [("early 1", 10), ("early 2", 10)]
assert not scheduler.cancel(first)  # already done

# Cancelling.
cancelled = scheduler.schedule(note("cancelled"), 20)
assert scheduler.cancel(cancelled) and not scheduler.cancel(cancelled)
clock.advance(990)
clock.await_parked([FOREVER])
assert log[2:] == [("late", 1000)]
scheduler.shutdown()
assert raises(RuntimeError, lambda: scheduler.schedule(note("refused")))

# Recurring: planned times do not drift, missed runs are skipped, and one failure does not stop it.
clock = FakeClock()
log = []
failures: list[Exception] = []
scheduler = Scheduler(1, clock, failures.append)


def tick() -> None:
    log.append(("tick", clock.now()))
    if len(log) == 1:
        raise RuntimeError("first run fails")
    if len(log) == 2:
        clock.advance(250)  # this run is slow: it starts at 200 and ends at 450


ticker = scheduler.schedule_every(tick, 100)
clock.await_parked([100])
clock.advance(100)
clock.await_parked([200])
clock.advance(100)
clock.await_parked([500])  # 300 and 400 were missed
clock.advance(50)
clock.await_parked([600])
assert log == [("tick", 100), ("tick", 200), ("tick", 500)] and str(failures[0]) == "first run fails"
assert scheduler.cancel(ticker)
clock.advance(100)
clock.await_parked([FOREVER])
assert len(log) == 3
scheduler.shutdown()

# Four workers really run four jobs at once, while a fifth job still runs on time.
clock = FakeClock()
scheduler = Scheduler(5, clock)
together = threading.Barrier(5)
release = threading.Event()
results: queue.Queue[str] = queue.Queue()


def hold_worker() -> None:
    together.wait(timeout=10)
    assert release.wait(timeout=10)


for _ in range(4):
    scheduler.schedule(hold_worker)
together.wait(timeout=10)  # passes only when all four are running
scheduler.schedule(lambda: results.put("on time"), 5)
clock.await_parked([5])
clock.advance(5)
assert results.get(timeout=10) == "on time"
release.set()
scheduler.shutdown()

# shutdown() waits for the running job and cancels the pending one.
clock = FakeClock()
log = []
scheduler = Scheduler(2, clock)
started, go_on = threading.Event(), threading.Event()


def slow() -> None:
    started.set()
    assert go_on.wait(timeout=10)
    log.append(("slow finished", clock.now()))


scheduler.schedule(slow)
scheduler.schedule(note("dropped"), 50)
assert started.wait(timeout=10)
stopper = threading.Thread(target=scheduler.shutdown)
stopper.start()
go_on.set()
stopper.join()
assert log == [("slow finished", 0)]

# shutdown(run_pending=True) keeps delayed one-off jobs and drops recurring ones.
clock = FakeClock()
log = []
scheduler = Scheduler(3, clock)
scheduler.schedule(note("kept"), 50)
scheduler.schedule_every(note("recurring"), 10)
last = scheduler.schedule(note("cancelled while stopping"), 5000)
stopper = threading.Thread(target=scheduler.shutdown, kwargs={"run_pending": True})
stopper.start()
clock.await_parked([50, 50, 50])
clock.advance(50)
clock.await_parked([5000, 5000, 5000])
assert scheduler.cancel(last)
stopper.join()  # returns without waiting for 5000
assert log == [("kept", 50)]

# Four threads add 400 jobs. On the real clock, each runs exactly once.
scheduler = Scheduler(4)
done: queue.Queue[int] = queue.Queue()


def add_jobs(first: int) -> None:
    for i in range(first, first + 100):
        scheduler.schedule(lambda i=i: done.put(i), delay_ms=i % 3)


adders = [threading.Thread(target=add_jobs, args=(n * 100,)) for n in range(4)]
for t in adders:
    t.start()
for t in adders:
    t.join()
scheduler.shutdown(run_pending=True)
assert sorted(done.get_nowait() for _ in range(400)) == list(range(400)) and done.empty()
```

```cpp
#include <algorithm>
#include <cassert>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <functional>
#include <future>
#include <iostream>
#include <map>
#include <memory>
#include <mutex>
#include <queue>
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

enum class State { Pending, Running, Done, Cancelled };

using Task = std::function<void()>;

// Returned to the caller as a handle. The scheduler's lock guards every field.
struct Job {
    Task task;
    Millis due;
    Millis period;  // 0 for a one-off task
    State state = State::Pending;
};
using JobPtr = std::shared_ptr<Job>;

// Workers wait on one condition variable for the earliest job in a heap.
class Scheduler {
public:
    using OnError = std::function<void(const std::string&)>;

    Scheduler(
        int workers, Clock& clock,
        OnError onError = [](const std::string& why) { std::cerr << "task failed: " << why << "\n"; })
        : clock_(clock), onError_(std::move(onError)) {
        if (workers < 1) throw std::invalid_argument("workers must be at least 1");
        for (int i = 0; i < workers; ++i) threads_.emplace_back([this] { work(); });
    }
    ~Scheduler() { shutdown(); }
    Scheduler(const Scheduler&) = delete;
    Scheduler& operator=(const Scheduler&) = delete;

    // Runs once, as soon as possible after the delay.
    JobPtr schedule(Task task, Millis delayMs = 0) {
        if (delayMs < 0) throw std::invalid_argument("delayMs must not be negative");
        return add(std::move(task), delayMs, 0);
    }
    // Runs at start + period, start + 2 x period, ... Never overlaps itself; missed runs are skipped.
    JobPtr scheduleEvery(Task task, Millis periodMs) {
        if (periodMs < 1) throw std::invalid_argument("periodMs must be positive");
        return add(std::move(task), periodMs, periodMs);
    }

    // True if this call prevented a future run. Never interrupts a run in progress.
    bool cancel(const JobPtr& job) {
        std::lock_guard<std::mutex> lock(mutex_);
        if (job->state == State::Done || job->state == State::Cancelled ||
            (job->state == State::Running && job->period == 0))
            return false;
        job->state = State::Cancelled;  // its heap entry is skipped later
        if (stopping_) changed_.notify_all();  // it may have been the last thing workers were waiting for
        return true;
    }

    // Refuses new tasks, stops recurring ones, and waits for running ones to finish.
    // Delayed one-off tasks are cancelled, or with runPending they still run at their due time.
    // Call from the owning thread only, never from a task.
    void shutdown(bool runPending = false) {
        {
            std::lock_guard<std::mutex> lock(mutex_);
            stopping_ = true;
            std::priority_queue<Entry> kept;
            for (; !heap_.empty(); heap_.pop()) {
                if (heap_.top().job->period > 0 || !runPending) heap_.top().job->state = State::Cancelled;
                else kept.push(heap_.top());
            }
            heap_.swap(kept);
        }
        changed_.notify_all();
        for (auto& thread : threads_)
            if (thread.joinable()) thread.join();
    }

private:
    struct Entry {
        Millis due;
        std::int64_t sequence;
        JobPtr job;
        // priority_queue puts the largest on top, so "less" means "runs later". Ties run in order of arrival.
        bool operator<(const Entry& o) const { return due != o.due ? due > o.due : sequence > o.sequence; }
    };

    JobPtr add(Task task, Millis delay, Millis period) {
        std::lock_guard<std::mutex> lock(mutex_);
        if (stopping_) throw std::runtime_error("scheduler is shut down");
        auto job = std::make_shared<Job>(Job{std::move(task), clock_.now() + delay, period});
        push(job);
        return job;
    }

    void push(const JobPtr& job) {
        std::int64_t sequence = sequence_++;
        heap_.push({job->due, sequence, job});
        if (heap_.top().sequence == sequence) changed_.notify_one();  // a new earliest job: one worker must shorten its wait
    }

    void work() {
        while (JobPtr job = nextJob()) {
            try {
                job->task();  // no lock is held
            } catch (const std::exception& error) {
                onError_(error.what());  // a failing task must not kill the worker or its next run
            }
            std::lock_guard<std::mutex> lock(mutex_);
            finish(job);
        }
    }

    // Blocks until a job is due. Returns null when the worker should stop.
    JobPtr nextJob() {
        std::unique_lock<std::mutex> lock(mutex_);
        while (true) {
            while (!heap_.empty() && heap_.top().job->state == State::Cancelled) heap_.pop();
            if (heap_.empty()) {
                if (stopping_) {
                    changed_.notify_all();  // others may still wait for a job that is gone
                    return nullptr;
                }
                clock_.waitUntil(changed_, lock, FOREVER);
            } else if (Millis due = heap_.top().due; due > clock_.now()) {
                clock_.waitUntil(changed_, lock, due);
            } else {
                JobPtr job = heap_.top().job;
                heap_.pop();
                job->state = State::Running;
                if (!heap_.empty()) changed_.notify_one();  // this worker is busy now: another must watch the next job
                return job;
            }
        }
    }

    void finish(const JobPtr& job) {  // call with the lock held
        if (job->state == State::Cancelled) return;
        if (job->period == 0 || stopping_) {
            job->state = State::Done;
            return;
        }
        Millis late = clock_.now() - job->due;
        // Round up: the next planned time that is not in the past.
        job->due += std::max<Millis>(1, (late + job->period - 1) / job->period) * job->period;
        job->state = State::Pending;
        push(job);
    }

    Clock& clock_;
    OnError onError_;
    std::mutex mutex_;
    std::condition_variable changed_;
    std::priority_queue<Entry> heap_;
    std::int64_t sequence_ = 0;
    bool stopping_ = false;
    std::vector<std::thread> threads_;  // last, so everything above exists before threads start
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

int main() {
    using Log = std::vector<std::pair<std::string, Millis>>;

    // One worker asleep until 1000 is woken early for a job at 10, and ties keep their order.
    // The log needs no lock: one worker writes it, and awaitParked orders the reads after the writes.
    {
        FakeClock clock;
        Log log;
        auto note = [&](std::string name) { return [&, name] { log.emplace_back(name, clock.now()); }; };
        Scheduler scheduler(1, clock);
        clock.awaitParked({FOREVER});
        scheduler.schedule(note("late"), 1000);
        clock.awaitParked({1000});
        JobPtr first = scheduler.schedule(note("early 1"), 10);
        clock.awaitParked({10});  // the wait really became shorter
        scheduler.schedule(note("early 2"), 10);
        clock.advance(9);
        clock.awaitParked({10});
        assert(log.empty());
        clock.advance(1);
        clock.awaitParked({1000});  // the worker is idle again, so everything due has run
        assert(log == (Log{{"early 1", 10}, {"early 2", 10}}));
        assert(!scheduler.cancel(first));  // already done

        // Cancelling.
        JobPtr cancelled = scheduler.schedule(note("cancelled"), 20);
        assert(scheduler.cancel(cancelled));
        assert(!scheduler.cancel(cancelled));
        clock.advance(990);
        clock.awaitParked({FOREVER});
        assert(log.size() == 3 && log[2] == std::make_pair(std::string("late"), Millis{1000}));
        scheduler.shutdown();
        bool refused = false;
        try {
            scheduler.schedule(note("refused"));
        } catch (const std::runtime_error&) {
            refused = true;
        }
        assert(refused);
    }

    // Recurring: planned times do not drift, missed runs are skipped, and one failure does not stop it.
    {
        FakeClock clock;
        std::vector<Millis> ticks;
        std::vector<std::string> failures;
        Scheduler scheduler(1, clock, [&](const std::string& why) { failures.push_back(why); });
        JobPtr ticker = scheduler.scheduleEvery(
            [&] {
                ticks.push_back(clock.now());
                if (ticks.size() == 1) throw std::runtime_error("first run fails");
                if (ticks.size() == 2) clock.advance(250);  // this run is slow: it starts at 200 and ends at 450
            },
            100);
        clock.awaitParked({100});
        clock.advance(100);
        clock.awaitParked({200});
        clock.advance(100);
        clock.awaitParked({500});  // 300 and 400 were missed
        clock.advance(50);
        clock.awaitParked({600});
        assert(ticks == (std::vector<Millis>{100, 200, 500}));
        assert(failures == std::vector<std::string>{"first run fails"});
        assert(scheduler.cancel(ticker));
        clock.advance(100);
        clock.awaitParked({FOREVER});
        assert(ticks.size() == 3);
    }

    // Four workers really run four jobs at once, while a fifth job still runs on time.
    {
        FakeClock clock;
        std::promise<void> release, onTime;
        std::shared_future<void> released = release.get_future().share();
        std::vector<std::promise<void>> running(4);
        Scheduler scheduler(5, clock);
        for (auto& mine : running)
            scheduler.schedule([&mine, released] {
                mine.set_value();
                released.wait();
            });
        for (auto& each : running) each.get_future().wait();  // passes only when all four are running
        scheduler.schedule([&] { onTime.set_value(); }, 5);
        clock.awaitParked({5});
        clock.advance(5);
        onTime.get_future().wait();
        release.set_value();
    }

    // shutdown() waits for the running job and cancels the pending one.
    {
        FakeClock clock;
        std::promise<void> started, goOn;
        bool finished = false, dropped = true;
        Scheduler scheduler(2, clock);
        scheduler.schedule([&] {
            started.set_value();
            goOn.get_future().wait();
            finished = true;
        });
        scheduler.schedule([&] { dropped = false; }, 50);
        started.get_future().wait();
        std::thread stopper([&] { scheduler.shutdown(); });
        goOn.set_value();
        stopper.join();
        assert(finished && dropped);
    }

    // shutdown(true) keeps delayed one-off jobs and drops recurring ones.
    {
        FakeClock clock;
        Log log;
        std::mutex logMutex;
        auto note = [&](std::string name) {
            return [&, name] {
                std::lock_guard<std::mutex> lock(logMutex);
                log.emplace_back(name, clock.now());
            };
        };
        Scheduler scheduler(3, clock);
        scheduler.schedule(note("kept"), 50);
        scheduler.scheduleEvery(note("recurring"), 10);
        JobPtr last = scheduler.schedule(note("cancelled while stopping"), 5000);
        std::thread stopper([&] { scheduler.shutdown(true); });
        clock.awaitParked({50, 50, 50});
        clock.advance(50);
        clock.awaitParked({5000, 5000, 5000});
        assert(scheduler.cancel(last));
        stopper.join();  // returns without waiting for 5000
        assert(log == (Log{{"kept", 50}}));
    }

    // Four threads add 400 jobs. On the real clock, each runs exactly once.
    {
        SystemClock clock;
        std::mutex runsMutex;
        std::vector<int> runs(400, 0);
        Scheduler scheduler(4, clock);
        std::vector<std::thread> adders;
        for (int n = 0; n < 4; ++n)
            adders.emplace_back([&, n] {
                for (int i = n * 100; i < n * 100 + 100; ++i)
                    scheduler.schedule(
                        [&, i] {
                            std::lock_guard<std::mutex> lock(runsMutex);
                            ++runs[static_cast<std::size_t>(i)];
                        },
                        i % 3);
            });
        for (auto& t : adders) t.join();
        scheduler.shutdown(true);
        assert(std::all_of(runs.begin(), runs.end(), [](int count) { return count == 1; }));
    }
}
```

## Concurrency considerations

**Waking early.** A worker asleep until 1000 must react when a job for 10 arrives. `schedule` notifies when the new job goes to the top of the heap. The worker wakes, looks again, and sleeps until 10. Jobs that are not the earliest need no wake-up.

**Passing the watch on.** That rule alone has a bug:

1. Workers W1 and W2 both sleep until 1000.
2. A job for 5 arrives and wakes W1, which now sleeps until 5.
3. A job for 7 arrives. It is not the earliest, so nobody is woken.
4. At 5, W1 starts a long task. W2 still sleeps until 1000, and the job for 7 is late.

The fix is one line: a worker that takes a job and leaves others in the heap wakes one more worker. So whenever a worker is idle and a job is waiting, somebody is watching the earliest time.

Other points:

- **Tasks run without the lock,** so a task may schedule or cancel other tasks.
- **Cancel against start is decided by the lock.** Either `cancel` marks the job first and returns true, or the worker takes it first and `cancel` returns false for a one-off task.
- **Cancelling a running recurring task** returns true: this run finishes and there is no next one.
- **Shutdown wakes everybody.** The flag changes under the lock, so no worker can miss it. Cancelling the last job during shutdown must also wake them, or they would sleep until a job that no longer matters.
- **A task cannot shut down its own scheduler,** because it would wait for itself. Python raises an error here. In C++ it is a documented rule.
- **Blocked workers.** If every task waits for another task in the same scheduler, nothing runs. Keep long blocking work in a separate pool.
- **Use a monotonic clock.** With a wall clock, a time correction would fire everything at once or not at all.

## Likely extensions

| Request | How the design takes it |
|---|---|
| Return a result | Put a future in `Job`. The worker completes it, and `cancel` cancels it |
| Fixed delay between runs | A second rule for the next due time in `finish` |
| Cron expressions | Replace `period` with a function `next(after)`. It needs wall-clock time and a decision about daylight saving changes |
| Priorities | Order *due* jobs by priority in a second heap. Mixing both in one key lets a future job hide one that is ready |
| Limit pending tasks | Refuse or block in `schedule` above a maximum |
| Many cancelled timers | Rebuild the heap when more than half of its entries are cancelled, or use an ordered set and remove at once |
| Timeouts for tasks | Pass a cancellation token that the task checks. Killing a thread is unsafe |
| Survive a restart, several servers | Store jobs in a database. Workers claim due rows with a lease, so tasks may run twice and must be idempotent |

## What a senior candidate says

> "I use one heap and one condition variable. The subtle part is who watches the next deadline once a worker gets busy, so I would show you that case first and test it with a fake clock."

## Rubric

- Asks about overlap, missed runs, failures and shutdown behaviour
- Uses a heap with a tie-breaker, not polling
- Wakes a sleeping worker when an earlier task arrives, and keeps one watching when it becomes busy
- Runs tasks outside the lock and survives their exceptions
- Defines what cancel means for pending, running and recurring tasks
- Separates fixed rate from fixed delay and avoids drift
- Shuts down cleanly with a stated policy for pending tasks
- Tests timing with an injected clock rather than sleeps

## Sources

- [Java SE 8: ScheduledThreadPoolExecutor](https://docs.oracle.com/javase/8/docs/api/java/util/concurrent/ScheduledThreadPoolExecutor.html)
- [Python: threading, condition objects](https://docs.python.org/3/library/threading.html)
- [cppreference: condition_variable::wait_until](https://en.cppreference.com/w/cpp/thread/condition_variable/wait_until)
