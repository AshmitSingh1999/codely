# How to run a machine-coding round

You get a short problem statement and 60 to 90 minutes to produce code that runs. The usual criteria are: does it work, is it readable, are responsibilities clear, does it handle bad input, and could you add a feature without rewriting it. Formats vary, so ask at the start whether you need a command-line parser, tests or persistence, and whether the round ends with a discussion.

**The rule that matters most: have something runnable by halfway.** A clean design that does not run usually fails. A smaller scope that runs, with named gaps, can pass.

## Minute by minute

| 60 min | 90 min | Do | Stop when |
|---|---|---|---|
| 0-5 | 0-7 | Read twice. Split into must-have and later. Ask 3-5 questions | Scope is written as comments |
| 5-10 | 7-15 | List entities, operations and invariants. Choose data structures | You can say the main call in one line |
| 10-15 | 15-22 | Create types, method signatures and an empty demo that runs | It compiles or imports |
| 15-35 | 22-52 | Build the main flow end to end, then the other must-haves | The demo shows the main flow |
| 35-45 | 52-70 | Bad input, rule violations, asserts for boundaries | Each invariant has a check |
| 45-52 | 70-80 | One extension point or concurrency, if asked | Demo still passes |
| 52-60 | 80-90 | Rename, delete dead code, run it all, explain trade-offs | Nothing is half-finished |

Run the code at least every 10 minutes. If you are stuck for 5 minutes, simplify and leave a comment naming the gap.

## Questions that change the code

- Which operations are essential to demonstrate today?
- Is in-memory storage acceptable? (Almost always yes.)
- Can several threads call this at once?
- What should happen on conflict: reject, queue or pick another?
- Which rule is likely to change next?

## Design in five minutes

1. **Nouns** become candidate classes. Drop any with no data or behaviour.
2. **Verbs** become methods on whoever owns the data they need.
3. **Invariants**: write one sentence for each. These become your tests.
4. **Lookups** pick the data structures. "By ID" is a hash map; "next after time T" is a sorted structure.
5. **One axis of change** gets an interface. Everything else stays concrete.

A small shape works for most problems: plain data types, one service that enforces rules, a policy you can swap, and a demo. Skip repositories, dependency-injection frameworks and package trees unless asked.

## Worked example: meeting rooms

**Statement:** Employees book meeting rooms for a time range and number of people. A room cannot be double-booked. Bookings can be cancelled.

**Must have:** add rooms, book, cancel, list a room's schedule. **Later:** recurring meetings, equipment, notifications.

**Answers from the interviewer:** the system picks the room; back-to-back meetings are fine; one thread for now.

**Invariants**

1. Two bookings in one room never overlap. Ranges are half-open, `[start, end)`, so 10-11 and 11-12 do not conflict.
2. A booking never exceeds room capacity.
3. A failed operation changes nothing.

**Data structures:** a schedule per room, sorted by start. A new booking can only clash with its neighbours: the one starting just before and the one starting at or after. That makes finding a clash O(log n) in both languages. Insertion into a Python list is still O(n), but a room's list is short.

**Axis of change:** how a room is chosen. The default is the smallest that fits.

```mermaid
flowchart LR
  Demo --> S["BookingService"]
  S --> R["Room (schedule)"]
  S --> P["Room policy"]
  R --> B["Booking"]
```

