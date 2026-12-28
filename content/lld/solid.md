# SOLID and composition over inheritance

SOLID is five habits for keeping change cheap. In an interview nobody wants the acronym recited. They want to see a new requirement land as one new class instead of edits in six places.

| Principle | Working question | Smell |
|---|---|---|
| Single responsibility | Who would ask for this class to change? | Tax rules and email formatting in one class |
| Open-closed | Can I add a variant without editing tested code? | An `if type ==` chain that grows every sprint |
| Liskov substitution | Does every subtype keep the parent's promises? | An override that raises "not supported" |
| Interface segregation | Does a caller see only what it uses? | Test doubles full of empty methods |
| Dependency inversion | Does the business rule depend on a vendor? | `StripeClient()` created inside checkout |

## Responsibilities and injected dependencies

Checkout decides the *order* of steps. How to charge and how to send a receipt belong to someone else, so checkout receives them from outside. That gives you single responsibility, open-closed and dependency inversion together, and lets a test run with no network.

```python
from typing import Protocol


class PaymentGateway(Protocol):
    def charge(self, order_id: str, amount_minor: int) -> bool: ...


class ReceiptSender(Protocol):
    def send(self, order_id: str, amount_minor: int) -> None: ...


class Checkout:
    def __init__(self, gateway: PaymentGateway, receipts: ReceiptSender) -> None:
        self._gateway = gateway
        self._receipts = receipts

    def pay(self, order_id: str, amount_minor: int) -> bool:
        if amount_minor <= 0:
            raise ValueError("amount must be positive")
        if not self._gateway.charge(order_id, amount_minor):
            return False
        self._receipts.send(order_id, amount_minor)
        return True


class FakeGateway:
    def __init__(self, approve: bool) -> None:
        self.approve = approve
        self.charged: list[tuple[str, int]] = []

    def charge(self, order_id: str, amount_minor: int) -> bool:
        if self.approve:
            self.charged.append((order_id, amount_minor))
        return self.approve


class RecordingReceipts:
    def __init__(self) -> None:
        self.sent: list[str] = []

    def send(self, order_id: str, amount_minor: int) -> None:
        self.sent.append(f"{order_id}:{amount_minor}")


gateway, receipts = FakeGateway(approve=True), RecordingReceipts()
assert Checkout(gateway, receipts).pay("o1", 49900)
assert gateway.charged == [("o1", 49900)]
assert receipts.sent == ["o1:49900"]

declined = RecordingReceipts()
assert not Checkout(FakeGateway(approve=False), declined).pay("o2", 100)
assert declined.sent == []
```

```cpp
#include <cassert>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

struct PaymentGateway {
    virtual ~PaymentGateway() = default;
    virtual bool charge(const std::string& orderId, long long amountMinor) = 0;
};

struct ReceiptSender {
    virtual ~ReceiptSender() = default;
    virtual void send(const std::string& orderId, long long amountMinor) = 0;
};

class Checkout {
public:
    // Both dependencies must outlive Checkout.
    Checkout(PaymentGateway& gateway, ReceiptSender& receipts) : gateway_(gateway), receipts_(receipts) {}

    bool pay(const std::string& orderId, long long amountMinor) {
        if (amountMinor <= 0) throw std::invalid_argument("amount must be positive");
        if (!gateway_.charge(orderId, amountMinor)) return false;
        receipts_.send(orderId, amountMinor);
        return true;
    }

private:
    PaymentGateway& gateway_;
    ReceiptSender& receipts_;
};

struct FakeGateway : PaymentGateway {
    explicit FakeGateway(bool approve) : approve(approve) {}
    bool charge(const std::string& orderId, long long amountMinor) override {
        if (approve) charged.push_back({orderId, amountMinor});
        return approve;
    }
    bool approve;
    std::vector<std::pair<std::string, long long>> charged;
};

struct RecordingReceipts : ReceiptSender {
    void send(const std::string& orderId, long long amountMinor) override {
        sent.push_back(orderId + ":" + std::to_string(amountMinor));
    }
    std::vector<std::string> sent;
};

int main() {
    FakeGateway gateway(true);
    RecordingReceipts receipts;
    assert(Checkout(gateway, receipts).pay("o1", 49900));
    assert(gateway.charged.size() == 1 && gateway.charged[0].second == 49900);
    assert(receipts.sent == std::vector<std::string>{"o1:49900"});

    FakeGateway declining(false);
    RecordingReceipts none;
    assert(!Checkout(declining, none).pay("o2", 100));
    assert(none.sent.empty());
}
```

