# Logging framework

Build the library behind `log.info("charged", order=7)`: levels, several destinations, formats, and an asynchronous mode. The interesting question is what happens under stress: a slow disk, a full buffer, or a process that is shutting down.

## Requirements

| Question | Answer assumed here |
|---|---|
| Which levels? | DEBUG, INFO, WARN, ERROR |
| Several destinations? | Yes, each with its own format and minimum level |
| May logging break the application? | Never. Failures are reported to a callback |
| May logging slow the application? | Synchronous by default. A destination can be made asynchronous |
| What if the asynchronous buffer is full? | Chosen per destination: wait, or drop and count |
| What happens at shutdown? | Everything accepted is written before `close` returns |
| Change settings while running? | The global level, yes. Destinations are fixed at start-up |
| Out of scope | File rotation, sending over the network, configuration files |

Rules that must always hold:

1. Lines from different threads never mix.
2. Records from one thread appear in the order it wrote them.
3. A record is written, counted as dropped, or reported as an error. It never vanishes silently while the process is alive.

## Entities and relationships

```mermaid
classDiagram
  class LogSystem {
    -routes
    -level
    -clock
    -onError
    +logger(name) Logger
    +flush()
    +close()
  }
  class Logger {
    -name
    +enabled(level) bool
    +debug(message, fields)
    +info(message, fields)
    +error(message, fields)
  }
  class Route {
    sink
    minLevel
  }
  class Sink {
    <<interface>>
    +emit(record)
    +flush()
    +close()
  }
  class Record {
    time
    level
    logger
    message
    fields
  }
  class AsyncSink {
    -buffer
    -whenFull
    +dropped() int
  }
  Logger --> LogSystem
  LogSystem "1" *-- "many" Route
  Route --> Sink
  Sink ..> Record
  Sink <|.. StreamSink
  Sink <|.. AsyncSink
  AsyncSink --> Sink : wraps
  StreamSink --> Formatter
```

## Key design decisions

| Decision | Alternative | Why this one |
|---|---|---|
| `AsyncSink` wraps any sink (decorator) | An `async` flag in every sink | One tested queue works for files, console and network. A slow destination does not delay the others |
| A formatter is a plain function | A formatter class hierarchy | It has one method and no state |
| The minimum level belongs to the route | It belongs to the sink | The same file can receive everything from one route and only errors from another |
| Fields are turned into text by the calling thread | By the writer thread | The caller may change the object before the writer reaches it |
| `LogSystem` is created and passed in | A global singleton | Tests run side by side, and it is clear who closes it. An application may still keep one instance |
| The buffer is bounded | An unbounded queue | A slow disk would otherwise end in an out-of-memory crash |
| Newlines are escaped in the text format | Written as they are | Otherwise a user name containing a newline could fake a log entry |

**When the buffer is full,** say the policy out loud:

| Policy | What the caller sees | What is lost | Choose for |
|---|---|---|---|
| `BLOCK` | Waits for room | Nothing | Audit trails, batch jobs |
| `DROP` | Returns at once for DEBUG to WARN. ERROR waits | New low-level records, counted by `dropped()` | Request handlers |

The errors usually explain why the buffer filled up, so they are worth a wait. The price is that an ERROR can still block a request. Log4j has a similar choice: its default is to block, and its discard policy drops events up to a threshold level.

This uses a **wall** clock, unlike most designs here, because people compare log times with the outside world. Do not measure durations with it.

## Solution

