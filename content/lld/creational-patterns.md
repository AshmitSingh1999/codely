# Factory, Builder and Singleton

Creational patterns answer one question: who decides which object to make, and how is it made valid? Use them when construction involves a *decision* (factory), many *optional parts* (builder), or a *single shared instance* (singleton, usually best avoided).

| Situation | Choose |
|---|---|
| The type depends on config or input | Factory |
| Many optional fields or rules across fields | Builder; in Python, keyword arguments first |
| One shared instance per process | Create it once in `main` and inject it |
| The constructor is already clear | Call the constructor |

## Factory: one place that knows the types

A notification service receives `"email"` or `"sms"` from user preferences. Without a factory, that `if` chain is copied into every caller. A registry maps names to creators, so adding a channel means registering it at startup and editing nothing else.

This version is a *simple factory* with a registry. The classic *Factory Method* instead lets subclasses override a creation method; it fits frameworks where users extend a base class. Say which one you mean.

```python
from collections.abc import Callable
from typing import Protocol


class Channel(Protocol):
    def send(self, to: str, text: str) -> str: ...


class Email:
    def __init__(self, sender: str) -> None:
        self._sender = sender

    def send(self, to: str, text: str) -> str:
        return f"email {self._sender}->{to}: {text}"


class Sms:
    MAX_LENGTH = 160

    def send(self, to: str, text: str) -> str:
        return f"sms {to}: {text[:self.MAX_LENGTH]}"


class ChannelFactory:
    def __init__(self) -> None:
        self._creators: dict[str, Callable[[], Channel]] = {}

    def register(self, name: str, creator: Callable[[], Channel]) -> None:
        if name in self._creators:
            raise ValueError(f"{name} is already registered")
        self._creators[name] = creator

    def create(self, name: str) -> Channel:
        if name not in self._creators:
            raise ValueError(f"unknown channel: {name}")
        return self._creators[name]()


factory = ChannelFactory()
factory.register("email", lambda: Email("noreply@shop.test"))
factory.register("sms", Sms)

assert factory.create("email").send("a@x.test", "hi") == "email noreply@shop.test->a@x.test: hi"
assert factory.create("sms").send("+91", "x" * 200) == "sms +91: " + "x" * 160
try:
    factory.create("pigeon")
    raise AssertionError("expected a failure")
except ValueError as error:
    assert "pigeon" in str(error)
```

```cpp
#include <cassert>
#include <functional>
#include <memory>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <utility>

struct Channel {
    virtual ~Channel() = default;
    virtual std::string send(const std::string& to, const std::string& text) = 0;
};

class Email : public Channel {
public:
    explicit Email(std::string sender) : sender_(std::move(sender)) {}
    std::string send(const std::string& to, const std::string& text) override {
        return "email " + sender_ + "->" + to + ": " + text;
    }

private:
    std::string sender_;
};

class Sms : public Channel {
public:
    std::string send(const std::string& to, const std::string& text) override {
        return "sms " + to + ": " + text.substr(0, kMaxLength);
    }

private:
    static constexpr std::size_t kMaxLength = 160;
};

class ChannelFactory {
public:
    using Creator = std::function<std::unique_ptr<Channel>()>;

    void add(const std::string& name, Creator creator) {
        if (!creators_.emplace(name, std::move(creator)).second)
            throw std::invalid_argument(name + " is already registered");
    }
    std::unique_ptr<Channel> create(const std::string& name) const {
        auto it = creators_.find(name);
        if (it == creators_.end()) throw std::invalid_argument("unknown channel: " + name);
        return it->second();
    }

private:
    std::unordered_map<std::string, Creator> creators_;
};

int main() {
    ChannelFactory factory;
    factory.add("email", [] { return std::make_unique<Email>("noreply@shop.test"); });
    factory.add("sms", [] { return std::make_unique<Sms>(); });

    assert(factory.create("email")->send("a@x.test", "hi") == "email noreply@shop.test->a@x.test: hi");
    assert(factory.create("sms")->send("+91", std::string(200, 'x')) == "sms +91: " + std::string(160, 'x'));
    bool threw = false;
    try {
        factory.create("pigeon");
    } catch (const std::invalid_argument&) {
        threw = true;
    }
    assert(threw);
}
```

Returning `unique_ptr` states that the caller owns the result. An `enum` with a `switch` is a fine alternative when the set of types is closed, because the compiler can warn about a missing case.

