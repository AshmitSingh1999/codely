# Strategy, Observer, State and Command

Behavioural patterns decide who does what, and when. In interviews they appear as requirements in disguise.

| You hear | Pattern | What becomes an object |
|---|---|---|
| "Weekend pricing may differ" | Strategy | An algorithm |
| "When an order is paid, tell inventory and email" | Observer | A reaction |
| "You cannot refund before capture" | State | A stage in a lifecycle |
| "Support undo, or run it later" | Command | A request |

## Strategy: swap an algorithm

Parking fees vary by policy. The ticket should not know how fees work, so the caller supplies a pricing rule. When a strategy is a single method, a plain function is enough. Use a class when it carries configuration.

```python
from collections.abc import Callable
from dataclasses import dataclass

Pricing = Callable[[int], int]  # minutes parked -> fee in minor units


def flat(fee: int) -> Pricing:
    return lambda minutes: fee


@dataclass(frozen=True)
class Hourly:
    rate: int
    free_minutes: int = 0

    def __call__(self, minutes: int) -> int:
        billable = max(0, minutes - self.free_minutes)
        return -(-billable // 60) * self.rate  # round up to whole hours


@dataclass(frozen=True)
class Capped:
    inner: Pricing
    maximum: int

    def __call__(self, minutes: int) -> int:
        return min(self.inner(minutes), self.maximum)


@dataclass(frozen=True)
class Ticket:
    entered_minute: int

    def fee(self, now_minute: int, pricing: Pricing) -> int:
        if now_minute < self.entered_minute:
            raise ValueError("exit is before entry")
        return pricing(now_minute - self.entered_minute)


ticket = Ticket(entered_minute=100)
hourly = Hourly(rate=4000, free_minutes=15)
assert ticket.fee(115, hourly) == 0
assert ticket.fee(116, hourly) == 4000
assert ticket.fee(100 + 15 + 61, hourly) == 8000
assert ticket.fee(100 + 1440, Capped(hourly, 30_000)) == 30_000
assert ticket.fee(500, flat(5000)) == 5000
```

```cpp
#include <algorithm>
#include <cassert>
#include <functional>
#include <stdexcept>
#include <utility>

using Pricing = std::function<long long(int minutes)>;

Pricing flat(long long fee) {
    return [fee](int) { return fee; };
}

struct Hourly {
    long long rate;
    int freeMinutes = 0;
    long long operator()(int minutes) const {
        int billable = std::max(0, minutes - freeMinutes);
        return (billable + 59) / 60 * rate;  // round up to whole hours
    }
};

Pricing capped(Pricing inner, long long maximum) {
    return [inner = std::move(inner), maximum](int minutes) { return std::min(inner(minutes), maximum); };
}

struct Ticket {
    int enteredMinute;
    long long fee(int nowMinute, const Pricing& pricing) const {
        if (nowMinute < enteredMinute) throw std::invalid_argument("exit is before entry");
        return pricing(nowMinute - enteredMinute);
    }
};

int main() {
    Ticket ticket{100};
    Hourly hourly{4000, 15};
    assert(ticket.fee(115, hourly) == 0);
    assert(ticket.fee(116, hourly) == 4000);
    assert(ticket.fee(100 + 15 + 61, hourly) == 8000);
    assert(ticket.fee(100 + 1440, capped(hourly, 30000)) == 30000);
    assert(ticket.fee(500, flat(5000)) == 5000);
}
```

Time is a parameter rather than a clock read inside the class, which is what makes the boundaries (15 and 16 minutes) easy to test.

## Observer: announce, do not call

When an order is paid, inventory, email and analytics all react. If `Order` calls each one, every new reaction edits `Order`. Instead it publishes an event and listeners subscribe.

Settle three questions before writing it:

1. If one listener fails, do the others still run? Here, yes, and the errors are returned.
2. May a listener unsubscribe while being notified? Here, yes, because we iterate over a copy.
3. Is order guaranteed? Do not let listeners depend on it. If B must follow A, call them in sequence explicitly.