```python
import io
import sys
import threading
import time
from abc import ABC, abstractmethod
from collections import deque
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import Enum, IntEnum
from typing import TextIO


class Level(IntEnum):
    DEBUG = 10
    INFO = 20
    WARN = 30
    ERROR = 40


@dataclass(frozen=True)
class Record:
    time_ms: int  # wall clock, milliseconds since 1970 UTC
    level: Level
    logger: str
    message: str
    fields: tuple[tuple[str, str], ...]  # already text, so later changes to the caller's objects do not matter


Formatter = Callable[[Record], str]
OnError = Callable[[Exception], None]  # must not throw, and must not log to the same system


def text_format(record: Record) -> str:
    when = datetime.fromtimestamp(record.time_ms // 1000, UTC).strftime("%Y-%m-%dT%H:%M:%S")
    line = f"{when}.{record.time_ms % 1000:03d}Z {record.level.name} {record.logger}: {record.message}"
    for key, value in record.fields:
        line += f" {key}={value}"
    return line.replace("\r", "\\r").replace("\n", "\\n")  # user input cannot fake a second line


class Sink(ABC):
    """Where records go. Implementations must be thread-safe."""

    @abstractmethod
    def emit(self, record: Record) -> None: ...

    def flush(self) -> None:
        """Returns once everything already emitted has been passed on."""

    def close(self) -> None:
        """Flushes and frees resources. Calling it again does nothing."""


class StreamSink(Sink):
    """Console, file or string buffer. The caller owns the stream."""

    def __init__(self, stream: TextIO, formatter: Formatter = text_format) -> None:
        self._stream = stream
        self._formatter = formatter
        self._lock = threading.Lock()

    def emit(self, record: Record) -> None:
        line = self._formatter(record) + "\n"  # format outside the lock
        with self._lock:
            self._stream.write(line)

    def flush(self) -> None:
        with self._lock:
            self._stream.flush()

    def close(self) -> None:
        self.flush()


class WhenFull(Enum):
    BLOCK = "block"  # the caller waits for room: nothing is lost
    DROP = "drop"  # new records below ERROR are dropped and counted; ERROR still waits


class AsyncSink(Sink):
    """Hands records to one background thread that writes them to `inner` in order."""

    def __init__(self, inner: Sink, capacity: int, when_full: WhenFull, on_error: OnError) -> None:
        if capacity < 1:
            raise ValueError("capacity must be at least 1")
        self._inner = inner
        self._capacity = capacity
        self._when_full = when_full
        self._on_error = on_error
        self._buffer: deque[Record] = deque()
        self._accepted = 0
        self._written = 0
        self._dropped = 0
        self._closed = False
        lock = threading.Lock()
        self._not_full = threading.Condition(lock)
        self._not_empty = threading.Condition(lock)
        self._progress = threading.Condition(lock)
        self._thread = threading.Thread(target=self._run, name="log-writer", daemon=True)
        self._thread.start()

    def emit(self, record: Record) -> None:
        with self._not_full:
            if self._when_full is WhenFull.DROP and record.level < Level.ERROR:
                if len(self._buffer) >= self._capacity and not self._closed:
                    self._dropped += 1
                    return
            self._not_full.wait_for(lambda: self._closed or len(self._buffer) < self._capacity)
            if self._closed:
                raise RuntimeError("log sink is closed")  # reported, never lost silently
            self._buffer.append(record)
            self._accepted += 1
            self._not_empty.notify()

    def dropped(self) -> int:
        with self._not_full:
            return self._dropped

    def flush(self) -> None:
        with self._progress:
            target = self._accepted  # later records do not make this flush wait longer
            self._progress.wait_for(lambda: self._written >= target)
        self._inner.flush()

    def close(self) -> None:
        with self._not_empty:
            self._closed = True
            self._not_empty.notify_all()
            self._not_full.notify_all()
        self._thread.join()  # the writer drains the buffer first
        self._inner.close()

    def _run(self) -> None:
        while True:
            with self._not_empty:
                self._not_empty.wait_for(lambda: self._closed or self._buffer)
                if not self._buffer:
                    return  # closed, and nothing left to write
                record = self._buffer.popleft()
                self._not_full.notify()
            try:
                self._inner.emit(record)  # slow work, no lock held
            except Exception as error:
                self._on_error(error)  # one bad write must not stop the writer
            with self._progress:
                self._written += 1
                self._progress.notify_all()


@dataclass(frozen=True)
class Route:
    sink: Sink
    min_level: Level = Level.DEBUG


def report_to_stderr(error: Exception) -> None:
    print(f"logging failed: {error!r}", file=sys.stderr)


def wall_clock_ms() -> int:
    return time.time_ns() // 1_000_000


class LogSystem:
    """Owns the configuration and the sinks. Create one per process and close it last."""

    def __init__(
        self,
        routes: list[Route],
        level: Level = Level.INFO,
        clock: Callable[[], int] = wall_clock_ms,
        on_error: OnError = report_to_stderr,
    ) -> None:
        self._routes = tuple(routes)  # never changes, so logging threads read it without a lock
        self.level = level  # may be changed while running
        self._clock = clock
        self._on_error = on_error

    def logger(self, name: str) -> "Logger":
        return Logger(self, name)

    def publish(self, name: str, level: Level, message: str, fields: dict[str, object]) -> None:
        if level < self.level:
            return
        record = Record(self._clock(), level, name, message, tuple((k, str(v)) for k, v in fields.items()))
        for route in self._routes:
            if level >= route.min_level:
                self._guard(lambda: route.sink.emit(record))

    def flush(self) -> None:
        for route in self._routes:
            self._guard(route.sink.flush)

    def close(self) -> None:
        for route in self._routes:
            self._guard(route.sink.close)

    def _guard(self, action: Callable[[], None]) -> None:
        try:
            action()
        except Exception as error:  # logging must not break the application or the other sinks
            self._on_error(error)

    def __enter__(self) -> "LogSystem":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()


class Logger:
    """A cheap named handle. Safe to share between threads."""

    def __init__(self, system: LogSystem, name: str) -> None:
        self._system = system
        self._name = name

    def enabled(self, level: Level) -> bool:
        return level >= self._system.level  # check this before building an expensive message

    def debug(self, message: str, **fields: object) -> None:
        self._system.publish(self._name, Level.DEBUG, message, fields)

    def info(self, message: str, **fields: object) -> None:
        self._system.publish(self._name, Level.INFO, message, fields)

    def warn(self, message: str, **fields: object) -> None:
        self._system.publish(self._name, Level.WARN, message, fields)

    def error(self, message: str, **fields: object) -> None:
        self._system.publish(self._name, Level.ERROR, message, fields)


def brief(record: Record) -> str:
    return f"{record.level.name}:{record.message}"


class BrokenSink(Sink):
    def emit(self, record: Record) -> None:
        raise OSError("disk full")


class GatedSink(Sink):
    """Stops inside emit until the gate opens, so a test controls when the buffer is full."""

    def __init__(self) -> None:
        self.entered = threading.Event()
        self.gate = threading.Event()
        self.messages: list[str] = []

    def emit(self, record: Record) -> None:
        self.entered.set()
        assert self.gate.wait(timeout=10)
        self.messages.append(record.message)


# Levels, two sinks with different formats, and exact text.
console, errors = io.StringIO(), io.StringIO()
logs = LogSystem([Route(StreamSink(console)), Route(StreamSink(errors, brief), Level.ERROR)], clock=lambda: 1500)
log = logs.logger("pay")
log.debug("hidden")
log.info("charged", order=7, amount=250)
log.error("bank said\nno")
assert console.getvalue() == (
    "1970-01-01T00:00:01.500Z INFO pay: charged order=7 amount=250\n"
    "1970-01-01T00:00:01.500Z ERROR pay: bank said\\nno\n"
)
assert errors.getvalue() == "ERROR:bank said\nno\n"  # this formatter chose not to escape
assert not log.enabled(Level.DEBUG)
logs.level = Level.DEBUG  # turned up while running
log.debug("now visible")
assert "DEBUG pay: now visible" in console.getvalue()

# A broken sink is reported and does not affect the caller or the other sink.
problems: list[Exception] = []
out = io.StringIO()
logs = LogSystem([Route(BrokenSink()), Route(StreamSink(out, brief))], on_error=problems.append)
logs.logger("x").info("still works")
assert out.getvalue() == "INFO:still works\n" and isinstance(problems[0], OSError)


def write_from_threads(system: LogSystem, threads: int, each: int) -> None:
    def body(writer: int) -> None:
        log = system.logger(f"t{writer}")
        for i in range(each):
            log.info(f"{writer}-{i}")

    running = [threading.Thread(target=body, args=(w,)) for w in range(threads)]
    for t in running:
        t.start()
    for t in running:
        t.join()


def check_complete(text: str, threads: int, each: int) -> None:
    lines = text.splitlines()
    assert len(lines) == threads * each
    for w in range(threads):  # each thread's own lines are whole and in order
        mine = [line for line in lines if line.startswith(f"INFO:{w}-")]
        assert mine == [f"INFO:{w}-{i}" for i in range(each)]


# Synchronous, then asynchronous with a tiny buffer that forces callers to wait.
out = io.StringIO()
write_from_threads(LogSystem([Route(StreamSink(out, brief))]), threads=8, each=100)
check_complete(out.getvalue(), 8, 100)

out = io.StringIO()
problems = []
with LogSystem(
    [Route(AsyncSink(StreamSink(out, brief), 4, WhenFull.BLOCK, problems.append))], on_error=problems.append
) as logs:
    logs.logger("x").info("first")
    logs.flush()
    assert out.getvalue() == "INFO:first\n"  # flush waited for the writer
    out.truncate(0)
    out.seek(0)
    write_from_threads(logs, threads=8, each=100)
check_complete(out.getvalue(), 8, 100)  # closing wrote everything
assert problems == []
logs.logger("x").info("too late")
assert "closed" in str(problems[0])
logs.close()  # a second close is harmless

# DROP: the writer is stuck on m0 and the buffer holds m1 and m2.
gated = GatedSink()
sink = AsyncSink(gated, 2, WhenFull.DROP, problems.append)
logs = LogSystem([Route(sink)], on_error=problems.append)
log = logs.logger("x")
log.info("m0")
assert gated.entered.wait(timeout=10)
for i in range(1, 6):
    log.info(f"m{i}")
assert sink.dropped() == 3
important = threading.Thread(target=log.error, args=("disk failing",))
important.start()  # waits for room instead of being dropped
gated.gate.set()
important.join()
logs.close()
assert gated.messages == ["m0", "m1", "m2", "disk failing"] and sink.dropped() == 3

# A failing sink behind the asynchronous one: the writer survives, and flush does not hang.
problems = []
logs = LogSystem([Route(AsyncSink(BrokenSink(), 2, WhenFull.BLOCK, problems.append))])
for _ in range(5):
    logs.logger("x").info("lost")
logs.flush()
assert len(problems) == 5
logs.close()
```

