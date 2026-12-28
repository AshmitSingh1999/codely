# Decorator, Adapter, Facade and Composite

Structural patterns are about how objects are put together. Three of the four wrap something, so candidates mix them up. Ask what happens to the interface.

| Pattern | Interface | Purpose |
|---|---|---|
| Decorator | Same | Add behaviour, and stack several |
| Adapter | Converted to the one you need | Make something that does not fit usable |
| Facade | New and smaller | Hide a multi-step subsystem |
| Composite | Same for one item and a group | Treat a tree uniformly |
| Proxy | Same | Control access: lazy loading, permissions, remote calls |

Decorator and Proxy can look identical in code. The difference is intent: a decorator adds behaviour that the caller chose to combine, while a proxy controls access to the object it stands for.

## Decorator: stack behaviour, and mind the order

We want retries and an audit log around any notifier, in any combination. Each decorator implements `Notifier` and holds a `Notifier`.

Order changes meaning. An audit outside the retry logs one entry per notification. Inside, it logs one per attempt.

```python
from typing import Protocol


class DeliveryError(Exception):
    pass


class Notifier(Protocol):
    def send(self, to: str, text: str) -> None: ...


class FlakySms:
    def __init__(self, failures: int) -> None:
        self._failures = failures
        self.delivered: list[str] = []

    def send(self, to: str, text: str) -> None:
        if self._failures > 0:
            self._failures -= 1
            raise DeliveryError("gateway timeout")
        self.delivered.append(f"{to}:{text}")


class Retrying:
    def __init__(self, inner: Notifier, attempts: int) -> None:
        if attempts < 1:
            raise ValueError("attempts must be at least 1")
        self._inner = inner
        self._attempts = attempts

    def send(self, to: str, text: str) -> None:
        for attempt in range(1, self._attempts + 1):
            try:
                return self._inner.send(to, text)
            except DeliveryError:
                if attempt == self._attempts:
                    raise


class Audited:
    def __init__(self, inner: Notifier, log: list[str]) -> None:
        self._inner = inner
        self._log = log

    def send(self, to: str, text: str) -> None:
        try:
            self._inner.send(to, text)
            self._log.append("ok")
        except DeliveryError:
            self._log.append("failed")
            raise


outer_log: list[str] = []
sms = FlakySms(failures=2)
Audited(Retrying(sms, attempts=3), outer_log).send("+91", "hi")
assert sms.delivered == ["+91:hi"]
assert outer_log == ["ok"]

inner_log: list[str] = []
Retrying(Audited(FlakySms(failures=2), inner_log), attempts=3).send("+91", "hi")
assert inner_log == ["failed", "failed", "ok"]
```

```cpp
#include <cassert>
#include <memory>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

struct DeliveryError : std::runtime_error {
    using std::runtime_error::runtime_error;
};

struct Notifier {
    virtual ~Notifier() = default;
    virtual void send(const std::string& to, const std::string& text) = 0;
};

class FlakySms : public Notifier {
public:
    FlakySms(int failures, std::vector<std::string>& delivered) : failures_(failures), delivered_(delivered) {}
    void send(const std::string& to, const std::string& text) override {
        if (failures_ > 0) {
            --failures_;
            throw DeliveryError("gateway timeout");
        }
        delivered_.push_back(to + ":" + text);
    }

private:
    int failures_;
    std::vector<std::string>& delivered_;
};

class Retrying : public Notifier {
public:
    Retrying(std::unique_ptr<Notifier> inner, int attempts) : inner_(std::move(inner)), attempts_(attempts) {
        if (attempts < 1) throw std::invalid_argument("attempts must be at least 1");
    }
    void send(const std::string& to, const std::string& text) override {
        for (int attempt = 1;; ++attempt) {
            try {
                return inner_->send(to, text);
            } catch (const DeliveryError&) {
                if (attempt == attempts_) throw;
            }
        }
    }

private:
    std::unique_ptr<Notifier> inner_;
    int attempts_;
};

class Audited : public Notifier {
public:
    Audited(std::unique_ptr<Notifier> inner, std::vector<std::string>& log) : inner_(std::move(inner)), log_(log) {}
    void send(const std::string& to, const std::string& text) override {
        try {
            inner_->send(to, text);
        } catch (const DeliveryError&) {
            log_.push_back("failed");
            throw;
        }
        log_.push_back("ok");
    }

private:
    std::unique_ptr<Notifier> inner_;
    std::vector<std::string>& log_;
};

int main() {
    using Log = std::vector<std::string>;
    Log delivered, outerLog, innerLog;

    Audited auditOutside(std::make_unique<Retrying>(std::make_unique<FlakySms>(2, delivered), 3), outerLog);
    auditOutside.send("+91", "hi");
    assert(delivered == Log{"+91:hi"});
    assert(outerLog == Log{"ok"});

    Retrying auditInside(std::make_unique<Audited>(std::make_unique<FlakySms>(2, delivered), innerLog), 3);
    auditInside.send("+91", "hi");
    assert((innerLog == Log{"failed", "failed", "ok"}));
}
```

