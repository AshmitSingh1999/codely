# Vending machine

The usual exercise for the State pattern: the same button does different things depending on what happened before. The part that catches people out is change. A machine can hold plenty of money and still be unable to give 30 cents back.

## Requirements

| Question | Answer assumed here |
|---|---|
| What payment? | Coins of 5, 10, 25 and 100 cents. Anything else is rejected |
| In what order? | Insert coins, then select. More coins may be added at any time before dispensing |
| What if exact change is impossible? | Refuse the sale *before* dispensing. The money stays as credit, and the customer can add coins, choose something else or cancel |
| Are the customer's own coins usable as change? | Yes |
| What does cancel return? | The same coins that were inserted |
| What if the product gets stuck? | Full refund, and the slot is closed until serviced |
| Out of scope | Cards, screens, remote stock reports |

Rules that must always hold:

1. The cash box equals the opening cash plus completed sales, plus the current credit.
2. A customer gets the product and correct change, or all their money back. Never neither.
3. While dispensing, nothing else is accepted.

## Entities and relationships

```mermaid
classDiagram
  class VendingMachine {
    +insert(coin)
    +select(code) Outcome
    +cancel() List
  }
  class State {
    <<abstract>>
    +insert(machine, coin)
    +select(machine, code) Outcome
    +cancel(machine) List
  }
  class CashBox {
    +add(coins)
    +remove(coins)
    +changeFor(amount) List
  }
  class Slot {
    product
    price
    count
    jammed
  }
  VendingMachine --> State : current
  VendingMachine *-- CashBox
  VendingMachine "1" *-- "many" Slot
  State <|-- Idle
  State <|-- HasMoney
  State <|-- Dispensing
```

```mermaid
stateDiagram-v2
  [*] --> Idle
  Idle --> HasMoney : insert
  HasMoney --> HasMoney : insert, or sale refused
  HasMoney --> Idle : cancel, coins returned
  HasMoney --> Dispensing : select, all checks pass
  Dispensing --> Idle : dropped, change returned
  Dispensing --> Idle : jammed, coins returned
```

## Key design decisions

| Decision | Alternative | Why this one |
|---|---|---|
| State objects; the base class refuses everything | `if state == ...` in each method | A new state is safe by default: it allows only what it overrides |
| States hold no data | Credit stored inside `HasMoney` | One shared instance per state, and money lives in one place |
| Work out change before dispensing | Dispense, then try to pay change | You cannot take a drink back |
| Bounded search for change | Greedy, largest coin first | Greedy fails with limited coins, as shown below |
| Coins go into the cash box at once | A separate tray until the sale | They can be used as change. A list of inserted coins still allows an exact refund |
| The motor is a function passed in | Calling hardware directly | Tests can simulate a jam |
| Refusals are exceptions with a reason | Returning `false` | The display must say *why* |

**Is the State pattern worth it?** With three states and three operations, an enum and a `switch` would be shorter. Say so. State objects pay off when states and operations grow, for example with card payment and a service mode, because each state's rules sit together.

**Why greedy change fails.** The box holds one 25 and three 10s, and the change due is 30. Greedy takes the 25, needs 5 more, and gives up. The right answer is 10 + 10 + 10. Even with a "good" coin system, *limited* coins break greedy.

The fix is a small dynamic program. `best[a]` is the shortest list of coins that adds up to `a`. Take the coins one at a time, and for each go through the amounts **from high to low**, so that one physical coin is never used twice. The work is O(coins in the box × amount). Amounts are a few hundred cents, so this is instant.

## Solution