```python
from bisect import bisect_left
from collections.abc import Callable
from dataclasses import dataclass, field


class BookingError(Exception):
    pass


@dataclass(frozen=True)
class Booking:
    id: int
    room: str
    start: int  # minutes; the range is [start, end)
    end: int


@dataclass
class Room:
    name: str
    capacity: int
    schedule: list[Booking] = field(default_factory=list)  # sorted by start, no overlaps

    def is_free(self, start: int, end: int) -> bool:
        i = bisect_left(self.schedule, start, key=lambda b: b.start)
        previous_ok = i == 0 or self.schedule[i - 1].end <= start
        next_ok = i == len(self.schedule) or self.schedule[i].start >= end
        return previous_ok and next_ok

    def add(self, booking: Booking) -> None:
        i = bisect_left(self.schedule, booking.start, key=lambda b: b.start)
        self.schedule.insert(i, booking)


RoomPolicy = Callable[[list[Room]], Room]  # receives at least one suitable room


def smallest_room(rooms: list[Room]) -> Room:
    return min(rooms, key=lambda r: (r.capacity, r.name))


class BookingService:
    def __init__(self, choose: RoomPolicy = smallest_room) -> None:
        self._rooms: dict[str, Room] = {}
        self._bookings: dict[int, Booking] = {}
        self._choose = choose
        self._next_id = 1

    def add_room(self, name: str, capacity: int) -> None:
        if capacity < 1:
            raise BookingError("capacity must be at least 1")
        if name in self._rooms:
            raise BookingError(f"room {name} already exists")
        self._rooms[name] = Room(name, capacity)

    def book(self, start: int, end: int, people: int) -> Booking:
        if start >= end:
            raise BookingError("start must be before end")
        if people < 1:
            raise BookingError("at least one person is required")
        options = [r for r in self._rooms.values() if r.capacity >= people and r.is_free(start, end)]
        if not options:
            raise BookingError("no room available")
        room = self._choose(options)
        booking = Booking(self._next_id, room.name, start, end)
        self._next_id += 1
        room.add(booking)
        self._bookings[booking.id] = booking
        return booking

    def cancel(self, booking_id: int) -> None:
        booking = self._bookings.pop(booking_id, None)
        if booking is None:
            raise BookingError(f"no booking {booking_id}")
        self._rooms[booking.room].schedule.remove(booking)

    def schedule(self, room: str) -> list[Booking]:
        if room not in self._rooms:
            raise BookingError(f"no room {room}")
        return list(self._rooms[room].schedule)


def fails(action: Callable[[], object], message: str) -> bool:
    try:
        action()
    except BookingError as error:
        return message in str(error)
    return False


service = BookingService()
service.add_room("large", 10)
service.add_room("small", 4)

first = service.book(600, 660, people=3)
assert first.room == "small"  # smallest that fits
assert service.book(630, 690, people=3).room == "large"  # small is busy
assert service.book(660, 720, people=3).room == "small"  # back to back is fine
assert fails(lambda: service.book(600, 700, people=3), "no room")
assert fails(lambda: service.book(600, 700, people=11), "no room")
assert fails(lambda: service.book(700, 700, people=1), "before end")
assert [b.start for b in service.schedule("small")] == [600, 660]  # failures changed nothing

service.cancel(first.id)
assert service.book(610, 650, people=4).room == "small"
assert fails(lambda: service.cancel(first.id), "no booking")

largest_first = BookingService(choose=lambda rooms: max(rooms, key=lambda r: r.capacity))
largest_first.add_room("small", 4)
largest_first.add_room("large", 10)
assert largest_first.book(0, 60, people=1).room == "large"  # new policy, no service change
```

```cpp
#include <algorithm>
#include <cassert>
#include <functional>
#include <iterator>
#include <map>
#include <stdexcept>
#include <string>
#include <tuple>
#include <unordered_map>
#include <utility>
#include <vector>

struct BookingError : std::runtime_error {
    using std::runtime_error::runtime_error;
};

struct Booking {
    int id;
    std::string room;
    int start;  // minutes; the range is [start, end)
    int end;
};

class Room {
public:
    Room(std::string name, int capacity) : name_(std::move(name)), capacity_(capacity) {}
    const std::string& name() const { return name_; }
    int capacity() const { return capacity_; }

    bool isFree(int start, int end) const {
        auto next = schedule_.lower_bound(start);
        bool nextOk = next == schedule_.end() || next->first >= end;
        bool previousOk = next == schedule_.begin() || std::prev(next)->second.end <= start;
        return nextOk && previousOk;
    }
    void add(const Booking& booking) { schedule_.emplace(booking.start, booking); }
    void removeAt(int start) { schedule_.erase(start); }
    std::vector<Booking> schedule() const {
        std::vector<Booking> result;
        for (const auto& [start, booking] : schedule_) result.push_back(booking);
        return result;
    }

private:
    std::string name_;
    int capacity_;
    std::map<int, Booking> schedule_;  // by start, no overlaps, so starts are unique
};

using RoomPolicy = std::function<Room*(const std::vector<Room*>&)>;  // receives at least one suitable room

Room* smallestRoom(const std::vector<Room*>& rooms) {
    return *std::min_element(rooms.begin(), rooms.end(), [](const Room* a, const Room* b) {
        return std::forward_as_tuple(a->capacity(), a->name()) < std::forward_as_tuple(b->capacity(), b->name());
    });
}

class BookingService {
public:
    explicit BookingService(RoomPolicy choose = smallestRoom) : choose_(std::move(choose)) {}

    void addRoom(const std::string& name, int capacity) {
        if (capacity < 1) throw BookingError("capacity must be at least 1");
        if (!rooms_.try_emplace(name, name, capacity).second) throw BookingError("room " + name + " already exists");
    }

    Booking book(int start, int end, int people) {
        if (start >= end) throw BookingError("start must be before end");
        if (people < 1) throw BookingError("at least one person is required");
        std::vector<Room*> options;
        for (auto& [name, room] : rooms_)
            if (room.capacity() >= people && room.isFree(start, end)) options.push_back(&room);
        if (options.empty()) throw BookingError("no room available");
        Room* room = choose_(options);
        Booking booking{nextId_++, room->name(), start, end};
        room->add(booking);
        bookings_.emplace(booking.id, booking);
        return booking;
    }

    void cancel(int bookingId) {
        auto it = bookings_.find(bookingId);
        if (it == bookings_.end()) throw BookingError("no booking " + std::to_string(bookingId));
        rooms_.at(it->second.room).removeAt(it->second.start);
        bookings_.erase(it);
    }

    std::vector<Booking> schedule(const std::string& room) const {
        auto it = rooms_.find(room);
        if (it == rooms_.end()) throw BookingError("no room " + room);
        return it->second.schedule();
    }

private:
    std::map<std::string, Room> rooms_;
    std::unordered_map<int, Booking> bookings_;
    RoomPolicy choose_;
    int nextId_ = 1;
};

bool fails(const std::function<void()>& action, const std::string& message) {
    try {
        action();
    } catch (const BookingError& error) {
        return std::string(error.what()).find(message) != std::string::npos;
    }
    return false;
}

int main() {
    BookingService service;
    service.addRoom("large", 10);
    service.addRoom("small", 4);

    Booking first = service.book(600, 660, 3);
    assert(first.room == "small");                         // smallest that fits
    assert(service.book(630, 690, 3).room == "large");     // small is busy
    assert(service.book(660, 720, 3).room == "small");     // back to back is fine
    assert(fails([&] { service.book(600, 700, 3); }, "no room"));
    assert(fails([&] { service.book(600, 700, 11); }, "no room"));
    assert(fails([&] { service.book(700, 700, 1); }, "before end"));
    auto small = service.schedule("small");                // failures changed nothing
    assert(small.size() == 2 && small[0].start == 600 && small[1].start == 660);

    service.cancel(first.id);
    assert(service.book(610, 650, 4).room == "small");
    assert(fails([&] { service.cancel(first.id); }, "no booking"));

    BookingService largestFirst([](const std::vector<Room*>& rooms) {
        return *std::max_element(rooms.begin(), rooms.end(),
                                 [](const Room* a, const Room* b) { return a->capacity() < b->capacity(); });
    });
    largestFirst.addRoom("small", 4);
    largestFirst.addRoom("large", 10);
    assert(largestFirst.book(0, 60, 1).room == "large");  // new policy, no service change
}
```

