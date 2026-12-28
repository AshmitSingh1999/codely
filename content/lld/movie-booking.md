# Movie booking with seat locks

Customers pick seats, get a few minutes to pay, and either receive a booking or lose the seats. The hard part is not the class diagram. It is what happens when two people want one seat, and when a hold runs out *while the bank is still working*.

## Requirements

| Question | Answer assumed here |
|---|---|
| How long is a hold? | A setting, such as 8 minutes. It is not extended |
| Several seats at once? | Yes, up to a maximum, and all or nothing |
| What if one seat is taken? | The whole request is refused and the customer picks again |
| What if the card is declined? | The seats stay held until the original deadline, so the customer can retry |
| What if the bank times out? | We do not know whether money moved, so the seats stay taken until we do |
| Is the price fixed? | Yes, when the hold is made |
| How many servers? | One process here. The database version is described below |
| Out of scope | Search, seat maps, refunds, login |

Rules that must always hold:

1. A seat belongs to at most one live hold or booking.
2. A customer never holds part of a request.
3. Seats are never given away while a charge for them may still succeed.
4. One hold never has two charges running at once.

## Entities and relationships

```mermaid
classDiagram
  class BookingService {
    -shows
    -charge
    +pay(showId, holdId, user) PayResult
  }
  class Show {
    -prices
    -owner
    -holds
    -lock
    -clock
    +available() Seats
    +hold(user, seats) Hold
    +release(holdId, user) bool
    +startPayment(holdId, user)
    +settle(holdId, attempt, paid) bool
  }
  class Hold {
    id
    user
    seats
    amount
    expiresAt
    state
    attempt
  }
  class State {
    <<enumeration>>
    HELD
    PAYING
    BOOKED
  }
  BookingService "1" --> "many" Show
  BookingService ..> PaymentGateway : charges without a lock
  Show "1" *-- "many" Hold
  Hold --> State
```

`Movie`, `Cinema` and `Screen` are left out on purpose. They are read-only details that no rule here depends on. Say so, then add them if asked.

The life of a hold:

```mermaid
stateDiagram-v2
  [*] --> HELD : hold
  HELD --> PAYING : startPayment
  PAYING --> BOOKED : settle, paid
  PAYING --> HELD : settle, declined
  HELD --> [*] : deadline or release
  BOOKED --> [*]
```

## Key design decisions

| Decision | Alternative | Why this one |
|---|---|---|
| A `PAYING` state that cannot expire | Check the deadline again after the charge | The customer would pay and get no seat, so every slow payment would become a refund |
| Charge outside the lock | Hold the lock while charging | One slow bank call would freeze the whole show |
| Expiry is checked when a seat is looked at | A timer that frees seats | A late or crashed timer would keep seats blocked. The check is exact and needs no thread |
| One lock per show | One lock per seat | A request touches several seats and one lock makes that a single step. Shows still run in parallel |
| Taking an expired seat removes the whole old hold | Remove only that seat | A hold either exists with all its seats or not at all |
| A taken seat returns "none" | An exception | Losing a seat is normal. Asking for seat Z9 is a bug, so that raises |
| A new key for each attempt | The hold ID as the key | The bank may replay the first "declined" for a repeated key, so a second card could never work |

**When the bank's answer is unknown,** the service returns `PENDING` and frees nothing. A webhook or a reconciliation job later calls `settle` with the final answer. `settle` checks the attempt number, so repeated and out-of-date answers do nothing.

## Solution