```cpp
#include <atomic>
#include <cassert>
#include <chrono>
#include <condition_variable>
#include <cstdint>
#include <cstdio>
#include <ctime>
#include <deque>
#include <functional>
#include <future>
#include <iostream>
#include <memory>
#include <mutex>
#include <sstream>
#include <stdexcept>
#include <string>
#include <thread>
#include <utility>
#include <vector>

enum class Level { Debug = 10, Info = 20, Warn = 30, Error = 40 };

const char* name(Level level) {
    switch (level) {
        case Level::Debug: return "DEBUG";
        case Level::Info: return "INFO";
        case Level::Warn: return "WARN";
        case Level::Error: return "ERROR";
    }
    return "?";
}

using Fields = std::vector<std::pair<std::string, std::string>>;

struct Record {
    std::int64_t timeMs;  // wall clock, milliseconds since 1970 UTC
    Level level;
    std::string logger, message;
    Fields fields;
};

using Formatter = std::function<std::string(const Record&)>;
using OnError = std::function<void(const std::string&)>;  // must not throw, and must not log to the same system

std::string textFormat(const Record& record) {
    std::time_t seconds = static_cast<std::time_t>(record.timeMs / 1000);
    std::tm utc{};
    gmtime_r(&seconds, &utc);  // POSIX; plain gmtime shares one buffer between threads
    char when[32], millis[8];
    std::strftime(when, sizeof when, "%Y-%m-%dT%H:%M:%S", &utc);
    std::snprintf(millis, sizeof millis, ".%03dZ", static_cast<int>(record.timeMs % 1000));
    std::string line = std::string(when) + millis + " " + name(record.level) + " " + record.logger + ": " + record.message;
    for (auto& [key, value] : record.fields) line += " " + key + "=" + value;
    std::string safe;  // user input cannot fake a second line
    for (char c : line) {
        if (c == '\n') safe += "\\n";
        else if (c == '\r') safe += "\\r";
        else safe += c;
    }
    return safe;
}

// Where records go. Implementations must be thread-safe.
class Sink {
public:
    virtual ~Sink() = default;
    virtual void emit(const Record& record) = 0;
    // Returns once everything already emitted has been passed on.
    virtual void flush() {}
    // Flushes and frees resources. Calling it again does nothing.
    virtual void close() {}
};

// Console, file or string buffer. The caller owns the stream.
class StreamSink : public Sink {
public:
    explicit StreamSink(std::ostream& stream, Formatter formatter = textFormat)
        : stream_(stream), formatter_(std::move(formatter)) {}
    void emit(const Record& record) override {
        std::string line = formatter_(record) + "\n";  // format outside the lock
        std::lock_guard<std::mutex> lock(mutex_);
        if (!(stream_ << line)) throw std::runtime_error("log write failed");
    }
    void flush() override {
        std::lock_guard<std::mutex> lock(mutex_);
        stream_.flush();
    }
    void close() override { flush(); }

private:
    std::ostream& stream_;
    Formatter formatter_;
    std::mutex mutex_;
};

enum class WhenFull {
    Block,  // the caller waits for room: nothing is lost
    Drop    // new records below Error are dropped and counted; Error still waits
};

// Hands records to one background thread that writes them to `inner` in order.
class AsyncSink : public Sink {
public:
    AsyncSink(std::shared_ptr<Sink> inner, std::size_t capacity, WhenFull whenFull, OnError onError)
        : inner_(std::move(inner)), capacity_(capacity), whenFull_(whenFull), onError_(std::move(onError)) {
        if (capacity < 1) throw std::invalid_argument("capacity must be at least 1");
        thread_ = std::thread([this] { run(); });
    }
    ~AsyncSink() override {
        try {
            close();
        } catch (const std::exception& error) {
            onError_(error.what());
        }
    }

    void emit(const Record& record) override {
        {
            std::unique_lock<std::mutex> lock(mutex_);
            if (whenFull_ == WhenFull::Drop && record.level < Level::Error && buffer_.size() >= capacity_ && !closed_) {
                ++dropped_;
                return;
            }
            notFull_.wait(lock, [&] { return closed_ || buffer_.size() < capacity_; });
            if (closed_) throw std::runtime_error("log sink is closed");  // reported, never lost silently
            buffer_.push_back(record);
            ++accepted_;
        }
        notEmpty_.notify_one();
    }

    std::int64_t dropped() const {
        std::lock_guard<std::mutex> lock(mutex_);
        return dropped_;
    }

    void flush() override {
        {
            std::unique_lock<std::mutex> lock(mutex_);
            std::int64_t target = accepted_;  // later records do not make this flush wait longer
            progress_.wait(lock, [&] { return written_ >= target; });
        }
        inner_->flush();
    }

    // Call from the owning thread only.
    void close() override {
        {
            std::lock_guard<std::mutex> lock(mutex_);
            closed_ = true;
        }
        notEmpty_.notify_all();
        notFull_.notify_all();
        if (thread_.joinable()) {
            thread_.join();  // the writer drains the buffer first
            inner_->close();
        }
    }

private:
    void run() {
        while (true) {
            Record record;
            {
                std::unique_lock<std::mutex> lock(mutex_);
                notEmpty_.wait(lock, [&] { return closed_ || !buffer_.empty(); });
                if (buffer_.empty()) return;  // closed, and nothing left to write
                record = std::move(buffer_.front());
                buffer_.pop_front();
            }
            notFull_.notify_one();
            try {
                inner_->emit(record);  // slow work, no lock held
            } catch (const std::exception& error) {
                onError_(error.what());  // one bad write must not stop the writer
            }
            {
                std::lock_guard<std::mutex> lock(mutex_);
                ++written_;
            }
            progress_.notify_all();
        }
    }

    std::shared_ptr<Sink> inner_;
    const std::size_t capacity_;
    const WhenFull whenFull_;
    OnError onError_;
    mutable std::mutex mutex_;
    std::condition_variable notFull_, notEmpty_, progress_;
    std::deque<Record> buffer_;
    std::int64_t accepted_ = 0, written_ = 0, dropped_ = 0;
    bool closed_ = false;
    std::thread thread_;
};

struct Route {
    std::shared_ptr<Sink> sink;
    Level minLevel = Level::Debug;
};

std::int64_t wallClockMs() {
    using namespace std::chrono;
    return duration_cast<milliseconds>(system_clock::now().time_since_epoch()).count();
}

class Logger;

// Owns the configuration and the sinks. Create one per process and destroy it last.
class LogSystem {
public:
    explicit LogSystem(
        std::vector<Route> routes, Level level = Level::Info, std::function<std::int64_t()> clock = wallClockMs,
        OnError onError = [](const std::string& why) { std::cerr << "logging failed: " << why << "\n"; })
        : routes_(std::move(routes)), level_(level), clock_(std::move(clock)), onError_(std::move(onError)) {}
    ~LogSystem() { close(); }
    LogSystem(const LogSystem&) = delete;
    LogSystem& operator=(const LogSystem&) = delete;

    Logger logger(std::string name);
    void setLevel(Level level) { level_ = level; }  // may be changed while running
    bool enabled(Level level) const { return level >= level_.load(); }

    void publish(const std::string& name, Level level, std::string message, Fields fields) {
        if (!enabled(level)) return;
        Record record{clock_(), level, name, std::move(message), std::move(fields)};
        for (auto& route : routes_)
            if (level >= route.minLevel) guard([&] { route.sink->emit(record); });
    }
    void flush() {
        for (auto& route : routes_) guard([&] { route.sink->flush(); });
    }
    void close() {
        for (auto& route : routes_) guard([&] { route.sink->close(); });
    }

private:
    template <typename F>
    void guard(F action) {
        try {
            action();
        } catch (const std::exception& error) {  // logging must not break the application or the other sinks
            onError_(error.what());
        }
    }

    const std::vector<Route> routes_;  // never changes, so logging threads read it without a lock
    std::atomic<Level> level_;
    std::function<std::int64_t()> clock_;
    OnError onError_;
};

// A cheap named handle. Safe to share between threads. Must not outlive its LogSystem.
class Logger {
public:
    Logger(LogSystem& system, std::string name) : system_(system), name_(std::move(name)) {}
    // Check this before building an expensive message.
    bool enabled(Level level) const { return system_.enabled(level); }
    void debug(std::string message, Fields fields = {}) const { log(Level::Debug, std::move(message), std::move(fields)); }
    void info(std::string message, Fields fields = {}) const { log(Level::Info, std::move(message), std::move(fields)); }
    void warn(std::string message, Fields fields = {}) const { log(Level::Warn, std::move(message), std::move(fields)); }
    void error(std::string message, Fields fields = {}) const { log(Level::Error, std::move(message), std::move(fields)); }

private:
    void log(Level level, std::string message, Fields fields) const {
        system_.publish(name_, level, std::move(message), std::move(fields));
    }
    LogSystem& system_;
    std::string name_;
};

Logger LogSystem::logger(std::string name) { return Logger(*this, std::move(name)); }

std::string brief(const Record& record) { return std::string(name(record.level)) + ":" + record.message; }

struct BrokenSink : Sink {
    void emit(const Record&) override { throw std::runtime_error("disk full"); }
};

// Stops inside emit until the gate opens, so a test controls when the buffer is full.
struct GatedSink : Sink {
    std::promise<void> entered, gate;
    std::shared_future<void> open = gate.get_future().share();
    std::vector<std::string> messages;  // touched by the writer thread, read after close
    void emit(const Record& record) override {
        if (messages.empty()) entered.set_value();
        open.wait();
        messages.push_back(record.message);
    }
};

void writeFromThreads(LogSystem& system, int threads, int each) {
    std::vector<std::thread> running;
    for (int w = 0; w < threads; ++w)
        running.emplace_back([&system, w, each] {
            Logger log = system.logger("t" + std::to_string(w));
            for (int i = 0; i < each; ++i) log.info(std::to_string(w) + "-" + std::to_string(i));
        });
    for (auto& t : running) t.join();
}

void checkComplete(const std::string& text, int threads, int each) {
    std::istringstream in(text);
    std::vector<int> next(static_cast<std::size_t>(threads), 0);
    int lines = 0;
    for (std::string line; std::getline(in, line); ++lines) {  // each thread's own lines are whole and in order
        auto writer = static_cast<std::size_t>(std::stoi(line.substr(5)));
        assert(line == "INFO:" + std::to_string(writer) + "-" + std::to_string(next.at(writer)++));
    }
    assert(lines == threads * each);
}

int main() {
    // Levels, two sinks with different formats, and exact text.
    {
        std::ostringstream console, errors;
        LogSystem logs({{std::make_shared<StreamSink>(console)}, {std::make_shared<StreamSink>(errors, brief), Level::Error}},
                       Level::Info, [] { return std::int64_t{1500}; });
        Logger log = logs.logger("pay");
        log.debug("hidden");
        log.info("charged", {{"order", "7"}, {"amount", "250"}});
        log.error("bank said\nno");
        assert(console.str() ==
               "1970-01-01T00:00:01.500Z INFO pay: charged order=7 amount=250\n"
               "1970-01-01T00:00:01.500Z ERROR pay: bank said\\nno\n");
        assert(errors.str() == "ERROR:bank said\nno\n");  // this formatter chose not to escape
        assert(!log.enabled(Level::Debug));
        logs.setLevel(Level::Debug);  // turned up while running
        log.debug("now visible");
        assert(console.str().find("DEBUG pay: now visible") != std::string::npos);
    }

    std::mutex problemsMutex;
    std::vector<std::string> problems;
    OnError collect = [&](const std::string& why) {
        std::lock_guard<std::mutex> lock(problemsMutex);
        problems.push_back(why);
    };

    // A broken sink is reported and does not affect the caller or the other sink.
    {
        std::ostringstream out;
        LogSystem logs({{std::make_shared<BrokenSink>()}, {std::make_shared<StreamSink>(out, brief)}}, Level::Info,
                       wallClockMs, collect);
        logs.logger("x").info("still works");
        assert(out.str() == "INFO:still works\n" && problems.at(0) == "disk full");
    }

    // Synchronous, then asynchronous with a tiny buffer that forces callers to wait.
    {
        std::ostringstream out;
        LogSystem logs({{std::make_shared<StreamSink>(out, brief)}});
        writeFromThreads(logs, 8, 100);
        checkComplete(out.str(), 8, 100);
    }
    {
        problems.clear();
        std::ostringstream out;
        auto sink = std::make_shared<AsyncSink>(std::make_shared<StreamSink>(out, brief), 4, WhenFull::Block, collect);
        LogSystem logs({{sink}}, Level::Info, wallClockMs, collect);
        logs.logger("x").info("first");
        logs.flush();
        assert(out.str() == "INFO:first\n");  // flush waited for the writer
        out.str("");
        writeFromThreads(logs, 8, 100);
        logs.close();
        checkComplete(out.str(), 8, 100);  // closing wrote everything
        assert(problems.empty());
        logs.logger("x").info("too late");
        assert(problems.at(0) == "log sink is closed");
    }  // the destructor closes a second time, which is harmless

    // Drop: the writer is stuck on m0 and the buffer holds m1 and m2.
    {
        auto gated = std::make_shared<GatedSink>();
        auto sink = std::make_shared<AsyncSink>(gated, 2, WhenFull::Drop, collect);
        LogSystem logs({{sink}}, Level::Info, wallClockMs, collect);
        Logger log = logs.logger("x");
        log.info("m0");
        gated->entered.get_future().wait();
        for (int i = 1; i <= 5; ++i) log.info("m" + std::to_string(i));
        assert(sink->dropped() == 3);
        std::thread important([&] { log.error("disk failing"); });  // waits for room instead of being dropped
        gated->gate.set_value();
        important.join();
        logs.close();
        assert(gated->messages == (std::vector<std::string>{"m0", "m1", "m2", "disk failing"}));
        assert(sink->dropped() == 3);
    }

    // A failing sink behind the asynchronous one: the writer survives, and flush does not hang.
    {
        problems.clear();
        LogSystem logs({{std::make_shared<AsyncSink>(std::make_shared<BrokenSink>(), 2, WhenFull::Block, collect)}});
        for (int i = 0; i < 5; ++i) logs.logger("x").info("lost");
        logs.flush();
        std::lock_guard<std::mutex> lock(problemsMutex);
        assert(problems.size() == 5);
    }
}
```