```python
from __future__ import annotations

from abc import ABC
from collections import Counter
from collections.abc import Callable
from dataclasses import dataclass

COINS = (100, 25, 10, 5)  # cents


class Refused(Exception):
    """The machine said no. Nothing was changed."""


@dataclass
class Slot:
    product: str
    price: int
    count: int
    jammed: bool = False


@dataclass(frozen=True)
class Outcome:
    product: str | None  # None: it got stuck and the coins are a full refund
    coins: list[int]


class CashBox:
    def __init__(self, coins: dict[int, int]) -> None:
        if any(coin not in COINS or count < 0 for coin, count in coins.items()):
            raise ValueError("unknown coin or negative count")
        self._coins = Counter(coins)

    def add(self, coins: list[int]) -> None:
        self._coins.update(coins)

    def remove(self, coins: list[int]) -> None:
        self._coins.subtract(coins)

    def total(self) -> int:
        return sum(coin * count for coin, count in self._coins.items())

    def change_for(self, amount: int) -> list[int] | None:
        """Fewest coins that add up to amount, or None if impossible."""
        best: list[list[int] | None] = [None] * (amount + 1)
        best[0] = []
        for coin in COINS:
            for _ in range(min(self._coins[coin], amount // coin)):
                for a in range(amount, coin - 1, -1):  # downwards: each coin is used once
                    smaller, current = best[a - coin], best[a]
                    if smaller is not None and (current is None or len(smaller) + 1 < len(current)):
                        best[a] = smaller + [coin]
        return best[amount]


class State(ABC):
    """Refuses everything. Each state overrides what it allows."""

    def insert(self, machine: VendingMachine, coin: int) -> None:
        raise Refused("please wait")

    def select(self, machine: VendingMachine, code: str) -> Outcome:
        raise Refused("please wait")

    def cancel(self, machine: VendingMachine) -> list[int]:
        raise Refused("please wait")


class Idle(State):
    def insert(self, machine: VendingMachine, coin: int) -> None:
        machine.accept(coin)
        machine.state = HAS_MONEY

    def select(self, machine: VendingMachine, code: str) -> Outcome:
        raise Refused(f"price is {machine.sellable(code).price}")

    def cancel(self, machine: VendingMachine) -> list[int]:
        return []


class HasMoney(State):
    def insert(self, machine: VendingMachine, coin: int) -> None:
        machine.accept(coin)

    def cancel(self, machine: VendingMachine) -> list[int]:
        machine.state = IDLE
        return machine.refund()

    def select(self, machine: VendingMachine, code: str) -> Outcome:
        slot = machine.sellable(code)
        due = machine.credit - slot.price
        if due < 0:
            raise Refused(f"insert {-due} more")
        change = machine.cash.change_for(due)
        if change is None:
            raise Refused("cannot give exact change")

        machine.state = DISPENSING
        dropped = machine.dispense(code)
        machine.state = IDLE
        if not dropped:
            slot.jammed = True
            return Outcome(None, machine.refund())
        slot.count -= 1
        machine.cash.remove(change)
        machine.inserted = []
        return Outcome(slot.product, change)


class Dispensing(State):
    """The motor is running, so every button is refused."""


IDLE, HAS_MONEY, DISPENSING = Idle(), HasMoney(), Dispensing()


class VendingMachine:
    """Customers use insert, select and cancel. The rest is for the states."""

    def __init__(self, slots: dict[str, Slot], cash: CashBox, dispense: Callable[[str], bool]) -> None:
        if any(slot.price <= 0 or slot.price % min(COINS) or slot.count < 0 for slot in slots.values()):
            raise ValueError("prices must be payable and counts not negative")
        self.slots = slots
        self.cash = cash
        self.dispense = dispense  # returns False if the product got stuck
        self.inserted: list[int] = []
        self.state: State = IDLE

    def insert(self, coin: int) -> None:
        self.state.insert(self, coin)

    def select(self, code: str) -> Outcome:
        return self.state.select(self, code)

    def cancel(self) -> list[int]:
        return self.state.cancel(self)

    @property
    def credit(self) -> int:
        return sum(self.inserted)

    def accept(self, coin: int) -> None:
        if coin not in COINS:
            raise Refused("coin not accepted")
        self.inserted.append(coin)
        self.cash.add([coin])

    def refund(self) -> list[int]:
        coins, self.inserted = self.inserted, []
        self.cash.remove(coins)
        return coins

    def sellable(self, code: str) -> Slot:
        slot = self.slots.get(code)
        if slot is None:
            raise Refused("no such product")
        if slot.count == 0 or slot.jammed:
            raise Refused("sold out")
        return slot


def refused(action: Callable[[], object], reason: str) -> bool:
    try:
        action()
    except Refused as error:
        return reason in str(error)
    return False


# Change: greedy would take the 25 and get stuck.
assert CashBox({25: 1, 10: 3}).change_for(30) == [10, 10, 10]
assert CashBox({25: 1, 10: 2}).change_for(30) is None
assert CashBox({25: 2, 10: 5}).change_for(50) == [25, 25]  # fewest coins
assert CashBox({}).change_for(0) == []

cash = CashBox({25: 1, 10: 3})
machine = VendingMachine(
    {"A1": Slot("water", 70, 3), "B1": Slot("nuts", 100, 1)},
    cash,
    dispense=lambda code: True,
)

# Refusals before and after money.
assert refused(lambda: machine.select("A1"), "price is 70")
assert machine.cancel() == []
assert refused(lambda: machine.insert(50), "not accepted")
machine.insert(25)
assert refused(lambda: machine.select("A1"), "insert 45 more")
assert refused(lambda: machine.select("Z9"), "no such product")
machine.insert(10)
assert machine.cancel() == [25, 10]
assert cash.total() == 55

# A sale with change.
machine.insert(100)
assert machine.select("A1") == Outcome("water", [10, 10, 10])
assert cash.total() == 125 and machine.credit == 0

# Now only 25 and 100 are left, so 30 is impossible. Nothing is lost.
machine.insert(100)
assert refused(lambda: machine.select("A1"), "exact change")
assert machine.slots["A1"].count == 2 and machine.credit == 100
assert machine.select("B1") == Outcome("nuts", [])  # another choice still works
machine.insert(100)
assert refused(lambda: machine.select("B1"), "sold out")
assert machine.cancel() == [100]

# The customer's own coins can be used as change.
own = CashBox({25: 2})
machine = VendingMachine({"A1": Slot("water", 70, 1)}, own, lambda code: True)
for coin in (100, 10):
    machine.insert(coin)
assert refused(lambda: machine.select("A1"), "exact change")  # 40 from 25, 25, 10
machine.insert(10)
machine.insert(5)
assert sorted(machine.select("A1").coins) == [5, 25, 25]

# A jam refunds everything and closes the slot. Buttons are dead meanwhile.
during: list[bool] = []


def jam(code: str) -> bool:
    during.append(refused(broken.cancel, "wait"))
    during.append(refused(lambda: broken.insert(5), "wait"))
    return False


box = CashBox({10: 5})
broken = VendingMachine({"A1": Slot("water", 70, 1)}, box, jam)
broken.insert(100)
assert broken.select("A1") == Outcome(None, [100])
assert during == [True, True]
assert box.total() == 50
broken.insert(100)
assert refused(lambda: broken.select("A1"), "sold out")
```