Python's `@decorator` syntax wraps a function in a similar way. The object version is useful when you choose the stack at runtime.

A real retry needs backoff with jitter, and the send must be safe to repeat. A timeout does not prove that the message was not delivered.

## Adapter: keep a vendor's shape out of your code

Your code charges in minor units and expects a clear result. The vendor takes a decimal string and returns numeric codes. The adapter translates in one place, including *errors*, which people often forget.

```python
from dataclasses import dataclass
from typing import Protocol


@dataclass(frozen=True)
class ChargeResult:
    approved: bool
    reason: str = ""


class Gateway(Protocol):
    def charge(self, amount_minor: int) -> ChargeResult: ...


class LegacyBankClient:
    """Vendor code we cannot change."""

    def __init__(self) -> None:
        self.last_amount = ""

    def do_txn(self, amount: str) -> int:
        self.last_amount = amount
        return 51 if float(amount) > 1000 else 0


class LegacyBankAdapter:
    _REASONS = {51: "insufficient_funds", 91: "bank_unavailable"}

    def __init__(self, client: LegacyBankClient) -> None:
        self._client = client

    def charge(self, amount_minor: int) -> ChargeResult:
        if amount_minor <= 0:
            raise ValueError("amount must be positive")
        code = self._client.do_txn(f"{amount_minor // 100}.{amount_minor % 100:02d}")
        if code == 0:
            return ChargeResult(True)
        return ChargeResult(False, self._REASONS.get(code, f"unknown_{code}"))


bank = LegacyBankClient()
gateway: Gateway = LegacyBankAdapter(bank)
assert gateway.charge(49905) == ChargeResult(True)
assert bank.last_amount == "499.05"
assert gateway.charge(200_000) == ChargeResult(False, "insufficient_funds")
```

```cpp
#include <cassert>
#include <stdexcept>
#include <string>

struct ChargeResult {
    bool approved;
    std::string reason;
};

struct Gateway {
    virtual ~Gateway() = default;
    virtual ChargeResult charge(long long amountMinor) = 0;
};

// Vendor code we cannot change.
class LegacyBankClient {
public:
    int doTxn(const std::string& amount) {
        lastAmount = amount;
        return std::stod(amount) > 1000 ? 51 : 0;
    }
    std::string lastAmount;
};

class LegacyBankAdapter : public Gateway {
public:
    explicit LegacyBankAdapter(LegacyBankClient& client) : client_(client) {}
    ChargeResult charge(long long amountMinor) override {
        if (amountMinor <= 0) throw std::invalid_argument("amount must be positive");
        std::string cents = std::to_string(amountMinor % 100);
        if (cents.size() == 1) cents = "0" + cents;
        int code = client_.doTxn(std::to_string(amountMinor / 100) + "." + cents);
        if (code == 0) return {true, ""};
        return {false, reasonFor(code)};
    }

private:
    static std::string reasonFor(int code) {
        switch (code) {
            case 51: return "insufficient_funds";
            case 91: return "bank_unavailable";
            default: return "unknown_" + std::to_string(code);
        }
    }
    LegacyBankClient& client_;
};

int main() {
    LegacyBankClient bank;
    LegacyBankAdapter adapter(bank);
    Gateway& gateway = adapter;
    assert(gateway.charge(49905).approved);
    assert(bank.lastAmount == "499.05");
    ChargeResult declined = gateway.charge(200000);
    assert(!declined.approved && declined.reason == "insufficient_funds");
}
```