## Concurrency considerations

- **Format first, lock second.** The lock in `StreamSink` covers a single write, so lines stay whole and threads wait less.
- **The writer never holds the buffer lock while writing.** Otherwise a slow disk would block callers even when there is room.
- **One writer per asynchronous sink** keeps the order. Two writers could swap records.
- **`flush` waits for a count, not for an empty buffer.** Under steady traffic the buffer may never be empty. `flush` notes how many records were accepted and waits until that many are finished.
- **A failed write still counts as finished.** If it did not, one full disk would make every later `flush` hang.
- **Shutdown order:** refuse new records, wake everybody, let the writer empty the buffer, join it, then close the wrapped sink. Callers blocked on a full buffer get an error, which is reported.
- **`on_error` must not log to the same system.** Called from the writer with a full buffer, it would wait for itself.
- **Python threads.** The writer is a daemon thread, so forgetting `close` cannot hang the program, but it does lose the buffered records. Use `with`, or register `close` with `atexit`.
- **A hard kill loses the buffer.** No in-process design avoids that. Send records that must survive to a synchronous sink.

## Likely extensions

| Request | How the design takes it |
|---|---|
| File rotation | A `RotatingFileSink` that checks size or date inside its own lock |
| JSON output | A new formatter. The fields are already structured |
| Levels per logger, such as `db.pool` | A map from name prefix to level, looked up when `logger(name)` is created. Longest prefix wins |
| Request ID on every line | Read a context variable or thread-local in `publish`, *before* the record changes thread |
| Hide passwords and card numbers | A filter step between `publish` and the routes, so no sink sees the secret |
| Say in the log that records were dropped | The writer adds "37 records dropped" when it catches up |
| Higher throughput | The writer swaps the whole buffer for an empty one and writes a batch per lock |
| Sampling | A wrapper sink, like `AsyncSink` |

## What a senior candidate says

> "Asynchronous logging does not make a slow disk fast. It absorbs a burst. If the disk stays slower than the application, I either slow the application or lose records, so I ask which one the product prefers. I also export the dropped count as a metric."

## Rubric

- Separates logger, sink, formatter and record, and can add a sink without editing the others
- Filters by level before doing expensive work
- Keeps lines whole with several threads
- Adds asynchronous writing as a wrapper with a bounded buffer
- States the policy for a full buffer and counts what is dropped
- Drains on shutdown in the right order, and says what a hard kill loses
- Isolates failures: one broken sink harms neither the caller nor the other sinks
- Tests a full buffer with a gate instead of sleeping

## Sources

- [Python: logging.handlers, QueueHandler and QueueListener](https://docs.python.org/3/library/logging.handlers.html)
- [Python: threading, daemon threads](https://docs.python.org/3/library/threading.html)
- [Log4j 2: configuration properties, including the queue-full policy](https://logging.apache.org/log4j/2.x/manual/systemproperties.html)
- [Log4j 2: asynchronous loggers](https://logging.apache.org/log4j/2.x/manual/async)
