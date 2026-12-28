# Parking lot: allocation, tickets, payment

A common first machine-coding problem. The classes are easy. The marks are in the rules: which spot, what fee, and what happens when payment fails or two cars want the last spot.

## Requirements

Ask these, then write down the answers:

| Question | Answer assumed here |
|---|---|
| Which vehicles and spots? | Three sizes: small, medium, large |
| May a small vehicle use a bigger spot? | Yes, when nothing smaller is free |
| Who picks the spot? | The system: smallest size that fits, then nearest to the entrance |
| How is the fee worked out? | Free for 10 minutes, then per started hour, by *vehicle* size, with a daily cap |
| What if payment fails? | The car stays, the spot stays taken, and the driver can retry |
| Several gates? | Yes, all in one process, working at the same time |
| Out of scope | Reservations, number plate cameras, storage, screens |

Rules that must always hold:

1. A spot holds at most one vehicle.
2. A vehicle has at most one open ticket.
3. A spot is released exactly once, and only after payment succeeds.

## Entities and relationships

```mermaid
classDiagram
  class ParkingLot {
    +enter(plate, size) Ticket
    +leave(ticketId, pay) int
    +freeSpots() Map
  }
  class SpotAllocator {
    <<interface>>
    +acquire(size) Spot
    +release(spot)
    +freeSpots() Map
  }
  class Pricing {
    <<interface>>
    +fee(size, seconds) int
  }
  class Ticket {
    id
    plate
    size
    enteredAt
    state
  }
  class Spot {
    id
    size
    distance
  }
  ParkingLot --> SpotAllocator
  ParkingLot --> Pricing
  ParkingLot "1" *-- "many" Ticket
  Ticket --> Spot
  SpotAllocator <|.. NearestFit
  Pricing <|.. HourlyPricing
  Pricing <|.. DailyCap
  DailyCap --> Pricing : wraps
```

A level is only part of a spot's ID here, because no rule depends on it. Add a `Level` class when levels gain behaviour, such as closing one for cleaning.

## Key design decisions

| Decision | Alternative | Why this one |
|---|---|---|
| `Size` is a value on the vehicle | `Car`, `Bike`, `Truck` subclasses | They would differ only in data. Subclass when behaviour differs |
| Allocation behind an interface | A search loop inside `ParkingLot` | "Nearest", "spread across levels" and "near the lift" are likely changes |
| A sorted set of free spots per size | Scan all spots | Finding a spot is O(log n) instead of O(n) |
| Charge by vehicle size | Charge by spot size | A driver should not pay more because small spots ran out |
| `DailyCap` wraps another pricing | An `if` in `HourlyPricing` | Discounts can be combined without editing tested code |
| Money as whole cents | Floating point | No rounding surprises |
| Clock is passed in | Calling the system time | Tests can move time forward |
| Full lot returns "none" | An exception | A full lot is normal. A reused ticket is an error, so that raises |

**The exit flow** is the part most candidates miss. Charging a card can take seconds, so it must not happen under the lot's lock. A ticket therefore moves through states:

```mermaid
stateDiagram-v2
  [*] --> ACTIVE : enter
  ACTIVE --> PAYING : leave, fee fixed
  PAYING --> CLOSED : paid, spot released
  PAYING --> ACTIVE : declined or error
  CLOSED --> [*]
```

`PAYING` is claimed under the lock, so a second exit attempt with the same ticket is refused instead of charging twice.

## Solution