The value `49905` is a deliberate test: a naive conversion prints `499.5`.

## Facade: one call for a multi-step job

Leaving a car park means computing the fee, charging, freeing the spot and opening the gate, in that order. The exit kiosk should not know the sequence. The facade owns it, including the important rule that a declined payment must not open the gate.

```python
class Pricing:
    def fee(self, minutes: int) -> int:
        hours = max(1, -(-minutes // 60))  # round up, minimum one hour
        return hours * 4000


class Payments:
    def __init__(self, approve: bool) -> None:
        self._approve = approve

    def charge(self, amount_minor: int) -> bool:
        return self._approve


class Spots:
    def __init__(self) -> None:
        self.occupied = {"A1"}

    def release(self, spot: str) -> None:
        self.occupied.remove(spot)


class Gate:
    def __init__(self) -> None:
        self.opened = 0

    def open(self) -> None:
        self.opened += 1


class ParkingExit:
    def __init__(self, pricing: Pricing, payments: Payments, spots: Spots, gate: Gate) -> None:
        self._pricing = pricing
        self._payments = payments
        self._spots = spots
        self._gate = gate

    def leave(self, spot: str, minutes: int) -> int | None:
        """Returns the fee, or None if payment was declined."""
        fee = self._pricing.fee(minutes)
        if not self._payments.charge(fee):
            return None
        self._spots.release(spot)
        self._gate.open()
        return fee


spots, gate = Spots(), Gate()
assert ParkingExit(Pricing(), Payments(False), spots, gate).leave("A1", 61) is None
assert spots.occupied == {"A1"} and gate.opened == 0

assert ParkingExit(Pricing(), Payments(True), spots, gate).leave("A1", 61) == 8000
assert spots.occupied == set() and gate.opened == 1
```

```cpp
#include <algorithm>
#include <cassert>
#include <optional>
#include <set>
#include <string>

struct Pricing {
    long long fee(int minutes) const {
        int hours = std::max(1, (minutes + 59) / 60);  // round up, minimum one hour
        return hours * 4000LL;
    }
};

struct Payments {
    bool approve;
    bool charge(long long) { return approve; }
};

struct Spots {
    std::set<std::string> occupied{"A1"};
    void release(const std::string& spot) { occupied.erase(spot); }
};

struct Gate {
    int opened = 0;
    void open() { ++opened; }
};

class ParkingExit {
public:
    ParkingExit(Pricing& pricing, Payments& payments, Spots& spots, Gate& gate)
        : pricing_(pricing), payments_(payments), spots_(spots), gate_(gate) {}

    // Returns the fee, or nullopt if payment was declined.
    std::optional<long long> leave(const std::string& spot, int minutes) {
        long long fee = pricing_.fee(minutes);
        if (!payments_.charge(fee)) return std::nullopt;
        spots_.release(spot);
        gate_.open();
        return fee;
    }

private:
    Pricing& pricing_;
    Payments& payments_;
    Spots& spots_;
    Gate& gate_;
};

int main() {
    Pricing pricing;
    Spots spots;
    Gate gate;
    Payments declines{false}, approves{true};

    assert(!ParkingExit(pricing, declines, spots, gate).leave("A1", 61));
    assert(spots.occupied.count("A1") == 1 && gate.opened == 0);

    assert(ParkingExit(pricing, approves, spots, gate).leave("A1", 61) == 8000);
    assert(spots.occupied.empty() && gate.opened == 1);
}
```