```python
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from enum import Enum


class State(Enum):
    HELD = "held"  # the customer has until expires_at to pay
    PAYING = "paying"  # a charge is in flight: this hold cannot expire
    BOOKED = "booked"


class PayResult(Enum):
    BOOKED = "booked"
    DECLINED = "declined"  # still held until the original deadline
    PENDING = "pending"  # a charge is in flight, or its outcome is unknown
    GONE = "gone"  # expired, released, or not this user's hold


@dataclass
class Hold:
    id: int
    user: str
    seats: tuple[str, ...]
    amount: int
    expires_at: int
    state: State = State.HELD
    attempt: int = 0  # number of charges started


class Show:
    """All state for one screening. Every public method takes the lock once."""

    def __init__(self, prices: dict[str, int], hold_ms: int, max_seats: int, clock: Callable[[], int]) -> None:
        self._prices = prices
        self._hold_ms = hold_ms
        self._max_seats = max_seats
        self._clock = clock
        self._lock = threading.Lock()
        self._owner: dict[str, int] = {}  # seat -> hold id; a missing seat is free
        self._holds: dict[int, Hold] = {}
        self._next_id = 1

    def available(self) -> list[str]:
        with self._lock:
            now = self._clock()
            return [seat for seat in self._prices if self._is_free(seat, now)]

    def hold(self, user: str, seats: list[str]) -> Hold | None:
        """Holds every seat, or none of them and returns None."""
        if not 1 <= len(seats) <= self._max_seats or len(set(seats)) != len(seats):
            raise ValueError("bad number of seats, or a repeated seat")
        if any(seat not in self._prices for seat in seats):
            raise ValueError("unknown seat")
        with self._lock:
            now = self._clock()
            if not all(self._is_free(seat, now) for seat in seats):
                return None
            for seat in seats:  # nothing below can fail, so the change is all or nothing
                if seat in self._owner:
                    self._remove(self._holds[self._owner[seat]])  # expired: frees all its seats
            hold = Hold(self._next_id, user, tuple(seats), sum(self._prices[s] for s in seats), now + self._hold_ms)
            self._next_id += 1
            self._holds[hold.id] = hold
            for seat in seats:
                self._owner[seat] = hold.id
            return replace(hold)  # a copy: the caller must not see or change live state

    def release(self, hold_id: int, user: str) -> bool:
        """The customer pressed back. Refused once payment has started."""
        with self._lock:
            hold = self._find(hold_id, user)
            if hold is None or hold.state is not State.HELD:
                return False
            self._remove(hold)
            return True

    def start_payment(self, hold_id: int, user: str) -> tuple[PayResult, int, int]:
        """Returns (PENDING, attempt, amount) with attempt > 0 when the caller must charge."""
        with self._lock:
            hold = self._find(hold_id, user)
            if hold is None:
                return PayResult.GONE, 0, 0
            if hold.state is State.BOOKED:
                return PayResult.BOOKED, 0, 0
            if hold.state is State.PAYING:
                return PayResult.PENDING, 0, 0  # someone else is already charging
            hold.state = State.PAYING
            hold.attempt += 1
            return PayResult.PENDING, hold.attempt, hold.amount

    def settle(self, hold_id: int, attempt: int, paid: bool) -> bool:
        """Records the final answer for one charge. Repeated or stale answers are ignored."""
        with self._lock:
            hold = self._holds.get(hold_id)
            if hold is None or hold.state is not State.PAYING or hold.attempt != attempt:
                return False
            hold.state = State.BOOKED if paid else State.HELD
            return True

    def _expired(self, hold: Hold, now: int) -> bool:
        return hold.state is State.HELD and now >= hold.expires_at

    def _is_free(self, seat: str, now: int) -> bool:
        return seat not in self._owner or self._expired(self._holds[self._owner[seat]], now)

    def _find(self, hold_id: int, user: str) -> Hold | None:
        hold = self._holds.get(hold_id)
        if hold is None or hold.user != user or self._expired(hold, self._clock()):
            return None
        return hold

    def _remove(self, hold: Hold) -> None:
        for seat in hold.seats:
            del self._owner[seat]
        del self._holds[hold.id]


# charge(idempotency_key, amount) -> True if paid, False if declined. Raises if the outcome is unknown.
Charge = Callable[[str, int], bool]


class BookingService:
    def __init__(self, shows: dict[str, Show], charge: Charge) -> None:
        self.shows = shows  # fixed after start-up, so reading it needs no lock
        self._charge = charge

    def pay(self, show_id: str, hold_id: int, user: str) -> PayResult:
        show = self.shows[show_id]
        status, attempt, amount = show.start_payment(hold_id, user)
        if attempt == 0:
            return status
        try:
            paid = self._charge(f"{show_id}:{hold_id}:{attempt}", amount)  # no lock is held here
        except Exception:
            return PayResult.PENDING  # maybe charged: keep the seats until settle() is called
        show.settle(hold_id, attempt, paid)
        return PayResult.BOOKED if paid else PayResult.DECLINED


now = [0]
charges: list[tuple[str, int]] = []
during_charge: list[Callable[[], None]] = []  # lets a test act while the bank is thinking
answers: list[bool | Exception] = []  # empty means "paid"


def bank(key: str, amount: int) -> bool:
    charges.append((key, amount))
    for action in during_charge:
        action()
    answer = answers.pop(0) if answers else True
    if isinstance(answer, Exception):
        raise answer
    return answer


def new_show(seats: int = 5, clock: Callable[[], int] = lambda: now[0]) -> Show:
    return Show({f"A{i}": 200 for i in range(1, seats + 1)}, hold_ms=1000, max_seats=4, clock=clock)


# Holds are all or nothing.
show = new_show()
service = BookingService({"s1": show}, bank)
ann = show.hold("ann", ["A1", "A2"])
assert ann and ann.amount == 400
assert show.hold("bob", ["A2", "A3"]) is None
assert show.available() == ["A3", "A4", "A5"]  # A3 was not left behind
for bad in ([], ["A3", "A3"], ["Z9"], ["A1", "A2", "A3", "A4", "A5"]):
    try:
        show.hold("bob", bad)
        raise AssertionError("expected ValueError")
    except ValueError:
        pass

# A hold ends exactly at its deadline, and taking one of its seats frees the others.
now[0] = 999
assert show.hold("bob", ["A2"]) is None
now[0] = 1000
bob = show.hold("bob", ["A2", "A3"])
assert bob and show.available() == ["A1", "A4", "A5"]
assert service.pay("s1", ann.id, "ann") is PayResult.GONE and charges == []

# Payment: only the owner, only once.
assert service.pay("s1", bob.id, "eve") is PayResult.GONE
assert service.pay("s1", bob.id, "bob") is PayResult.BOOKED
assert service.pay("s1", bob.id, "bob") is PayResult.BOOKED  # a repeated click
assert charges == [("s1:2:1", 400)]
assert not show.release(bob.id, "bob")
now[0] = 50_000
assert show.hold("cat", ["A3"]) is None  # a booking never expires

# The deadline passes while the bank is working: the seat still belongs to the payer.
cat = show.hold("cat", ["A4"])
assert cat
rivals: list[Hold | None] = []


def rival_tries() -> None:
    now[0] += 5000
    rivals.append(show.hold("dan", ["A4"]))  # would deadlock if pay() held the lock


during_charge.append(rival_tries)
assert service.pay("s1", cat.id, "cat") is PayResult.BOOKED and rivals == [None]
during_charge.clear()

# Declined: try again before the deadline, with a new key.
dan = show.hold("dan", ["A5"])
assert dan
answers.append(False)
assert service.pay("s1", dan.id, "dan") is PayResult.DECLINED and "A5" not in show.available()
# Unknown outcome: the seat stays taken until the bank's answer arrives.
answers.append(TimeoutError())
assert service.pay("s1", dan.id, "dan") is PayResult.PENDING
now[0] += 5000
assert service.pay("s1", dan.id, "dan") is PayResult.PENDING and "A5" not in show.available()
assert [key for key, _ in charges[-2:]] == ["s1:4:1", "s1:4:2"]
assert not show.settle(dan.id, 1, True)  # an answer for an old attempt changes nothing
assert show.settle(dan.id, 2, False)
assert show.available() == ["A1", "A5"]  # not paid, and the deadline has passed

eve = show.hold("eve", ["A5"])
assert eve and show.release(eve.id, "eve") and show.available() == ["A1", "A5"]


def run_together(count: int, action: Callable[[int], None]) -> None:
    start = threading.Barrier(count)

    def body(index: int) -> None:
        start.wait()
        action(index)

    threads = [threading.Thread(target=body, args=(i,)) for i in range(count)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()


# 40 threads want one seat.
race = new_show(seats=1)
wins: list[Hold | None] = [None] * 40


def want_a1(index: int) -> None:
    wins[index] = race.hold(f"u{index}", ["A1"])


run_together(40, want_a1)
winners = [hold for hold in wins if hold]
assert len(winners) == 1

# The winner clicks "pay" on 8 devices: one charge.
charges.clear()
race_service = BookingService({"r": race}, bank)
run_together(8, lambda index: race_service.pay("r", winners[0].id, winners[0].user) and None)
assert len(charges) == 1 and race.start_payment(winners[0].id, winners[0].user)[0] is PayResult.BOOKED

# 20 threads want overlapping pairs: no seat has two owners and nobody holds half a pair.
pairs = new_show(seats=21)
got: list[Hold | None] = [None] * 20


def want_pair(index: int) -> None:
    got[index] = pairs.hold(f"u{index}", [f"A{index + 2}", f"A{index + 1}"])


run_together(20, want_pair)
taken = [seat for hold in got if hold for seat in hold.seats]
assert taken and len(taken) == len(set(taken))
assert len(pairs.available()) == 21 - len(taken)
assert new_show(clock=lambda: time.monotonic_ns() // 1_000_000).hold("real clock", ["A1"])
```