```cpp
#include <algorithm>
#include <array>
#include <cassert>
#include <functional>
#include <map>
#include <numeric>
#include <optional>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

constexpr std::array<int, 4> COINS{100, 25, 10, 5};  // cents
bool isCoin(int value) { return std::find(COINS.begin(), COINS.end(), value) != COINS.end(); }

using Coins = std::vector<int>;

// The machine said no. Nothing was changed.
struct Refused : std::runtime_error {
    using std::runtime_error::runtime_error;
};

struct Slot {
    std::string product;
    int price;
    int count;
    bool jammed = false;
};

struct Outcome {
    std::optional<std::string> product;  // empty: it got stuck and the coins are a full refund
    Coins coins;
    bool operator==(const Outcome& o) const { return product == o.product && coins == o.coins; }
};

class CashBox {
public:
    explicit CashBox(std::map<int, int> coins) : coins_(std::move(coins)) {
        for (auto [coin, count] : coins_)
            if (!isCoin(coin) || count < 0) throw std::invalid_argument("unknown coin or negative count");
    }
    void add(const Coins& coins) {
        for (int coin : coins) ++coins_[coin];
    }
    void remove(const Coins& coins) {
        for (int coin : coins) --coins_[coin];
    }
    int total() const {
        int sum = 0;
        for (auto [coin, count] : coins_) sum += coin * count;
        return sum;
    }
    // Fewest coins that add up to amount, or nullopt if impossible.
    std::optional<Coins> changeFor(int amount) const {
        std::vector<std::optional<Coins>> best(amount + 1);
        best[0] = Coins{};
        for (int coin : COINS) {
            auto it = coins_.find(coin);
            int available = it == coins_.end() ? 0 : it->second;
            for (int i = 0; i < std::min(available, amount / coin); ++i)
                for (int a = amount; a >= coin; --a) {  // downwards: each coin is used once
                    const auto& smaller = best[a - coin];
                    if (smaller && (!best[a] || smaller->size() + 1 < best[a]->size())) {
                        best[a] = smaller;
                        best[a]->push_back(coin);
                    }
                }
        }
        return best[amount];
    }

private:
    std::map<int, int> coins_;
};

class VendingMachine;

// Refuses everything. Each state overrides what it allows.
class State {
public:
    virtual ~State() = default;
    virtual void insert(VendingMachine&, int) const { throw Refused("please wait"); }
    virtual Outcome select(VendingMachine&, const std::string&) const { throw Refused("please wait"); }
    virtual Coins cancel(VendingMachine&) const { throw Refused("please wait"); }
};

class Idle : public State {
public:
    void insert(VendingMachine& machine, int coin) const override;
    Outcome select(VendingMachine& machine, const std::string& code) const override;
    Coins cancel(VendingMachine&) const override { return {}; }
};

class HasMoney : public State {
public:
    void insert(VendingMachine& machine, int coin) const override;
    Outcome select(VendingMachine& machine, const std::string& code) const override;
    Coins cancel(VendingMachine& machine) const override;
};

// The motor is running, so every button is refused.
class Dispensing : public State {};

const Idle IDLE{};
const HasMoney HAS_MONEY{};
const Dispensing DISPENSING{};

class VendingMachine {
public:
    using Dispense = std::function<bool(const std::string& code)>;  // false if the product got stuck

    VendingMachine(std::map<std::string, Slot> slots, CashBox cash, Dispense dispense)
        : slots_(std::move(slots)), cash_(std::move(cash)), dispense_(std::move(dispense)) {
        for (const auto& [code, slot] : slots_)
            if (slot.price <= 0 || slot.price % COINS.back() != 0 || slot.count < 0)
                throw std::invalid_argument("prices must be payable and counts not negative");
    }

    void insert(int coin) { state_->insert(*this, coin); }
    Outcome select(const std::string& code) { return state_->select(*this, code); }
    Coins cancel() { return state_->cancel(*this); }

    int credit() const { return std::accumulate(inserted_.begin(), inserted_.end(), 0); }
    int cashTotal() const { return cash_.total(); }
    int count(const std::string& code) const { return slots_.at(code).count; }

private:
    friend class Idle;
    friend class HasMoney;

    void accept(int coin) {
        if (!isCoin(coin)) throw Refused("coin not accepted");
        inserted_.push_back(coin);
        cash_.add({coin});
    }
    Coins refund() {
        Coins coins = std::exchange(inserted_, {});
        cash_.remove(coins);
        return coins;
    }
    Slot& sellable(const std::string& code) {
        auto it = slots_.find(code);
        if (it == slots_.end()) throw Refused("no such product");
        if (it->second.count == 0 || it->second.jammed) throw Refused("sold out");
        return it->second;
    }

    std::map<std::string, Slot> slots_;
    CashBox cash_;
    Dispense dispense_;
    Coins inserted_;
    const State* state_ = &IDLE;
};

void Idle::insert(VendingMachine& machine, int coin) const {
    machine.accept(coin);
    machine.state_ = &HAS_MONEY;
}
Outcome Idle::select(VendingMachine& machine, const std::string& code) const {
    throw Refused("price is " + std::to_string(machine.sellable(code).price));
}

void HasMoney::insert(VendingMachine& machine, int coin) const { machine.accept(coin); }
Coins HasMoney::cancel(VendingMachine& machine) const {
    machine.state_ = &IDLE;
    return machine.refund();
}
Outcome HasMoney::select(VendingMachine& machine, const std::string& code) const {
    Slot& slot = machine.sellable(code);
    int due = machine.credit() - slot.price;
    if (due < 0) throw Refused("insert " + std::to_string(-due) + " more");
    auto change = machine.cash_.changeFor(due);
    if (!change) throw Refused("cannot give exact change");

    machine.state_ = &DISPENSING;
    bool dropped = machine.dispense_(code);
    machine.state_ = &IDLE;
    if (!dropped) {
        slot.jammed = true;
        return {std::nullopt, machine.refund()};
    }
    --slot.count;
    machine.cash_.remove(*change);
    machine.inserted_.clear();
    return {slot.product, *change};
}

template <typename F>
bool refused(F action, const std::string& reason) {
    try {
        action();
    } catch (const Refused& error) {
        return std::string(error.what()).find(reason) != std::string::npos;
    }
    return false;
}

int main() {
    // Change: greedy would take the 25 and get stuck.
    assert((CashBox({{25, 1}, {10, 3}}).changeFor(30) == Coins{10, 10, 10}));
    assert(!CashBox({{25, 1}, {10, 2}}).changeFor(30));
    assert((CashBox({{25, 2}, {10, 5}}).changeFor(50) == Coins{25, 25}));  // fewest coins
    assert(CashBox(std::map<int, int>{}).changeFor(0) == Coins{});

    auto works = [](const std::string&) { return true; };
    VendingMachine machine({{"A1", {"water", 70, 3}}, {"B1", {"nuts", 100, 1}}}, CashBox({{25, 1}, {10, 3}}), works);

    // Refusals before and after money.
    assert(refused([&] { machine.select("A1"); }, "price is 70"));
    assert(machine.cancel().empty());
    assert(refused([&] { machine.insert(50); }, "not accepted"));
    machine.insert(25);
    assert(refused([&] { machine.select("A1"); }, "insert 45 more"));
    assert(refused([&] { machine.select("Z9"); }, "no such product"));
    machine.insert(10);
    assert((machine.cancel() == Coins{25, 10}));
    assert(machine.cashTotal() == 55);

    // A sale with change.
    machine.insert(100);
    assert((machine.select("A1") == Outcome{"water", {10, 10, 10}}));
    assert(machine.cashTotal() == 125 && machine.credit() == 0);

    // Now only 25 and 100 are left, so 30 is impossible. Nothing is lost.
    machine.insert(100);
    assert(refused([&] { machine.select("A1"); }, "exact change"));
    assert(machine.count("A1") == 2 && machine.credit() == 100);
    assert((machine.select("B1") == Outcome{"nuts", {}}));  // another choice still works
    machine.insert(100);
    assert(refused([&] { machine.select("B1"); }, "sold out"));
    assert((machine.cancel() == Coins{100}));

    // The customer's own coins can be used as change.
    VendingMachine own({{"A1", {"water", 70, 1}}}, CashBox({{25, 2}}), works);
    own.insert(100);
    own.insert(10);
    assert(refused([&] { own.select("A1"); }, "exact change"));  // 40 from 25, 25, 10
    own.insert(10);
    own.insert(5);
    Coins change = own.select("A1").coins;
    std::sort(change.begin(), change.end());
    assert((change == Coins{5, 25, 25}));

    // A jam refunds everything and closes the slot. Buttons are dead meanwhile.
    std::vector<bool> during;
    VendingMachine* self = nullptr;
    VendingMachine broken({{"A1", {"water", 70, 1}}}, CashBox({{10, 5}}), [&](const std::string&) {
        during.push_back(refused([&] { self->cancel(); }, "wait"));
        during.push_back(refused([&] { self->insert(5); }, "wait"));
        return false;
    });
    self = &broken;
    broken.insert(100);
    assert((broken.select("A1") == Outcome{std::nullopt, {100}}));
    assert((during == std::vector<bool>{true, true}));
    assert(broken.cashTotal() == 50);
    broken.insert(100);
    assert(refused([&] { broken.select("A1"); }, "sold out"));
}
```