```python
from collections.abc import Callable
from dataclasses import dataclass


@dataclass(frozen=True)
class OrderPaid:
    order_id: str
    amount_minor: int


Listener = Callable[[OrderPaid], None]


class OrderEvents:
    def __init__(self) -> None:
        self._listeners: dict[int, Listener] = {}
        self._next_id = 0

    def subscribe(self, listener: Listener) -> Callable[[], None]:
        """Returns a function that cancels the subscription."""
        key = self._next_id
        self._next_id += 1
        self._listeners[key] = listener

        def cancel() -> None:
            self._listeners.pop(key, None)

        return cancel

    def publish(self, event: OrderPaid) -> list[Exception]:
        errors: list[Exception] = []
        for listener in list(self._listeners.values()):
            try:
                listener(event)
            except Exception as error:  # one bad listener must not stop the rest
                errors.append(error)
        return errors


events = OrderEvents()
emails: list[str] = []
revenue: list[int] = []


def broken(event: OrderPaid) -> None:
    raise RuntimeError("inventory is down")


stop_email = events.subscribe(lambda e: emails.append(e.order_id))
events.subscribe(broken)
events.subscribe(lambda e: revenue.append(e.amount_minor))

errors = events.publish(OrderPaid("o1", 500))
assert emails == ["o1"] and revenue == [500]
assert [str(e) for e in errors] == ["inventory is down"]

stop_email()
stop_email()  # safe to call twice
events.publish(OrderPaid("o2", 700))
assert emails == ["o1"] and revenue == [500, 700]
```

```cpp
#include <cassert>
#include <exception>
#include <functional>
#include <map>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

struct OrderPaid {
    std::string orderId;
    long long amountMinor;
};

class OrderEvents {
public:
    using Listener = std::function<void(const OrderPaid&)>;

    int subscribe(Listener listener) {
        int id = nextId_++;
        listeners_.emplace(id, std::move(listener));
        return id;
    }
    void unsubscribe(int id) { listeners_.erase(id); }

    std::vector<std::string> publish(const OrderPaid& event) {
        std::vector<std::string> errors;
        auto snapshot = listeners_;  // a listener may unsubscribe during the loop
        for (auto& [id, listener] : snapshot) {
            try {
                listener(event);
            } catch (const std::exception& error) {  // one bad listener must not stop the rest
                errors.push_back(error.what());
            }
        }
        return errors;
    }

private:
    std::map<int, Listener> listeners_;
    int nextId_ = 0;
};

int main() {
    OrderEvents events;
    std::vector<std::string> emails;
    std::vector<long long> revenue;

    int emailId = events.subscribe([&](const OrderPaid& e) { emails.push_back(e.orderId); });
    events.subscribe([](const OrderPaid&) { throw std::runtime_error("inventory is down"); });
    events.subscribe([&](const OrderPaid& e) { revenue.push_back(e.amountMinor); });

    auto errors = events.publish({"o1", 500});
    assert(emails == std::vector<std::string>{"o1"});
    assert(revenue == std::vector<long long>{500});
    assert(errors == std::vector<std::string>{"inventory is down"});

    events.unsubscribe(emailId);
    events.unsubscribe(emailId);  // safe to call twice
    events.publish({"o2", 700});
    assert(emails.size() == 1);
    assert((revenue == std::vector<long long>{500, 700}));
}
```

Two hazards to mention. Forgotten subscriptions keep objects alive in Python and leave dangling references in C++. Also, this runs in one process: if it crashes after payment, the reactions are lost. Across services, use a durable queue fed by an outbox.

## State: make illegal moves impossible

A payment moves created -> authorised -> captured -> refunded, or is cancelled before capture. With boolean flags you can represent nonsense such as `captured and cancelled`. With State, each stage is an object that allows only its own moves.