Keep the facade thin. Once it computes prices itself, it is becoming a god object.

## Composite: one item or a whole tree

A cart holds products and bundles, and a bundle can hold other bundles with a discount. If both answer `price()`, callers never check which one they have.

```python
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass


class CartItem(ABC):
    @abstractmethod
    def price(self) -> int: ...


@dataclass(frozen=True)
class Product(CartItem):
    name: str
    amount_minor: int

    def price(self) -> int:
        return self.amount_minor


@dataclass(frozen=True)
class Bundle(CartItem):
    items: Sequence[CartItem]
    discount_percent: int = 0

    def price(self) -> int:
        total = sum(item.price() for item in self.items)
        return total - total * self.discount_percent // 100


phone = Product("phone", 100_000)
accessories = Bundle((Product("case", 2_000), Product("cable", 1_000)), discount_percent=10)
kit = Bundle((phone, accessories), discount_percent=5)

assert accessories.price() == 2_700
assert kit.price() == 97_565  # 102,700 less 5 percent
assert Bundle(()).price() == 0
```

```cpp
#include <cassert>
#include <memory>
#include <string>
#include <utility>
#include <vector>

struct CartItem {
    virtual ~CartItem() = default;
    virtual long long price() const = 0;
};

class Product : public CartItem {
public:
    Product(std::string name, long long amountMinor) : name_(std::move(name)), amountMinor_(amountMinor) {}
    long long price() const override { return amountMinor_; }

private:
    std::string name_;
    long long amountMinor_;
};

class Bundle : public CartItem {
public:
    explicit Bundle(int discountPercent = 0) : discountPercent_(discountPercent) {}
    void add(std::unique_ptr<CartItem> item) { items_.push_back(std::move(item)); }
    long long price() const override {
        long long total = 0;
        for (const auto& item : items_) total += item->price();
        return total - total * discountPercent_ / 100;
    }

private:
    std::vector<std::unique_ptr<CartItem>> items_;
    int discountPercent_;
};

int main() {
    auto accessories = std::make_unique<Bundle>(10);
    accessories->add(std::make_unique<Product>("case", 2000));
    accessories->add(std::make_unique<Product>("cable", 1000));
    assert(accessories->price() == 2700);

    Bundle kit(5);
    kit.add(std::make_unique<Product>("phone", 100000));
    kit.add(std::move(accessories));
    assert(kit.price() == 97565);  // 102,700 less 5 percent
    assert(Bundle().price() == 0);
}
```

`add` lives on `Bundle`, not on `CartItem`. Putting it in the base interface would force `Product` to implement something meaningless. In C++, `unique_ptr` children also make an accidental cycle hard to create. Watch recursion depth if users control the nesting.

## What a senior candidate says

> "The provider goes behind an adapter, so its error codes stop at that class. Retry is a decorator, because I want it on some providers and not others. I would audit outside the retry, since the business cares about notifications and not attempts."

## Common mistakes

- Retrying a payment in a decorator without an idempotency key.
- An adapter that leaks vendor exceptions or status codes.
- A facade that hides failures by returning success anyway.
- Six nested decorators where one class with two options would be clearer.
- `isinstance` checks in code that uses a composite.

## Rubric

- Distinguishes decorator, adapter, facade and proxy by interface and intent
- Explains how decorator order changes behaviour
- Translates units and errors inside the adapter
- Gives the facade a safe step order and a clear failure result
- Lets callers treat a leaf and a group the same way
- Uses clear ownership in C++ wrappers and trees
- Avoids wrapping when a plain function would do

## Sources

- [Refactoring.Guru: Decorator](https://refactoring.guru/design-patterns/decorator)
- [Refactoring.Guru: Facade](https://refactoring.guru/design-patterns/facade)
- [Refactoring.Guru: Composite](https://refactoring.guru/design-patterns/composite)