```python
import threading
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum, IntEnum
from heapq import heapify, heappop, heappush

HOUR = 3600
DAY = 24 * HOUR


class Size(IntEnum):
    SMALL = 0
    MEDIUM = 1
    LARGE = 2


class State(Enum):
    ACTIVE = "active"
    PAYING = "paying"
    CLOSED = "closed"


@dataclass(frozen=True)
class Spot:
    id: str
    size: Size
    distance: int


@dataclass
class Ticket:
    id: int
    plate: str
    size: Size
    spot: Spot
    entered_at: int
    state: State = State.ACTIVE


class SpotAllocator(ABC):
    """Not thread-safe by itself: ParkingLot calls it while holding its lock."""

    @abstractmethod
    def acquire(self, size: Size) -> Spot | None: ...

    @abstractmethod
    def release(self, spot: Spot) -> None: ...

    @abstractmethod
    def free_spots(self) -> dict[Size, int]: ...


class NearestFit(SpotAllocator):
    """Smallest size that fits, then nearest to the entrance."""

    def __init__(self, spots: list[Spot]) -> None:
        if len({s.id for s in spots}) != len(spots):
            raise ValueError("spot IDs must be unique")
        self._spots = {s.id: s for s in spots}
        self._free = {size: [(s.distance, s.id) for s in spots if s.size == size] for size in Size}
        for heap in self._free.values():
            heapify(heap)

    def acquire(self, size: Size) -> Spot | None:
        for candidate in Size:  # smallest first
            if candidate >= size and self._free[candidate]:
                _, spot_id = heappop(self._free[candidate])
                return self._spots[spot_id]
        return None

    def release(self, spot: Spot) -> None:
        heappush(self._free[spot.size], (spot.distance, spot.id))

    def free_spots(self) -> dict[Size, int]:
        return {size: len(heap) for size, heap in self._free.items()}


class Pricing(ABC):
    @abstractmethod
    def fee(self, size: Size, seconds: int) -> int:
        """Fee in cents."""


class HourlyPricing(Pricing):
    def __init__(self, cents_per_hour: dict[Size, int], free_seconds: int) -> None:
        self._rates = cents_per_hour
        self._free_seconds = free_seconds

    def fee(self, size: Size, seconds: int) -> int:
        if seconds <= self._free_seconds:
            return 0
        started_hours = (seconds + HOUR - 1) // HOUR
        return started_hours * self._rates[size]


class DailyCap(Pricing):
    """Limits what another pricing may charge for each 24 hours."""

    def __init__(self, inner: Pricing, cap: int) -> None:
        self._inner = inner
        self._cap = cap

    def fee(self, size: Size, seconds: int) -> int:
        days, rest = divmod(seconds, DAY)
        full_day = min(self._cap, self._inner.fee(size, DAY))
        return days * full_day + min(self._cap, self._inner.fee(size, rest))


class ParkingLot:
    def __init__(self, allocator: SpotAllocator, pricing: Pricing, clock: Callable[[], int]) -> None:
        self._allocator = allocator
        self._pricing = pricing
        self._clock = clock
        self._lock = threading.Lock()
        self._tickets: dict[int, Ticket] = {}
        self._parked: set[str] = set()
        self._next_id = 1

    def enter(self, plate: str, size: Size) -> Ticket | None:
        """Returns None when no suitable spot is free."""
        with self._lock:
            if plate in self._parked:
                raise ValueError(f"{plate} is already parked")
            spot = self._allocator.acquire(size)
            if spot is None:
                return None
            ticket = Ticket(self._next_id, plate, size, spot, self._clock())
            self._next_id += 1
            self._tickets[ticket.id] = ticket
            self._parked.add(plate)
            return ticket

    def leave(self, ticket_id: int, pay: Callable[[int, int], bool]) -> int | None:
        """Calls pay(ticket_id, cents). Returns the fee, or None if it was declined."""
        with self._lock:
            ticket = self._tickets.get(ticket_id)
            if ticket is None or ticket.state is not State.ACTIVE:
                raise ValueError("ticket is unknown, closed or being paid")
            fee = self._pricing.fee(ticket.size, self._clock() - ticket.entered_at)
            ticket.state = State.PAYING
        paid = False
        try:
            paid = fee == 0 or pay(ticket_id, fee)  # slow, so the lock is not held
        finally:  # also runs if pay raises
            with self._lock:
                if paid:
                    ticket.state = State.CLOSED
                    del self._tickets[ticket_id]  # a real system archives it
                    self._parked.remove(ticket.plate)
                    self._allocator.release(ticket.spot)
                else:
                    ticket.state = State.ACTIVE
        return fee if paid else None

    def free_spots(self) -> dict[Size, int]:
        with self._lock:
            return self._allocator.free_spots()


class FakeClock:
    def __init__(self) -> None:
        self.now = 0

    def __call__(self) -> int:
        return self.now


def raises(error: type[Exception], action: Callable[[], object]) -> bool:
    try:
        action()
    except error:
        return True
    return False


def accept(ticket_id: int, cents: int) -> bool:
    return True


def decline(ticket_id: int, cents: int) -> bool:
    return False


def broken(ticket_id: int, cents: int) -> bool:
    raise ConnectionError("gateway down")


pricing = DailyCap(HourlyPricing({Size.SMALL: 100, Size.MEDIUM: 200, Size.LARGE: 400}, free_seconds=600), cap=1500)
clock = FakeClock()
lot = ParkingLot(
    NearestFit([
        Spot("1-A", Size.SMALL, 5),
        Spot("1-B", Size.MEDIUM, 9),
        Spot("1-C", Size.MEDIUM, 2),
        Spot("2-A", Size.LARGE, 20),
    ]),
    pricing,
    clock,
)

# Allocation: nearest of the right size, then a larger one.
bike = lot.enter("BIKE", Size.SMALL)
car = lot.enter("CAR", Size.MEDIUM)
bike2 = lot.enter("BIKE2", Size.SMALL)
assert bike and car and bike2
assert (bike.spot.id, car.spot.id, bike2.spot.id) == ("1-A", "1-C", "1-B")
truck = lot.enter("TRUCK", Size.LARGE)
assert truck and truck.spot.id == "2-A"
assert lot.enter("LATE", Size.SMALL) is None
assert raises(ValueError, lambda: lot.enter("CAR", Size.MEDIUM))

# Failed payments keep the spot; a retry works; a used ticket does not.
clock.now = HOUR + 1
assert lot.leave(car.id, decline) is None
assert raises(ConnectionError, lambda: lot.leave(car.id, broken))
assert lot.free_spots()[Size.MEDIUM] == 0
assert raises(ValueError, lambda: lot.leave(car.id, lambda t, c: lot.leave(t, accept) is not None))  # double exit
assert lot.leave(car.id, accept) == 400  # two started hours
assert lot.free_spots()[Size.MEDIUM] == 1
assert raises(ValueError, lambda: lot.leave(car.id, accept))
assert lot.leave(bike2.id, accept) == 200  # small rate, although the spot is medium

# Pricing edges.
assert pricing.fee(Size.SMALL, 600) == 0
assert pricing.fee(Size.SMALL, 601) == 100
assert pricing.fee(Size.SMALL, HOUR) == 100
assert pricing.fee(Size.LARGE, 10 * HOUR) == 1500
assert pricing.fee(Size.LARGE, DAY + HOUR) == 1900

# 40 cars race for 10 spots.
race = ParkingLot(NearestFit([Spot(f"S{i}", Size.MEDIUM, i) for i in range(10)]), pricing, clock)
start = threading.Barrier(40)
got: list[Ticket | None] = [None] * 40


def drive_in(index: int) -> None:
    start.wait()
    got[index] = race.enter(f"P{index}", Size.MEDIUM)


threads = [threading.Thread(target=drive_in, args=(i,)) for i in range(40)]
for t in threads:
    t.start()
for t in threads:
    t.join()
winners = [t for t in got if t]
assert len(winners) == 10
assert len({t.spot.id for t in winners}) == 10
```