Money is an integer in minor units (paise, cents), because binary floating point cannot represent 0.10 exactly.

A follow-up to expect: "What if the receipt fails after the charge succeeds?" Do not report the payment as failed. Record that a receipt is due and send it asynchronously with retries.

## Subtypes must keep promises

Suppose `PaymentMethod` has `refund()`, and gift cards cannot be refunded. An override that throws compiles, but breaks every caller that trusted the base type. The interface is wrong, so split it: only refundable methods implement `Refundable`. This is Liskov substitution and interface segregation solving one problem.

```python
from abc import ABC, abstractmethod


class PaymentMethod(ABC):
    @abstractmethod
    def pay(self, amount_minor: int) -> str: ...


class Refundable(ABC):
    @abstractmethod
    def refund(self, payment_id: str) -> int: ...


class Card(PaymentMethod, Refundable):
    def __init__(self) -> None:
        self._payments: dict[str, int] = {}

    def pay(self, amount_minor: int) -> str:
        payment_id = f"card-{len(self._payments) + 1}"
        self._payments[payment_id] = amount_minor
        return payment_id

    def refund(self, payment_id: str) -> int:
        amount, self._payments[payment_id] = self._payments[payment_id], 0
        return amount


class GiftCard(PaymentMethod):
    def __init__(self, balance_minor: int) -> None:
        self.balance = balance_minor

    def pay(self, amount_minor: int) -> str:
        if amount_minor > self.balance:
            raise ValueError("insufficient balance")
        self.balance -= amount_minor
        return "gift-1"


class RefundDesk:
    def refund(self, method: Refundable, payment_id: str) -> int:
        return method.refund(payment_id)


card = Card()
payment = card.pay(2500)
desk = RefundDesk()
assert desk.refund(card, payment) == 2500
assert desk.refund(card, payment) == 0  # a repeated refund returns nothing

gift = GiftCard(1000)
gift.pay(400)
assert gift.balance == 600
assert not isinstance(gift, Refundable)
```

```cpp
#include <cassert>
#include <stdexcept>
#include <string>
#include <type_traits>
#include <unordered_map>
#include <utility>

struct PaymentMethod {
    virtual ~PaymentMethod() = default;
    virtual std::string pay(long long amountMinor) = 0;
};

struct Refundable {
    virtual ~Refundable() = default;
    virtual long long refund(const std::string& paymentId) = 0;
};

class Card : public PaymentMethod, public Refundable {
public:
    std::string pay(long long amountMinor) override {
        std::string id = "card-" + std::to_string(payments_.size() + 1);
        payments_[id] = amountMinor;
        return id;
    }
    long long refund(const std::string& paymentId) override {
        return std::exchange(payments_.at(paymentId), 0);
    }

private:
    std::unordered_map<std::string, long long> payments_;
};

class GiftCard : public PaymentMethod {
public:
    explicit GiftCard(long long balance) : balance_(balance) {}
    std::string pay(long long amountMinor) override {
        if (amountMinor > balance_) throw std::runtime_error("insufficient balance");
        balance_ -= amountMinor;
        return "gift-1";
    }
    long long balance() const { return balance_; }

private:
    long long balance_;
};

struct RefundDesk {
    long long refund(Refundable& method, const std::string& paymentId) { return method.refund(paymentId); }
};

int main() {
    Card card;
    std::string payment = card.pay(2500);
    RefundDesk desk;
    assert(desk.refund(card, payment) == 2500);
    assert(desk.refund(card, payment) == 0);  // a repeated refund returns nothing

    GiftCard gift(1000);
    gift.pay(400);
    assert(gift.balance() == 600);
    static_assert(!std::is_base_of_v<Refundable, GiftCard>);  // refund(gift) would not compile
}
```

C++ rejects `desk.refund(gift, ...)` at compile time. Python needs a type checker to catch it before running.