```mermaid
flowchart LR
  C["Created"] -->|"authorise"| A["Authorised"]
  A -->|"capture"| P["Captured"]
  P -->|"refund"| R["Refunded"]
  C -->|"cancel"| X["Cancelled"]
  A -->|"cancel"| X
```

```python
class IllegalMove(Exception):
    pass


class PaymentState:
    """By default every move is illegal; each state overrides what it allows."""

    @property
    def name(self) -> str:
        return type(self).__name__

    def authorise(self, payment: "Payment") -> "PaymentState":
        raise IllegalMove(f"cannot authorise when {self.name}")

    def capture(self, payment: "Payment") -> "PaymentState":
        raise IllegalMove(f"cannot capture when {self.name}")

    def refund(self, payment: "Payment") -> "PaymentState":
        raise IllegalMove(f"cannot refund when {self.name}")

    def cancel(self, payment: "Payment") -> "PaymentState":
        raise IllegalMove(f"cannot cancel when {self.name}")


class Created(PaymentState):
    def authorise(self, payment: "Payment") -> PaymentState:
        return Authorised()

    def cancel(self, payment: "Payment") -> PaymentState:
        return Cancelled()


class Authorised(PaymentState):
    def capture(self, payment: "Payment") -> PaymentState:
        payment.settled_minor += payment.amount_minor
        return Captured()

    def cancel(self, payment: "Payment") -> PaymentState:
        return Cancelled()


class Captured(PaymentState):
    def refund(self, payment: "Payment") -> PaymentState:
        payment.settled_minor -= payment.amount_minor
        return Refunded()


class Refunded(PaymentState):
    pass


class Cancelled(PaymentState):
    pass


class Payment:
    def __init__(self, amount_minor: int) -> None:
        self.amount_minor = amount_minor
        self.settled_minor = 0
        self._state: PaymentState = Created()

    @property
    def status(self) -> str:
        return self._state.name

    def authorise(self) -> None:
        self._state = self._state.authorise(self)

    def capture(self) -> None:
        self._state = self._state.capture(self)

    def refund(self) -> None:
        self._state = self._state.refund(self)

    def cancel(self) -> None:
        self._state = self._state.cancel(self)


payment = Payment(500)
try:
    payment.capture()
    raise AssertionError("expected a failure")
except IllegalMove as error:
    assert str(error) == "cannot capture when Created"
assert payment.status == "Created"  # a rejected move changes nothing

payment.authorise()
payment.capture()
assert (payment.status, payment.settled_minor) == ("Captured", 500)
payment.refund()
assert (payment.status, payment.settled_minor) == ("Refunded", 0)
```