```cpp
#include <algorithm>
#include <array>
#include <atomic>
#include <cassert>
#include <functional>
#include <memory>
#include <mutex>
#include <optional>
#include <set>
#include <stdexcept>
#include <string>
#include <thread>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

constexpr long long HOUR = 3600;
constexpr long long DAY = 24 * HOUR;

enum class Size { Small, Medium, Large };
constexpr std::size_t SIZES = 3;
constexpr std::size_t index(Size size) { return static_cast<std::size_t>(size); }

enum class State { Active, Paying };  // closed tickets are removed

struct Spot {
    std::string id;
    Size size;
    int distance;
};

struct Ticket {
    int id;
    std::string plate;
    Size size;
    Spot spot;
    long long enteredAt;
    State state = State::Active;
};

using Counts = std::array<std::size_t, SIZES>;

// Not thread-safe by itself: ParkingLot calls it while holding its lock.
class SpotAllocator {
public:
    virtual ~SpotAllocator() = default;
    virtual std::optional<Spot> acquire(Size size) = 0;
    virtual void release(const Spot& spot) = 0;
    virtual Counts freeSpots() const = 0;
};

// Smallest size that fits, then nearest to the entrance.
class NearestFit : public SpotAllocator {
public:
    explicit NearestFit(const std::vector<Spot>& spots) {
        for (const auto& spot : spots) {
            if (!spots_.emplace(spot.id, spot).second) throw std::invalid_argument("spot IDs must be unique");
            release(spot);
        }
    }
    std::optional<Spot> acquire(Size size) override {
        for (std::size_t i = index(size); i < SIZES; ++i) {  // smallest first
            if (free_[i].empty()) continue;
            Spot spot = spots_.at(free_[i].begin()->second);
            free_[i].erase(free_[i].begin());
            return spot;
        }
        return std::nullopt;
    }
    void release(const Spot& spot) override { free_[index(spot.size)].insert({spot.distance, spot.id}); }
    Counts freeSpots() const override {
        Counts counts{};
        for (std::size_t i = 0; i < SIZES; ++i) counts[i] = free_[i].size();
        return counts;
    }

private:
    std::unordered_map<std::string, Spot> spots_;
    std::array<std::set<std::pair<int, std::string>>, SIZES> free_;
};

class Pricing {
public:
    virtual ~Pricing() = default;
    virtual long long fee(Size size, long long seconds) const = 0;  // cents
};

class HourlyPricing : public Pricing {
public:
    HourlyPricing(std::array<long long, SIZES> centsPerHour, long long freeSeconds)
        : rates_(centsPerHour), freeSeconds_(freeSeconds) {}
    long long fee(Size size, long long seconds) const override {
        if (seconds <= freeSeconds_) return 0;
        long long startedHours = (seconds + HOUR - 1) / HOUR;
        return startedHours * rates_[index(size)];
    }

private:
    std::array<long long, SIZES> rates_;
    long long freeSeconds_;
};

// Limits what another pricing may charge for each 24 hours.
class DailyCap : public Pricing {
public:
    DailyCap(std::unique_ptr<Pricing> inner, long long cap) : inner_(std::move(inner)), cap_(cap) {}
    long long fee(Size size, long long seconds) const override {
        long long fullDay = std::min(cap_, inner_->fee(size, DAY));
        return seconds / DAY * fullDay + std::min(cap_, inner_->fee(size, seconds % DAY));
    }

private:
    std::unique_ptr<Pricing> inner_;
    long long cap_;
};

class ParkingLot {
public:
    using Clock = std::function<long long()>;
    using Pay = std::function<bool(int ticketId, long long cents)>;

    ParkingLot(std::unique_ptr<SpotAllocator> allocator, std::shared_ptr<const Pricing> pricing, Clock clock)
        : allocator_(std::move(allocator)), pricing_(std::move(pricing)), clock_(std::move(clock)) {}

    // Returns nullopt when no suitable spot is free.
    std::optional<Ticket> enter(const std::string& plate, Size size) {
        std::lock_guard<std::mutex> lock(mutex_);
        if (parked_.count(plate)) throw std::invalid_argument(plate + " is already parked");
        auto spot = allocator_->acquire(size);
        if (!spot) return std::nullopt;
        Ticket ticket{nextId_++, plate, size, *spot, clock_()};
        tickets_.emplace(ticket.id, ticket);
        parked_.insert(plate);
        return ticket;  // a copy, so callers never see shared state
    }

    // Returns the fee, or nullopt if the payment was declined.
    std::optional<long long> leave(int ticketId, const Pay& pay) {
        long long fee = 0;
        {
            std::lock_guard<std::mutex> lock(mutex_);
            auto it = tickets_.find(ticketId);
            if (it == tickets_.end() || it->second.state != State::Active)
                throw std::invalid_argument("ticket is unknown, closed or being paid");
            fee = pricing_->fee(it->second.size, clock_() - it->second.enteredAt);
            it->second.state = State::Paying;
        }
        bool paid = false;
        try {
            paid = fee == 0 || pay(ticketId, fee);  // slow, so the lock is not held
        } catch (...) {
            finish(ticketId, false);
            throw;
        }
        finish(ticketId, paid);
        return paid ? std::optional<long long>(fee) : std::nullopt;
    }

    Counts freeSpots() const {
        std::lock_guard<std::mutex> lock(mutex_);
        return allocator_->freeSpots();
    }

private:
    void finish(int ticketId, bool paid) {
        std::lock_guard<std::mutex> lock(mutex_);
        auto it = tickets_.find(ticketId);  // present: nobody else may touch a Paying ticket
        if (!paid) {
            it->second.state = State::Active;
            return;
        }
        allocator_->release(it->second.spot);
        parked_.erase(it->second.plate);
        tickets_.erase(it);  // a real system archives it
    }

    mutable std::mutex mutex_;
    std::unique_ptr<SpotAllocator> allocator_;
    std::shared_ptr<const Pricing> pricing_;
    Clock clock_;
    std::unordered_map<int, Ticket> tickets_;
    std::unordered_set<std::string> parked_;
    int nextId_ = 1;
};

template <typename Error, typename F>
bool raises(F action) {
    try {
        action();
    } catch (const Error&) {
        return true;
    }
    return false;
}

int main() {
    auto pricing = std::make_shared<DailyCap>(
        std::make_unique<HourlyPricing>(std::array<long long, SIZES>{100, 200, 400}, 600), 1500);
    long long now = 0;
    auto clock = [&now] { return now; };
    ParkingLot lot(std::make_unique<NearestFit>(std::vector<Spot>{{"1-A", Size::Small, 5},
                                                                 {"1-B", Size::Medium, 9},
                                                                 {"1-C", Size::Medium, 2},
                                                                 {"2-A", Size::Large, 20}}),
                   pricing, clock);
    auto accept = [](int, long long) { return true; };
    auto decline = [](int, long long) { return false; };
    auto broken = [](int, long long) -> bool { throw std::runtime_error("gateway down"); };

    // Allocation: nearest of the right size, then a larger one.
    auto bike = lot.enter("BIKE", Size::Small);
    auto car = lot.enter("CAR", Size::Medium);
    auto bike2 = lot.enter("BIKE2", Size::Small);
    auto truck = lot.enter("TRUCK", Size::Large);
    assert(bike && bike->spot.id == "1-A");
    assert(car && car->spot.id == "1-C");
    assert(bike2 && bike2->spot.id == "1-B");
    assert(truck && truck->spot.id == "2-A");
    assert(!lot.enter("LATE", Size::Small));
    assert(raises<std::invalid_argument>([&] { lot.enter("CAR", Size::Medium); }));

    // Failed payments keep the spot; a retry works; a used ticket does not.
    now = HOUR + 1;
    assert(!lot.leave(car->id, decline));
    assert(raises<std::runtime_error>([&] { lot.leave(car->id, broken); }));
    assert(lot.freeSpots()[index(Size::Medium)] == 0);
    assert(raises<std::invalid_argument>([&] {  // double exit
        lot.leave(car->id, [&](int id, long long) { return lot.leave(id, accept).has_value(); });
    }));
    assert(lot.leave(car->id, accept) == 400);  // two started hours
    assert(lot.freeSpots()[index(Size::Medium)] == 1);
    assert(raises<std::invalid_argument>([&] { lot.leave(car->id, accept); }));
    assert(lot.leave(bike2->id, accept) == 200);  // small rate, although the spot is medium

    // Pricing edges.
    assert(pricing->fee(Size::Small, 600) == 0);
    assert(pricing->fee(Size::Small, 601) == 100);
    assert(pricing->fee(Size::Small, HOUR) == 100);
    assert(pricing->fee(Size::Large, 10 * HOUR) == 1500);
    assert(pricing->fee(Size::Large, DAY + HOUR) == 1900);

    // 40 cars race for 10 spots.
    std::vector<Spot> spots;
    for (int i = 0; i < 10; ++i) spots.push_back({"S" + std::to_string(i), Size::Medium, i});
    ParkingLot race(std::make_unique<NearestFit>(spots), pricing, clock);
    std::vector<std::optional<Ticket>> got(40);
    std::atomic<bool> go{false};
    std::vector<std::thread> threads;
    for (int i = 0; i < 40; ++i)
        threads.emplace_back([&, i] {
            while (!go) std::this_thread::yield();
            got[i] = race.enter("P" + std::to_string(i), Size::Medium);
        });
    go = true;
    for (auto& t : threads) t.join();
    std::set<std::string> taken;
    int winners = 0;
    for (auto& ticket : got)
        if (ticket) {
            ++winners;
            taken.insert(ticket->spot.id);
        }
    assert(winners == 10 && taken.size() == 10);
}
```