**A gap to name.** `dispense` must answer true or false. If it raises an error, this version stays in `Dispensing` with the credit intact, because nobody knows whether the product fell. Real machines use a drop sensor for this. If the sensor itself fails, going out of service is safer than guessing.

## Concurrency considerations

There is one customer panel, so the difficulty is not many customers. It is that the coin reader, the buttons and the motor all send events on their own schedule.

- **One event loop.** Put every hardware event in a queue and let one thread process it. The state objects then need no locks.
- **The motor takes seconds.** In that design `select` starts the motor and returns. A later event, "dropped" or "jammed", is handled by `Dispensing`. The split into states already fits: the second half of `HasMoney.select` moves to `Dispensing`, which must remember the slot and the planned change.
- **`Dispensing` prevents double action.** A cancel during the drop could otherwise return the money *and* deliver the product. The tests check this.
- **Power loss.** Write "about to dispense A1, credit 100" to durable storage before starting the motor. After a restart, an unfinished record tells you which sale to examine.
- **Remote restocking or price changes** arrive as events too, and should wait for `Idle`.

## Likely extensions

| Request | Where it goes |
|---|---|
| Service mode, out of order | A new `State`. It refuses everything by default |
| Banknotes | More values in `COINS`. If notes cannot be given as change, the cash box needs to know which values are allowed for that |
| "Exact change only" light | Ask the cash box whether it can make typical amounts, and show it in `Idle` |
| Prefer to keep small coins | Change the comparison in `change_for` from fewest coins to another cost |
| Card payment | A `Payment` interface with authorise, capture and void. Authorise first, dispense, then capture. This also needs a new state, because authorisation is slow |
| Several items in one purchase | **A real change.** One code becomes a basket, and one item may jam while others drop. Refund rules must be agreed first |

## What a senior candidate says

> "I check stock, credit and change before the motor starts, because that is the step I cannot undo. Greedy is not safe for change when coins are limited, so I search properly. Three states would also fit in an enum, but the State pattern makes a service mode easy to add."

## Rubric

- Lists states and transitions before writing classes
- Each state allows only its own operations, and the default is to refuse
- Works out change before dispensing and explains why
- Shows that greedy fails with limited coins and uses a bounded search
- Handles impossible change without losing the customer's money
- Handles a jam with a full refund and blocks buttons while dispensing
- Uses whole cents and a replaceable motor for tests
- Can say when an enum would be enough

## Sources

- [Tech Interview: vending machine low-level design](https://www.techinterview.org/post/3233463855/lld-vending-machine/)
- [Vending machine design: a State pattern approach](https://medium.com/swlh/vending-machine-design-a-state-design-pattern-approach-5b7e1a026cd2)
- [LeetCode discussion: design a vending machine](https://leetcode.com/discuss/interview-question/object-oriented-design/125218/design-a-vending-machine/)
- [Kairo: vending machine](https://kairo-lld.pages.dev/lessons/vending-machine/)