## Builder: collect parts, validate once

A payment request has an amount, currency, optional description, optional metadata, and a rule that ties fields together: instalments need a minimum amount. `build()` checks everything and returns an immutable object, so a half-built request never escapes.

Python already has keyword arguments and dataclasses with `__post_init__`, which cover most cases. A builder earns its place when parts arrive step by step from different code. It is more useful in C++17, which has no named arguments.

```python
from dataclasses import dataclass, field
from types import MappingProxyType
from collections.abc import Mapping


@dataclass(frozen=True)
class PaymentRequest:
    amount_minor: int
    currency: str
    instalments: int = 1
    metadata: Mapping[str, str] = field(default_factory=lambda: MappingProxyType({}))


class PaymentRequestBuilder:
    MIN_INSTALMENT_AMOUNT = 300_000

    def __init__(self, amount_minor: int, currency: str) -> None:
        self._amount = amount_minor
        self._currency = currency
        self._instalments = 1
        self._metadata: dict[str, str] = {}

    def instalments(self, count: int) -> "PaymentRequestBuilder":
        self._instalments = count
        return self

    def tag(self, key: str, value: str) -> "PaymentRequestBuilder":
        self._metadata[key] = value
        return self

    def build(self) -> PaymentRequest:
        if self._amount <= 0:
            raise ValueError("amount must be positive")
        if self._instalments < 1:
            raise ValueError("instalments must be at least 1")
        if self._instalments > 1 and self._amount < self.MIN_INSTALMENT_AMOUNT:
            raise ValueError("amount too small for instalments")
        return PaymentRequest(self._amount, self._currency, self._instalments,
                              MappingProxyType(dict(self._metadata)))


builder = PaymentRequestBuilder(600_000, "INR").instalments(6).tag("order", "o1")
request = builder.build()
builder.tag("order", "changed later")
assert request.instalments == 6
assert request.metadata["order"] == "o1"  # the built object is independent

try:
    PaymentRequestBuilder(100, "INR").instalments(3).build()
    raise AssertionError("expected a failure")
except ValueError as error:
    assert "too small" in str(error)
```

```cpp
#include <cassert>
#include <map>
#include <stdexcept>
#include <string>
#include <utility>

class PaymentRequest {
public:
    class Builder;
    long long amountMinor() const { return amountMinor_; }
    int instalments() const { return instalments_; }
    const std::map<std::string, std::string>& metadata() const { return metadata_; }

private:
    PaymentRequest() = default;  // only Builder can create one
    long long amountMinor_ = 0;
    std::string currency_;
    int instalments_ = 1;
    std::map<std::string, std::string> metadata_;
};

class PaymentRequest::Builder {
public:
    Builder(long long amountMinor, std::string currency) {
        draft_.amountMinor_ = amountMinor;
        draft_.currency_ = std::move(currency);
    }
    Builder& instalments(int count) {
        draft_.instalments_ = count;
        return *this;
    }
    Builder& tag(const std::string& key, const std::string& value) {
        draft_.metadata_[key] = value;
        return *this;
    }
    PaymentRequest build() const {
        if (draft_.amountMinor_ <= 0) throw std::invalid_argument("amount must be positive");
        if (draft_.instalments_ < 1) throw std::invalid_argument("instalments must be at least 1");
        if (draft_.instalments_ > 1 && draft_.amountMinor_ < kMinInstalmentAmount)
            throw std::invalid_argument("amount too small for instalments");
        return draft_;  // a copy, so later builder calls cannot change it
    }

private:
    static constexpr long long kMinInstalmentAmount = 300000;
    PaymentRequest draft_;
};

int main() {
    PaymentRequest::Builder builder(600000, "INR");
    builder.instalments(6).tag("order", "o1");
    PaymentRequest request = builder.build();
    builder.tag("order", "changed later");
    assert(request.amountMinor() == 600000 && request.instalments() == 6);
    assert(request.metadata().at("order") == "o1");  // the built object is independent

    bool threw = false;
    try {
        PaymentRequest::Builder(100, "INR").instalments(3).build();
    } catch (const std::invalid_argument&) {
        threw = true;
    }
    assert(threw);
}
```

## Singleton: know it, then prefer injection