```cpp
#include <algorithm>
#include <atomic>
#include <cassert>
#include <chrono>
#include <cstdint>
#include <functional>
#include <map>
#include <memory>
#include <mutex>
#include <optional>
#include <set>
#include <stdexcept>
#include <string>
#include <thread>
#include <unordered_map>
#include <utility>
#include <vector>

using Millis = std::int64_t;
using Clock = std::function<Millis()>;

enum class State {
    Held,    // the customer has until expiresAt to pay
    Paying,  // a charge is in flight: this hold cannot expire
    Booked
};

enum class PayResult {
    Booked,
    Declined,  // still held until the original deadline
    Pending,   // a charge is in flight, or its outcome is unknown
    Gone       // expired, released, or not this user's hold
};

struct Hold {
    int id;
    std::string user;
    std::vector<std::string> seats;
    int amount;
    Millis expiresAt;
    State state = State::Held;
    int attempt = 0;  // number of charges started
};

struct PaymentStart {
    PayResult status;
    int attempt = 0;  // above 0 when the caller must charge
    int amount = 0;
};

// All state for one screening. Every public method takes the lock once.
class Show {
public:
    Show(std::map<std::string, int> prices, Millis holdMs, std::size_t maxSeats, Clock clock)
        : prices_(std::move(prices)), holdMs_(holdMs), maxSeats_(maxSeats), clock_(std::move(clock)) {}

    std::vector<std::string> available() const {
        std::lock_guard<std::mutex> lock(mutex_);
        Millis now = clock_();
        std::vector<std::string> free;
        for (auto& [seat, price] : prices_)
            if (isFree(seat, now)) free.push_back(seat);
        return free;
    }

    // Holds every seat, or none of them and returns nullopt. The result is a copy.
    std::optional<Hold> hold(const std::string& user, const std::vector<std::string>& seats) {
        if (seats.empty() || seats.size() > maxSeats_ ||
            std::set<std::string>(seats.begin(), seats.end()).size() != seats.size())
            throw std::invalid_argument("bad number of seats, or a repeated seat");
        int amount = 0;
        for (auto& seat : seats) {
            auto it = prices_.find(seat);
            if (it == prices_.end()) throw std::invalid_argument("unknown seat");
            amount += it->second;
        }
        std::lock_guard<std::mutex> lock(mutex_);
        Millis now = clock_();
        if (!std::all_of(seats.begin(), seats.end(), [&](auto& seat) { return isFree(seat, now); }))
            return std::nullopt;
        for (auto& seat : seats)
            if (auto it = owner_.find(seat); it != owner_.end())
                remove(it->second);  // expired: frees all its seats
        Hold hold{nextId_++, user, seats, amount, now + holdMs_};
        holds_.emplace(hold.id, hold);
        for (auto& seat : seats) owner_[seat] = hold.id;
        return hold;
    }

    // The customer pressed back. Refused once payment has started.
    bool release(int holdId, const std::string& user) {
        std::lock_guard<std::mutex> lock(mutex_);
        Hold* hold = find(holdId, user);
        if (!hold || hold->state != State::Held) return false;
        remove(holdId);
        return true;
    }

    PaymentStart startPayment(int holdId, const std::string& user) {
        std::lock_guard<std::mutex> lock(mutex_);
        Hold* hold = find(holdId, user);
        if (!hold) return {PayResult::Gone};
        if (hold->state == State::Booked) return {PayResult::Booked};
        if (hold->state == State::Paying) return {PayResult::Pending};  // someone else is already charging
        hold->state = State::Paying;
        return {PayResult::Pending, ++hold->attempt, hold->amount};
    }

    // Records the final answer for one charge. Repeated or stale answers are ignored.
    bool settle(int holdId, int attempt, bool paid) {
        std::lock_guard<std::mutex> lock(mutex_);
        auto it = holds_.find(holdId);
        if (it == holds_.end() || it->second.state != State::Paying || it->second.attempt != attempt) return false;
        it->second.state = paid ? State::Booked : State::Held;
        return true;
    }

private:
    static bool expired(const Hold& hold, Millis now) { return hold.state == State::Held && now >= hold.expiresAt; }

    bool isFree(const std::string& seat, Millis now) const {
        auto it = owner_.find(seat);
        return it == owner_.end() || expired(holds_.at(it->second), now);
    }
    Hold* find(int holdId, const std::string& user) {
        auto it = holds_.find(holdId);
        if (it == holds_.end() || it->second.user != user || expired(it->second, clock_())) return nullptr;
        return &it->second;
    }
    void remove(int holdId) {
        auto it = holds_.find(holdId);
        for (auto& seat : it->second.seats) owner_.erase(seat);
        holds_.erase(it);
    }

    const std::map<std::string, int> prices_;
    const Millis holdMs_;
    const std::size_t maxSeats_;
    Clock clock_;
    mutable std::mutex mutex_;
    std::unordered_map<std::string, int> owner_;  // seat -> hold id; a missing seat is free
    std::unordered_map<int, Hold> holds_;
    int nextId_ = 1;
};

// charge(idempotencyKey, amount): true if paid, false if declined. Throws if the outcome is unknown.
using Charge = std::function<bool(const std::string&, int)>;

class BookingService {
public:
    BookingService(std::map<std::string, std::shared_ptr<Show>> shows, Charge charge)
        : shows_(std::move(shows)), charge_(std::move(charge)) {}

    PayResult pay(const std::string& showId, int holdId, const std::string& user) {
        Show& show = *shows_.at(showId);
        PaymentStart start = show.startPayment(holdId, user);
        if (start.attempt == 0) return start.status;
        bool paid = false;
        try {  // no lock is held here
            paid = charge_(showId + ":" + std::to_string(holdId) + ":" + std::to_string(start.attempt), start.amount);
        } catch (const std::exception&) {
            return PayResult::Pending;  // maybe charged: keep the seats until settle() is called
        }
        show.settle(holdId, start.attempt, paid);
        return paid ? PayResult::Booked : PayResult::Declined;
    }

private:
    const std::map<std::string, std::shared_ptr<Show>> shows_;  // fixed after start-up, so reading needs no lock
    Charge charge_;
};

std::shared_ptr<Show> newShow(int seats, Clock clock) {
    std::map<std::string, int> prices;
    for (int i = 1; i <= seats; ++i) prices["A" + std::to_string(i)] = 200;
    return std::make_shared<Show>(prices, 1000, 4, std::move(clock));
}

void runTogether(int count, const std::function<void(int)>& action) {
    std::atomic<bool> go{false};
    std::vector<std::thread> threads;
    for (int i = 0; i < count; ++i)
        threads.emplace_back([&, i] {
            while (!go) std::this_thread::yield();
            action(i);
        });
    go = true;
    for (auto& t : threads) t.join();
}

int main() {
    using Seats = std::vector<std::string>;
    Millis now = 0;
    auto clock = [&now] { return now; };

    enum class Answer { Paid, Declined, Timeout };
    Answer answer = Answer::Paid;
    std::vector<std::pair<std::string, int>> charges;
    std::function<void()> duringCharge = [] {};  // lets a test act while the bank is thinking
    auto bank = [&](const std::string& key, int amount) {
        charges.emplace_back(key, amount);
        duringCharge();
        if (answer == Answer::Timeout) throw std::runtime_error("timeout");
        return answer == Answer::Paid;
    };

    // Holds are all or nothing.
    auto show = newShow(5, clock);
    BookingService service({{"s1", show}}, bank);
    auto ann = show->hold("ann", {"A1", "A2"});
    assert(ann && ann->amount == 400);
    assert(!show->hold("bob", {"A2", "A3"}));
    assert(show->available() == (Seats{"A3", "A4", "A5"}));  // A3 was not left behind
    for (auto& bad : {Seats{}, Seats{"A3", "A3"}, Seats{"Z9"}, Seats{"A1", "A2", "A3", "A4", "A5"}}) {
        bool rejected = false;
        try {
            show->hold("bob", bad);
        } catch (const std::invalid_argument&) {
            rejected = true;
        }
        assert(rejected);
    }

    // A hold ends exactly at its deadline, and taking one of its seats frees the others.
    now = 999;
    assert(!show->hold("bob", {"A2"}));
    now = 1000;
    auto bob = show->hold("bob", {"A2", "A3"});
    assert(bob && show->available() == (Seats{"A1", "A4", "A5"}));
    assert(service.pay("s1", ann->id, "ann") == PayResult::Gone && charges.empty());

    // Payment: only the owner, only once.
    assert(service.pay("s1", bob->id, "eve") == PayResult::Gone);
    assert(service.pay("s1", bob->id, "bob") == PayResult::Booked);
    assert(service.pay("s1", bob->id, "bob") == PayResult::Booked);  // a repeated click
    assert(charges.size() == 1 && charges[0] == std::make_pair(std::string("s1:2:1"), 400));
    assert(!show->release(bob->id, "bob"));
    now = 50'000;
    assert(!show->hold("cat", {"A3"}));  // a booking never expires

    // The deadline passes while the bank is working: the seat still belongs to the payer.
    auto cat = show->hold("cat", {"A4"});
    assert(cat);
    bool rivalTried = false, rivalWon = false;
    duringCharge = [&] {
        now += 5000;
        rivalTried = true;
        rivalWon = show->hold("dan", {"A4"}).has_value();  // would deadlock if pay() held the lock
    };
    assert(service.pay("s1", cat->id, "cat") == PayResult::Booked && rivalTried && !rivalWon);
    duringCharge = [] {};

    // Declined: try again before the deadline, with a new key.
    auto dan = show->hold("dan", {"A5"});
    assert(dan);
    answer = Answer::Declined;
    assert(service.pay("s1", dan->id, "dan") == PayResult::Declined && show->available() == Seats{"A1"});
    // Unknown outcome: the seat stays taken until the bank's answer arrives.
    answer = Answer::Timeout;
    assert(service.pay("s1", dan->id, "dan") == PayResult::Pending);
    now += 5000;
    assert(service.pay("s1", dan->id, "dan") == PayResult::Pending && show->available() == Seats{"A1"});
    assert(charges[charges.size() - 2].first == "s1:4:1" && charges.back().first == "s1:4:2");
    assert(!show->settle(dan->id, 1, true));  // an answer for an old attempt changes nothing
    assert(show->settle(dan->id, 2, false));
    assert(show->available() == (Seats{"A1", "A5"}));  // not paid, and the deadline has passed
    answer = Answer::Paid;

    auto eve = show->hold("eve", {"A5"});
    assert(eve && show->release(eve->id, "eve") && show->available() == (Seats{"A1", "A5"}));

    // 40 threads want one seat.
    auto race = newShow(1, clock);
    std::vector<std::optional<Hold>> wins(40);
    runTogether(40, [&](int i) { wins[i] = race->hold("u" + std::to_string(i), {"A1"}); });
    assert(std::count_if(wins.begin(), wins.end(), [](auto& hold) { return hold.has_value(); }) == 1);
    Hold winner = **std::find_if(wins.begin(), wins.end(), [](auto& hold) { return hold.has_value(); });

    // The winner clicks "pay" on 8 devices: one charge.
    std::atomic<int> charged{0};
    BookingService raceService({{"r", race}}, [&](const std::string&, int) {
        ++charged;
        return true;
    });
    runTogether(8, [&](int) { raceService.pay("r", winner.id, winner.user); });
    assert(charged == 1 && race->startPayment(winner.id, winner.user).status == PayResult::Booked);

    // 20 threads want overlapping pairs: no seat has two owners and nobody holds half a pair.
    auto pairs = newShow(21, clock);
    std::vector<std::optional<Hold>> got(20);
    runTogether(20, [&](int i) {
        got[i] = pairs->hold("u" + std::to_string(i), {"A" + std::to_string(i + 2), "A" + std::to_string(i + 1)});
    });
    std::size_t taken = 0;
    std::set<std::string> distinct;
    for (auto& hold : got)
        if (hold) {
            taken += hold->seats.size();
            distinct.insert(hold->seats.begin(), hold->seats.end());
        }
    assert(taken > 0 && taken == distinct.size());
    assert(pairs->available().size() == 21 - taken);

    auto steadyMs = [] {
        using namespace std::chrono;
        return duration_cast<milliseconds>(steady_clock::now().time_since_epoch()).count();
    };
    assert(newShow(1, steadyMs)->hold("real clock", {"A1"}));
}
```