```cpp
#include <cassert>
#include <memory>
#include <stdexcept>
#include <string>

struct IllegalMove : std::logic_error {
    using std::logic_error::logic_error;
};

struct Ledger {
    long long amountMinor;
    long long settledMinor = 0;
};

class PaymentState;
using StatePtr = std::unique_ptr<PaymentState>;

// By default every move is illegal; each state overrides what it allows.
class PaymentState {
public:
    virtual ~PaymentState() = default;
    virtual std::string name() const = 0;
    virtual StatePtr authorise(Ledger&) { return reject("authorise"); }
    virtual StatePtr capture(Ledger&) { return reject("capture"); }
    virtual StatePtr refund(Ledger&) { return reject("refund"); }
    virtual StatePtr cancel(Ledger&) { return reject("cancel"); }

private:
    StatePtr reject(const std::string& move) const { throw IllegalMove("cannot " + move + " when " + name()); }
};

struct Refunded : PaymentState {
    std::string name() const override { return "Refunded"; }
};

struct Cancelled : PaymentState {
    std::string name() const override { return "Cancelled"; }
};

struct Captured : PaymentState {
    std::string name() const override { return "Captured"; }
    StatePtr refund(Ledger& ledger) override {
        ledger.settledMinor -= ledger.amountMinor;
        return std::make_unique<Refunded>();
    }
};

struct Authorised : PaymentState {
    std::string name() const override { return "Authorised"; }
    StatePtr capture(Ledger& ledger) override {
        ledger.settledMinor += ledger.amountMinor;
        return std::make_unique<Captured>();
    }
    StatePtr cancel(Ledger&) override { return std::make_unique<Cancelled>(); }
};

struct Created : PaymentState {
    std::string name() const override { return "Created"; }
    StatePtr authorise(Ledger&) override { return std::make_unique<Authorised>(); }
    StatePtr cancel(Ledger&) override { return std::make_unique<Cancelled>(); }
};

class Payment {
public:
    explicit Payment(long long amountMinor) : ledger_{amountMinor}, state_(std::make_unique<Created>()) {}
    std::string status() const { return state_->name(); }
    long long settledMinor() const { return ledger_.settledMinor; }
    void authorise() { state_ = state_->authorise(ledger_); }
    void capture() { state_ = state_->capture(ledger_); }
    void refund() { state_ = state_->refund(ledger_); }
    void cancel() { state_ = state_->cancel(ledger_); }

private:
    Ledger ledger_;
    StatePtr state_;
};

int main() {
    Payment payment(500);
    std::string message;
    try {
        payment.capture();
    } catch (const IllegalMove& error) {
        message = error.what();
    }
    assert(message == "cannot capture when Created");
    assert(payment.status() == "Created");  // a rejected move changes nothing

    payment.authorise();
    payment.capture();
    assert(payment.status() == "Captured" && payment.settledMinor() == 500);
    payment.refund();
    assert(payment.status() == "Refunded" && payment.settledMinor() == 0);
}
```

If states only restrict moves and carry little behaviour, an enum plus a table of allowed transitions is shorter and easier to store in a database. Offer that first; choose classes when each state behaves differently.

**State or Strategy?** The structure is nearly the same. With Strategy the caller picks the algorithm and strategies do not know each other. With State the object moves itself, and states know which states come next.

## Command: a request you can keep

Turning "add 2 pens" into an object lets you undo it, queue it, log it or retry it. Here a cart supports undo and redo. Each command records what it needs to reverse itself.

```python
from typing import Protocol


class Cart:
    def __init__(self) -> None:
        self.quantities: dict[str, int] = {}

    def set_quantity(self, sku: str, quantity: int) -> None:
        if quantity < 0:
            raise ValueError("quantity cannot be negative")
        if quantity == 0:
            self.quantities.pop(sku, None)
        else:
            self.quantities[sku] = quantity


class Command(Protocol):
    def execute(self) -> None: ...
    def undo(self) -> None: ...


class SetQuantity:
    def __init__(self, cart: Cart, sku: str, quantity: int) -> None:
        self._cart = cart
        self._sku = sku
        self._quantity = quantity
        self._previous = 0

    def execute(self) -> None:
        self._previous = self._cart.quantities.get(self._sku, 0)
        self._cart.set_quantity(self._sku, self._quantity)

    def undo(self) -> None:
        self._cart.set_quantity(self._sku, self._previous)


class History:
    def __init__(self) -> None:
        self._done: list[Command] = []
        self._undone: list[Command] = []

    def run(self, command: Command) -> None:
        command.execute()  # recorded only if this succeeds
        self._done.append(command)
        self._undone.clear()  # a new action ends the old redo path

    def undo(self) -> bool:
        if not self._done:
            return False
        command = self._done.pop()
        command.undo()
        self._undone.append(command)
        return True

    def redo(self) -> bool:
        if not self._undone:
            return False
        command = self._undone.pop()
        command.execute()
        self._done.append(command)
        return True


cart, history = Cart(), History()
history.run(SetQuantity(cart, "pen", 2))
history.run(SetQuantity(cart, "pen", 5))
assert history.undo() and cart.quantities == {"pen": 2}
assert history.redo() and cart.quantities == {"pen": 5}
assert history.undo() and history.undo() and cart.quantities == {}
assert not history.undo()

history.run(SetQuantity(cart, "book", 1))
assert not history.redo()
```