## Handling the follow-ups

| Follow-up | Short answer |
|---|---|
| "Two threads book at once" | One lock around `book` and `cancel`, because check and insert must be a single step. Split per room only if contention is measured |
| "Ten servers" | The rule moves to the database: a transaction with an overlap constraint, or a lock on the room row |
| "Recurring meetings" | Expand into bookings linked by a series ID, and decide whether one clash rejects all of them |
| "Thousands of rooms" | Index rooms by capacity, or by building and capacity, so you scan fewer |
| "Notify attendees" | Publish after the booking is stored; a failed email must not undo it |

## What to say aloud

- At the start: "I will finish add, book and cancel first. Recurring meetings come after, if there is time. Is that the right priority?"
- While coding: "I am using half-open ranges so that back-to-back meetings do not clash."
- At the end: "It works for one process. The biggest gaps are persistence and concurrency. I would add a lock first, and that is a change to two methods."

## If you are running late

Cut in this order: extra features, input parsing (hard-code the demo), the extension point. Do not cut a runnable demo, checks for the main invariant, or clear names. Mark each gap with a comment; an unspoken gap looks like an oversight.

## Common mistakes

- Designing for 25 minutes and running nothing until minute 50.
- Writing a parser before the core works.
- One `Manager` class with everything, or fifteen classes with one line each.
- Modifying state before all checks have passed.
- Returning internal lists that callers can change.
- Reading the clock inside business logic, so time rules cannot be tested.

## How to practise

Solve the same problem twice. The first time, use a timer and stop at 60 minutes. The next day, start from an empty file and aim to have the main flow running by minute 25. Afterwards, ask someone for one new requirement and count how many existing methods you must edit.

## Rubric

- Agrees scope and assumptions within the first few minutes
- Has the main flow running by about halfway
- States the invariants and enforces them in one place
- Picks data structures from the lookups needed
- Rejects bad input without leaving partial changes
- Adds a variation without rewriting the service
- Demonstrates boundary cases with asserts or tests
- Names the gaps and the next step honestly

## Sources

- [AlgoMaster: machine coding approach](https://algomaster.io/learn/lld/machine-coding-approach)
- [workat.tech: mock machine coding round](https://workattech.github.io/mock-machine-coding-2)
- [workat.tech: how to crack the machine coding round](https://medium.com/workattech/how-to-crack-machine-coding-round-dda62d513403)