## Concurrency considerations

- **Check every seat, then change every seat, under one lock.** Locking seat by seat needs a rollback when the third one is taken, and a fixed order to avoid deadlock.
- **Two short locked steps with the charge between them.** `startPayment` moves the hold to `PAYING`. A second click then finds `PAYING` and does not charge.
- **The deadline is one instant.** At `now >= expiresAt` the hold is dead for everybody: the owner cannot pay, and others can take the seat. There is no gap and no overlap.
- **Memory stays bounded without a sweeper.** Every stored hold owns at least one seat, so there are never more holds than seats.
- **`available()` is only a hint.** A seat can be taken right after the screen is drawn. Only `hold` decides.
- **Stuck payments.** If no answer ever comes, the seats stay in `PAYING`. Alert on old ones, ask the bank about them, and never guess.

**Several servers.** The lock must move to the database. In one short transaction, lock the seat rows in a fixed order, check that all of them are free, and update them:

```sql
SELECT seat_id FROM show_seats
WHERE show_id = :show AND seat_id = ANY(:seats)
  AND (status = 'FREE' OR (status = 'HELD' AND held_until <= now()))
ORDER BY seat_id FOR UPDATE;
-- Fewer rows than seats asked for: roll back. Otherwise update them and commit.
```

The fixed order prevents deadlock between overlapping requests. Do not keep the transaction open while the customer pays. The hold is a row with a deadline, not a database lock. A Redis key with a time limit can shed load in front, but the database must still decide who owns the seat.