A singleton mixes two ideas: "there is one" and "anyone can reach it". The first is often reasonable. The second hides dependencies, lets state leak between tests, and makes a second instance painful when someone needs one per tenant.

If asked for one, get the thread safety right. In C++11 and later a function-local static is initialised exactly once even under concurrent calls. In Python, creating it lazily is a check-then-act race, so use a lock, or simply create a module-level object at import.

```python
import threading


class TicketIds:
    _instance: "TicketIds | None" = None
    _create_lock = threading.Lock()

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._last = 0

    @classmethod
    def shared(cls) -> "TicketIds":
        with cls._create_lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    def next(self) -> int:
        with self._lock:
            self._last += 1
            return self._last


class EntryGate:
    """Takes the generator as an argument, so tests can pass a fresh one."""

    def __init__(self, ids: TicketIds) -> None:
        self._ids = ids

    def issue(self) -> str:
        return f"T{self._ids.next()}"


seen: list[TicketIds] = []
threads = [threading.Thread(target=lambda: seen.append(TicketIds.shared())) for _ in range(8)]
for t in threads:
    t.start()
for t in threads:
    t.join()
assert len(seen) == 8 and all(s is seen[0] for s in seen)

gate = EntryGate(TicketIds())  # isolated from the shared instance
assert [gate.issue(), gate.issue()] == ["T1", "T2"]
assert TicketIds.shared().next() == 1
```

```cpp
#include <atomic>
#include <cassert>
#include <string>
#include <thread>
#include <vector>

class TicketIds {
public:
    TicketIds() = default;
    TicketIds(const TicketIds&) = delete;
    TicketIds& operator=(const TicketIds&) = delete;

    static TicketIds& shared() {
        static TicketIds instance;  // initialised once, even with concurrent callers
        return instance;
    }
    int next() { return ++last_; }

private:
    std::atomic<int> last_{0};
};

// Takes the generator as an argument, so tests can pass a fresh one.
class EntryGate {
public:
    explicit EntryGate(TicketIds& ids) : ids_(ids) {}
    std::string issue() { return "T" + std::to_string(ids_.next()); }

private:
    TicketIds& ids_;
};

int main() {
    std::vector<TicketIds*> seen(8);
    std::vector<std::thread> threads;
    for (int i = 0; i < 8; ++i) threads.emplace_back([&seen, i] { seen[i] = &TicketIds::shared(); });
    for (auto& t : threads) t.join();
    for (auto* s : seen) assert(s == seen[0]);

    TicketIds fresh;  // isolated from the shared instance
    EntryGate gate(fresh);
    assert(gate.issue() == "T1");
    assert(gate.issue() == "T2");
    assert(TicketIds::shared().next() == 1);
}
```

This constructor is public so that tests can create their own instance. A strict singleton hides it, and loses that.

Remember the scope: a singleton is one per *process*. Ten servers mean ten of them. IDs unique across servers need a database sequence, allocated ranges, or IDs that include the machine.

## What a senior candidate says

> "There will be one connection pool, but I will create it in `main` and pass it in. One instance is a deployment decision, not something the class should enforce."

> "I am using a factory because the channel comes from user preferences at runtime. If it were fixed, I would construct it directly."

## Common mistakes

- A factory with one product and no expected second.
- A builder that validates nothing, which is only a longer constructor.
- Returning a raw owning pointer from a C++ factory.
- Double-checked locking written by hand, without atomics, instead of a local static.
- Making services singletons just to avoid passing arguments.

## Rubric

- Explains the decision or complexity that justifies the pattern
- Distinguishes a simple factory from Factory Method
- Adds a new product without editing existing callers
- Validates cross-field rules in one place and returns an immutable object
- Expresses ownership clearly in C++
- Implements a thread-safe singleton and explains why it is safe
- Names the drawbacks of singletons and offers injection instead

## Sources

- [Refactoring.Guru: Factory Method](https://refactoring.guru/design-patterns/factory-method)
- [Refactoring.Guru: Builder](https://refactoring.guru/design-patterns/builder)
- [Refactoring.Guru: Singleton](https://refactoring.guru/design-patterns/singleton)
- [cppreference: static block variables](https://en.cppreference.com/w/cpp/language/storage_duration)
- [C++ Core Guidelines: I.3 avoid singletons](https://isocpp.github.io/CppCoreGuidelines/CppCoreGuidelines)