```cpp
#include <cassert>
#include <map>
#include <memory>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

class Cart {
public:
    void setQuantity(const std::string& sku, int quantity) {
        if (quantity < 0) throw std::invalid_argument("quantity cannot be negative");
        if (quantity == 0) quantities_.erase(sku);
        else quantities_[sku] = quantity;
    }
    int quantity(const std::string& sku) const {
        auto it = quantities_.find(sku);
        return it == quantities_.end() ? 0 : it->second;
    }

private:
    std::map<std::string, int> quantities_;
};

struct Command {
    virtual ~Command() = default;
    virtual void execute() = 0;
    virtual void undo() = 0;
};

class SetQuantity : public Command {
public:
    SetQuantity(Cart& cart, std::string sku, int quantity) : cart_(cart), sku_(std::move(sku)), quantity_(quantity) {}
    void execute() override {
        previous_ = cart_.quantity(sku_);
        cart_.setQuantity(sku_, quantity_);
    }
    void undo() override { cart_.setQuantity(sku_, previous_); }

private:
    Cart& cart_;
    std::string sku_;
    int quantity_;
    int previous_ = 0;
};

class History {
public:
    void run(std::unique_ptr<Command> command) {
        command->execute();  // recorded only if this succeeds
        done_.push_back(std::move(command));
        undone_.clear();  // a new action ends the old redo path
    }
    bool undo() {
        if (done_.empty()) return false;
        done_.back()->undo();
        undone_.push_back(std::move(done_.back()));
        done_.pop_back();
        return true;
    }
    bool redo() {
        if (undone_.empty()) return false;
        undone_.back()->execute();
        done_.push_back(std::move(undone_.back()));
        undone_.pop_back();
        return true;
    }

private:
    std::vector<std::unique_ptr<Command>> done_, undone_;
};

int main() {
    Cart cart;
    History history;
    history.run(std::make_unique<SetQuantity>(cart, "pen", 2));
    history.run(std::make_unique<SetQuantity>(cart, "pen", 5));
    assert(history.undo() && cart.quantity("pen") == 2);
    assert(history.redo() && cart.quantity("pen") == 5);
    assert(history.undo() && history.undo() && cart.quantity("pen") == 0);
    assert(!history.undo());

    history.run(std::make_unique<SetQuantity>(cart, "book", 1));
    assert(!history.redo());
}
```

Some actions cannot be undone, only compensated. You cannot unsend an email or erase a charge; you send a correction or record a refund. Commands placed on a queue may run twice, so give them an ID and make execution idempotent. Limit history length to bound memory.

## What a senior candidate says

> "Pricing changes with the business, so it is a strategy. The ticket has two states, open and paid, so I will use an enum. State classes would be more code than the rule deserves."

Naming a pattern you chose *not* to use, with the reason, is often stronger evidence than using one.

## Common mistakes

- Calling something a strategy while the context still checks its type.
- Publishing an event before the change it describes has been saved.
- Holding a lock while calling listeners, which invites deadlock.
- State classes with a separate `status` string that can disagree.
- Storing only the new value in a command, so undo is impossible.

## Rubric

- Maps each requirement to a pattern, or explains why none is needed
- Adds a pricing rule without editing the caller
- Decides how listener failure, ordering and unsubscribing work
- Makes illegal transitions fail without changing state
- Explains State versus Strategy by who drives the change
- Handles undo, redo and the end of the redo path correctly
- Separates true undo from compensation

## Sources

- [Refactoring.Guru: State](https://refactoring.guru/design-patterns/state)
- [Refactoring.Guru: Observer](https://refactoring.guru/design-patterns/observer)
- [Refactoring.Guru: Command](https://refactoring.guru/design-patterns/command)
- [Baeldung: State versus Strategy](https://www.baeldung.com/cs/design-state-pattern-vs-strategy-pattern)