## Composition over inheritance

Notifications vary by channel (email, SMS) and by policy (plain, retrying, urgent). With inheritance you get `RetryingUrgentSmsNotification` and a class for every combination: 4 channels x 3 policies is 12 classes. With composition it is 4 + 3 = 7 parts combined at runtime.

```python
from collections.abc import Callable
from dataclasses import dataclass

Channel = Callable[[str, str], bool]  # (recipient, text) -> delivered


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int

    def run(self, action: Callable[[], bool]) -> bool:
        return any(action() for _ in range(self.attempts))


@dataclass
class Notifier:
    channel: Channel
    retry: RetryPolicy

    def notify(self, recipient: str, text: str) -> bool:
        return self.retry.run(lambda: self.channel(recipient, text))


class FlakySms:
    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.calls = 0

    def __call__(self, recipient: str, text: str) -> bool:
        self.calls += 1
        return self.calls > self.failures


sms = FlakySms(failures=2)
assert Notifier(sms, RetryPolicy(3)).notify("+91", "Your OTP is 1234")
assert sms.calls == 3

always_down = FlakySms(failures=99)
assert not Notifier(always_down, RetryPolicy(1)).notify("+91", "hi")
assert always_down.calls == 1
```

```cpp
#include <cassert>
#include <functional>
#include <string>
#include <utility>

using Channel = std::function<bool(const std::string& recipient, const std::string& text)>;

struct RetryPolicy {
    int attempts;
    bool run(const std::function<bool()>& action) const {
        for (int i = 0; i < attempts; ++i)
            if (action()) return true;
        return false;
    }
};

class Notifier {
public:
    Notifier(Channel channel, RetryPolicy retry) : channel_(std::move(channel)), retry_(retry) {}
    bool notify(const std::string& recipient, const std::string& text) const {
        return retry_.run([&] { return channel_(recipient, text); });
    }

private:
    Channel channel_;
    RetryPolicy retry_;
};

struct FlakySms {
    int failures;
    int calls = 0;
    bool send(const std::string&, const std::string&) { return ++calls > failures; }
};

int main() {
    FlakySms sms{2};
    Notifier patient([&](const std::string& r, const std::string& t) { return sms.send(r, t); }, RetryPolicy{3});
    assert(patient.notify("+91", "Your OTP is 1234"));
    assert(sms.calls == 3);

    FlakySms down{99};
    Notifier once([&](const std::string& r, const std::string& t) { return down.send(r, t); }, RetryPolicy{1});
    assert(!once.notify("+91", "hi"));
    assert(down.calls == 1);
}
```

Inheritance is still right for implementing an interface, or when a subtype truly is substitutable and the base class was designed to be extended. Avoid it when the only goal is to reuse some code.

## When not to apply SOLID

- One implementation, no test need, no expected variant: write the concrete class. You can extract an interface later.
- A two-branch `if` that has not changed in years is easier to read than two classes.
- "One reason to change" does not mean one method per class. Ten tiny classes always edited together are one responsibility split badly.

## What a senior candidate says

> "Pricing changes often and entry gates do not, so I will put an interface at pricing and keep the gate concrete. If a second gate type appears, extracting it is a small change."

This names the axis of change, spends flexibility there, and says what was left out.

## Common mistakes

- Reciting definitions without pointing to a line in your own design.
- An interface for every class, each with one implementation.
- Injecting a dependency but naming the vendor in the interface, such as `StripeToken`.
- Forgetting the virtual destructor in a C++ base class that is deleted through a base pointer.

## Rubric

- Identifies what is likely to change and puts the abstraction there
- Keeps business rules free of vendor and I/O details
- Injects dependencies and uses that in a test
- Recognises an override that throws as a broken contract
- Splits interfaces by what callers need
- Uses composition where two things vary independently
- Says where an abstraction is not worth it

## Sources

- [Wikipedia: SOLID](https://en.wikipedia.org/wiki/SOLID)
- [University of Waterloo CS 346: SOLID principles](https://student.cs.uwaterloo.ca/~cs346/1259/reference/software-design/solid-principles)
- [C++ Core Guidelines](https://isocpp.github.io/CppCoreGuidelines/CppCoreGuidelines)