## Likely extensions

| Request | How the design takes it |
|---|---|
| Limit seats per customer per show | Count that user's live holds inside `hold`, under the same lock |
| Prices by seat type, time or demand | A pricing strategy passed to `Show`. The hold already stores the agreed amount |
| Offer the best seats together | A `SeatPicker` proposes seats, then `hold` confirms. If it loses the race, pick again |
| Cancel a booking and refund | A `REFUNDING` state, with the same two steps around the bank call |
| Waiting list | When seats are released, publish an event. Notify after unlocking |
| Extend the hold once | Change `expiresAt` under the lock, with a maximum |
| Very popular release | A waiting room in front of the service, so fewer customers compete for each show |

## What a senior candidate says

> "I would first ask what happens if the hold ends during payment, because that decides the state machine. I freeze the hold while a charge is in flight. The cost is a seat that stays blocked if the bank never answers, so I need reconciliation and an alert."

## Rubric

- Asks about hold length, partial requests, declined cards and unknown payment results
- Makes a multi-seat hold all or nothing
- Has explicit states and prevents expiry during a charge
- Calls the payment provider outside the lock, with an idempotency key
- Handles repeated clicks and repeated answers without a second charge
- Expires holds by comparing times, with an injected clock
- Shows one winner when many threads want the same seat
- Explains how the database enforces the rule across servers

## Sources

- [PostgreSQL: explicit locking, row locks and deadlocks](https://www.postgresql.org/docs/current/explicit-locking.html)
- [Stripe: idempotent requests](https://docs.stripe.com/api/idempotent_requests)
- [Stripe: advanced error handling](https://docs.stripe.com/error-low-level)