## Concurrency considerations

- **One lock per lot.** Choosing a spot, marking it taken and creating the ticket form one step. The work takes microseconds and cars arrive seconds apart, so finer locks buy nothing. Say that before anyone asks.
- **Do not check then act.** `if lot.free_spots()[size] > 0: lot.enter(...)` is a race. Call `enter` and handle "none". The count is only for the display board.
- **No lock while paying.** The `PAYING` state protects the ticket instead.
- **Payment timeout.** An exception does not prove the card was not charged. That is why `pay` receives the ticket ID: use it to build an idempotency key, so a retry returns the first charge. The amount must match on that retry, so a real system stores the quoted fee with the attempt.
- **Several servers.** This lock covers one process. With a database, claim a spot with `UPDATE spots SET taken = true WHERE id = ? AND taken = false` and check that one row changed.

## Likely extensions

| Request | Where it goes |
|---|---|
| Spread cars across levels | A new `SpotAllocator` |
| Weekend price or lost ticket | A new `Pricing`, or a wrapper. Weekend pricing needs entry and exit times, so widen the interface from a duration to both times |
| Electric charging, disabled access | Spots get a set of features, and `enter` takes required features. The allocator filters. Do not add a subclass for each combination |
| Reservations | A spot can be held until a time. The allocator must know about future holds, so this is a real change, not a new strategy |
| Display board | Publish an event after the lock is released |

Being honest about which extensions *do not* fit scores better than claiming everything does.

## What a senior candidate says

> "I will put allocation and pricing behind interfaces, because you told me both will change. I am not adding a vehicle hierarchy or a gate class, since no rule needs them yet."

## Rubric

- Asks about spot fit, pricing and payment failure before coding
- States the invariants and keeps check and update under one lock
- Separates allocation and pricing from the lot itself
- Avoids subclasses that differ only in data
- Does not hold the lock during payment, and prevents a double exit
- Uses an injected clock and whole-cent money
- Tests a full lot, fallback to a larger spot, fee boundaries and a race
- Says plainly which extensions need a design change

## Sources

- [AlgoMaster: design parking lot](https://algomaster.io/learn/lld/design-parking-lot)
- [Tech Interview: parking lot low-level design](https://www.techinterview.org/post/3233464130/lld-parking-lot/)
- [ByteByteGo: design a parking lot](https://bytebytego.com/courses/object-oriented-design-interview/design-a-parking-lot)
