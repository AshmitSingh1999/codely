# Elevator system

The hard part is not the classes. It is two separate decisions that candidates often mix up: *which car* answers a hall call, and *in what order* one car visits its stops. Keep them apart and the code stays small.

## Requirements

| Question | Answer assumed here |
|---|---|
| How many cars and floors? | Any number of cars, floors 0 to N, every car reaches every floor |
| What does a hall button say? | Up or down only. The target floor is chosen inside the car |
| Real time or simulation? | Simulation. One `step()` moves a car one floor, or serves one stop |
| What are we optimising? | The new caller's wait. The policy must be easy to replace |
| Can an assigned call move to another car? | No. Listed under extensions |
| Out of scope | Weight limits, door sensors, fire mode, displays |

Rules that must always hold:

1. A hall call belongs to exactly one car until it is served.
2. A car that still has work ahead never turns round.
3. A car stops for an "up" call only when it will leave upwards, and the same for "down".
4. Every accepted request is served in the end, if new requests do not keep holding a car at one floor.

## Entities and relationships

```mermaid
classDiagram
  class ElevatorSystem {
    +call(floor, direction) int
    +press(carId, floor)
    +step()
  }
  class Car {
    id
    floor
    direction
    carCalls
    hallCalls
    +step()
    +ticksToServe(call) int
  }
  class HallCall {
    floor
    direction
  }
  class Dispatcher {
    <<interface>>
    +choose(cars, call) Car
  }
  ElevatorSystem "1" *-- "many" Car
  ElevatorSystem --> Dispatcher
  Car "1" o-- "many" HallCall
  Dispatcher <|.. NearestCar
  Dispatcher <|.. SweepAware
```

## Key design decisions

| Decision | Alternative | Why this one |
|---|---|---|
| Choosing a car is separate from ordering its stops | One scheduler that does both | Each half can be tested and replaced alone |
| Each car uses LOOK: go on while work lies ahead, then turn | First come, first served | FCFS can cross the building for every request. LOOK serves stops on the way |
| LOOK | SCAN | SCAN runs to the end of the shaft even when nobody is there |
| Hall calls keep their direction | One set of floors | Otherwise a car going up collects people who want to go down |
| `SweepAware` runs a copy of the car | A formula with cases for each direction | The estimate cannot disagree with the real movement |
| `direction` is a small enum | State classes for moving, stopped, idle | The states differ by one line of logic. Classes would be ceremony |
| `step()` drives time | Threads and `sleep` | Tests are instant and repeatable |

**Nearest car or sweep-aware?** Say car A is passing floor 5, taking a rider up to 10. Car B is idle at floor 0. Someone on floor 4 presses *down*.

| Policy | Picks | Ticks until served |
|---|---|---|
| Nearest car | A, one floor away | 13: up 5, stop, down 6, stop |
| Sweep-aware | B, four floors away | 5: up 4, stop |

Nearest car is easy to explain, and it works well when most cars are idle. It is misleading when the close car is heading away. Sweep-aware fixes that, but it is still greedy: it ignores the delay it adds for people already riding, and it cannot know about future calls.

## Solution

One tick is one floor of travel or one stop. That is a simplification: real doors take longer than a floor.

```python
import copy
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass, field
from enum import IntEnum


class Direction(IntEnum):
    DOWN = -1
    IDLE = 0
    UP = 1


@dataclass(frozen=True)
class HallCall:
    floor: int
    direction: Direction


@dataclass
class Car:
    """Moves with LOOK: keep going while there is work ahead, then turn round."""

    id: int
    floor: int = 0
    direction: Direction = Direction.IDLE
    car_calls: set[int] = field(default_factory=set)
    hall_calls: set[HallCall] = field(default_factory=set)

    def _stops(self) -> set[int]:
        return self.car_calls | {call.floor for call in self.hall_calls}

    def _has_work(self, direction: Direction) -> bool:
        """A stop further that way, or someone here who wants to go that way."""
        ahead = any((stop - self.floor) * direction > 0 for stop in self._stops())
        return ahead or HallCall(self.floor, direction) in self.hall_calls

    def _choose_direction(self) -> Direction:
        current = self.direction
        if current is Direction.IDLE:
            nearest = min(self._stops(), key=lambda stop: (abs(stop - self.floor), stop))
            current = Direction.UP if nearest >= self.floor else Direction.DOWN
        opposite = Direction(-current)
        if not self._has_work(current) and self._has_work(opposite):
            return opposite
        return current

    def step(self) -> None:
        """Serves this floor or moves one floor. Does nothing without work."""
        if not self._stops():
            self.direction = Direction.IDLE
            return
        self.direction = self._choose_direction()
        call_here = HallCall(self.floor, self.direction)
        if self.floor in self.car_calls or call_here in self.hall_calls:
            self.car_calls.discard(self.floor)
            self.hall_calls.discard(call_here)
        else:
            self.floor += self.direction

    def ticks_to_serve(self, call: HallCall) -> int:
        """Exact if no other request arrives. Runs on a copy."""
        trial = copy.deepcopy(self)
        trial.hall_calls.add(call)
        ticks = 0
        while call in trial.hall_calls:
            trial.step()
            ticks += 1
        return ticks


class Dispatcher(ABC):
    @abstractmethod
    def choose(self, cars: list[Car], call: HallCall) -> Car: ...


class NearestCar(Dispatcher):
    def choose(self, cars: list[Car], call: HallCall) -> Car:
        return min(cars, key=lambda car: (abs(car.floor - call.floor), car.id))


class SweepAware(Dispatcher):
    def choose(self, cars: list[Car], call: HallCall) -> Car:
        return min(cars, key=lambda car: (car.ticks_to_serve(call), car.id))


class ElevatorSystem:
    def __init__(self, top_floor: int, start_floors: list[int], dispatcher: Dispatcher) -> None:
        if top_floor < 1 or not start_floors:
            raise ValueError("need at least two floors and one car")
        self._top = top_floor
        for floor in start_floors:
            self._check_floor(floor)
        self._cars = [Car(i, floor) for i, floor in enumerate(start_floors)]
        self._dispatcher = dispatcher

    def call(self, floor: int, direction: Direction) -> int:
        """Hall button. Returns the ID of the car that will come."""
        self._check_floor(floor)
        if direction is Direction.IDLE or not 0 <= floor + direction <= self._top:
            raise ValueError("no such button on this floor")
        call = HallCall(floor, direction)
        for car in self._cars:
            if call in car.hall_calls:  # pressed twice
                return car.id
        car = self._dispatcher.choose(self._cars, call)
        car.hall_calls.add(call)
        return car.id

    def press(self, car_id: int, floor: int) -> None:
        """Button inside a car."""
        self._check_floor(floor)
        if not 0 <= car_id < len(self._cars):
            raise ValueError("no such car")
        self._cars[car_id].car_calls.add(floor)

    def step(self) -> None:
        for car in self._cars:
            car.step()

    def floor_of(self, car_id: int) -> int:
        return self._cars[car_id].floor

    def is_waiting(self, floor: int, direction: Direction) -> bool:
        return any(HallCall(floor, direction) in car.hall_calls for car in self._cars)

    def _check_floor(self, floor: int) -> None:
        if not 0 <= floor <= self._top:
            raise ValueError(f"no floor {floor}")


def raises(action: Callable[[], object]) -> bool:
    try:
        action()
    except ValueError:
        return True
    return False


def wait_for(system: ElevatorSystem, floor: int, direction: Direction) -> int:
    ticks = 0
    while system.is_waiting(floor, direction):
        system.step()
        ticks += 1
        assert ticks < 1000, "a caller was forgotten"
    return ticks


UP, DOWN = Direction.UP, Direction.DOWN

# The same situation under both policies.
for dispatcher, expected_car, expected_wait in [(NearestCar(), 0, 13), (SweepAware(), 1, 5)]:
    system = ElevatorSystem(10, [4, 0], dispatcher)
    system.press(0, 10)
    system.step()  # car 0 is now at floor 5, moving up
    assert system.call(4, DOWN) == expected_car
    assert wait_for(system, 4, DOWN) == expected_wait

# One car going up passes a "down" caller and collects them on the way back.
system = ElevatorSystem(10, [0], SweepAware())
system.press(0, 6)
system.call(3, DOWN)
system.call(4, UP)
visited = []
for _ in range(12):
    before = system.floor_of(0)
    system.step()
    if system.floor_of(0) == before:  # it stopped
        visited.append(before)
assert visited == [4, 6, 3]

# Two people on one floor going different ways need two stops.
system = ElevatorSystem(10, [2], NearestCar())
system.call(2, UP)
system.call(2, DOWN)
system.step()
assert not system.is_waiting(2, UP) and system.is_waiting(2, DOWN)
system.step()
assert not system.is_waiting(2, DOWN)

# Pressing twice does not send a second car.
system = ElevatorSystem(10, [0, 9], NearestCar())
assert system.call(8, DOWN) == 1
for _ in range(20):
    system.step()
assert system.call(1, UP) == 0
assert system.call(1, UP) == 0

# Bad input.
assert raises(lambda: system.call(10, UP))
assert raises(lambda: system.call(0, DOWN))
assert raises(lambda: system.call(11, DOWN))
assert raises(lambda: system.press(2, 5))
assert raises(lambda: ElevatorSystem(10, [], NearestCar()))

# Every start, target and call in a small building: nobody is forgotten,
# and the estimate matches what really happens.
for start in range(6):
    for target in range(6):
        for floor in range(6):
            for direction in (UP, DOWN):
                if not 0 <= floor + direction <= 5:
                    continue
                car = Car(0, start, car_calls={target})
                estimate = car.ticks_to_serve(HallCall(floor, direction))
                system = ElevatorSystem(5, [start], NearestCar())
                system.press(0, target)
                system.call(floor, direction)
                assert wait_for(system, floor, direction) == estimate
```

```cpp
#include <algorithm>
#include <cassert>
#include <cstdlib>
#include <memory>
#include <set>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

enum class Direction { Down = -1, Idle = 0, Up = 1 };
constexpr int delta(Direction d) { return static_cast<int>(d); }
constexpr Direction opposite(Direction d) { return static_cast<Direction>(-delta(d)); }

struct HallCall {
    int floor;
    Direction direction;
    bool operator<(const HallCall& other) const {
        return std::pair(floor, direction) < std::pair(other.floor, other.direction);
    }
};

// Moves with LOOK: keep going while there is work ahead, then turn round.
class Car {
public:
    Car(int id, int floor) : id_(id), floor_(floor) {}
    int id() const { return id_; }
    int floor() const { return floor_; }
    bool has(const HallCall& call) const { return hallCalls_.count(call) > 0; }
    void add(const HallCall& call) { hallCalls_.insert(call); }
    void press(int floor) { carCalls_.insert(floor); }

    // Serves this floor or moves one floor. Does nothing without work.
    void step() {
        if (carCalls_.empty() && hallCalls_.empty()) {
            direction_ = Direction::Idle;
            return;
        }
        direction_ = chooseDirection();
        HallCall callHere{floor_, direction_};
        if (carCalls_.count(floor_) || has(callHere)) {
            carCalls_.erase(floor_);
            hallCalls_.erase(callHere);
        } else {
            floor_ += delta(direction_);
        }
    }

    // Exact if no other request arrives. Runs on a copy.
    int ticksToServe(const HallCall& call) const {
        Car trial = *this;
        trial.add(call);
        int ticks = 0;
        for (; trial.has(call); ++ticks) trial.step();
        return ticks;
    }

private:
    std::set<int> stops() const {
        std::set<int> result = carCalls_;
        for (const auto& call : hallCalls_) result.insert(call.floor);
        return result;
    }
    // A stop further that way, or someone here who wants to go that way.
    bool hasWork(Direction direction) const {
        for (int stop : stops())
            if ((stop - floor_) * delta(direction) > 0) return true;
        return has({floor_, direction});
    }
    Direction chooseDirection() const {
        Direction current = direction_;
        if (current == Direction::Idle) {
            auto all = stops();
            int nearest = *std::min_element(all.begin(), all.end(), [this](int a, int b) {
                return std::pair(std::abs(a - floor_), a) < std::pair(std::abs(b - floor_), b);
            });
            current = nearest >= floor_ ? Direction::Up : Direction::Down;
        }
        return !hasWork(current) && hasWork(opposite(current)) ? opposite(current) : current;
    }

    int id_;
    int floor_;
    Direction direction_ = Direction::Idle;
    std::set<int> carCalls_;
    std::set<HallCall> hallCalls_;
};

class Dispatcher {
public:
    virtual ~Dispatcher() = default;
    virtual int choose(const std::vector<Car>& cars, const HallCall& call) const = 0;  // a car ID
};

class NearestCar : public Dispatcher {
public:
    int choose(const std::vector<Car>& cars, const HallCall& call) const override {
        auto cost = [&](const Car& car) { return std::pair(std::abs(car.floor() - call.floor), car.id()); };
        return std::min_element(cars.begin(), cars.end(), [&](const Car& a, const Car& b) {
                   return cost(a) < cost(b);
               })->id();
    }
};

class SweepAware : public Dispatcher {
public:
    int choose(const std::vector<Car>& cars, const HallCall& call) const override {
        auto cost = [&](const Car& car) { return std::pair(car.ticksToServe(call), car.id()); };
        return std::min_element(cars.begin(), cars.end(), [&](const Car& a, const Car& b) {
                   return cost(a) < cost(b);
               })->id();
    }
};

class ElevatorSystem {
public:
    ElevatorSystem(int topFloor, const std::vector<int>& startFloors, std::shared_ptr<const Dispatcher> dispatcher)
        : top_(topFloor), dispatcher_(std::move(dispatcher)) {
        if (topFloor < 1 || startFloors.empty()) throw std::invalid_argument("need at least two floors and one car");
        for (int floor : startFloors) {
            checkFloor(floor);
            cars_.emplace_back(static_cast<int>(cars_.size()), floor);
        }
    }

    // Hall button. Returns the ID of the car that will come.
    int call(int floor, Direction direction) {
        checkFloor(floor);
        int next = floor + delta(direction);
        if (direction == Direction::Idle || next < 0 || next > top_)
            throw std::invalid_argument("no such button on this floor");
        HallCall call{floor, direction};
        for (const auto& car : cars_)
            if (car.has(call)) return car.id();  // pressed twice
        int id = dispatcher_->choose(cars_, call);
        cars_.at(id).add(call);
        return id;
    }

    // Button inside a car.
    void press(int carId, int floor) {
        checkFloor(floor);
        if (carId < 0 || carId >= static_cast<int>(cars_.size())) throw std::invalid_argument("no such car");
        cars_[carId].press(floor);
    }

    void step() {
        for (auto& car : cars_) car.step();
    }
    int floorOf(int carId) const { return cars_.at(carId).floor(); }
    bool isWaiting(int floor, Direction direction) const {
        return std::any_of(cars_.begin(), cars_.end(), [&](const Car& car) { return car.has({floor, direction}); });
    }

private:
    void checkFloor(int floor) const {
        if (floor < 0 || floor > top_) throw std::invalid_argument("no floor " + std::to_string(floor));
    }

    int top_;
    std::vector<Car> cars_;
    std::shared_ptr<const Dispatcher> dispatcher_;
};

template <typename F>
bool raises(F action) {
    try {
        action();
    } catch (const std::invalid_argument&) {
        return true;
    }
    return false;
}

int waitFor(ElevatorSystem& system, int floor, Direction direction) {
    int ticks = 0;
    while (system.isWaiting(floor, direction)) {
        system.step();
        ++ticks;
        assert(ticks < 1000);  // a caller was forgotten
    }
    return ticks;
}

int main() {
    const auto Up = Direction::Up, Down = Direction::Down;
    auto nearest = std::make_shared<NearestCar>();
    auto sweep = std::make_shared<SweepAware>();

    // The same situation under both policies.
    {
        ElevatorSystem a(10, {4, 0}, nearest);
        a.press(0, 10);
        a.step();  // car 0 is now at floor 5, moving up
        assert(a.call(4, Down) == 0);
        assert(waitFor(a, 4, Down) == 13);
        ElevatorSystem b(10, {4, 0}, sweep);
        b.press(0, 10);
        b.step();
        assert(b.call(4, Down) == 1);
        assert(waitFor(b, 4, Down) == 5);
    }
    // One car going up passes a "down" caller and collects them on the way back.
    {
        ElevatorSystem system(10, {0}, sweep);
        system.press(0, 6);
        system.call(3, Down);
        system.call(4, Up);
        std::vector<int> visited;
        for (int i = 0; i < 12; ++i) {
            int before = system.floorOf(0);
            system.step();
            if (system.floorOf(0) == before) visited.push_back(before);  // it stopped
        }
        assert((visited == std::vector<int>{4, 6, 3}));
    }
    // Two people on one floor going different ways need two stops.
    {
        ElevatorSystem system(10, {2}, nearest);
        system.call(2, Up);
        system.call(2, Down);
        system.step();
        assert(!system.isWaiting(2, Up) && system.isWaiting(2, Down));
        system.step();
        assert(!system.isWaiting(2, Down));
    }
    // Pressing twice does not send a second car. Bad input is refused.
    {
        ElevatorSystem system(10, {0, 9}, nearest);
        assert(system.call(8, Down) == 1);
        for (int i = 0; i < 20; ++i) system.step();
        assert(system.call(1, Up) == 0);
        assert(system.call(1, Up) == 0);

        assert(raises([&] { system.call(10, Up); }));
        assert(raises([&] { system.call(0, Down); }));
        assert(raises([&] { system.call(11, Down); }));
        assert(raises([&] { system.press(2, 5); }));
        assert(raises([&] { ElevatorSystem(10, {}, nearest); }));
    }
    // Every start, target and call in a small building: nobody is forgotten,
    // and the estimate matches what really happens.
    for (int start = 0; start < 6; ++start)
        for (int target = 0; target < 6; ++target)
            for (int floor = 0; floor < 6; ++floor)
                for (Direction direction : {Up, Down}) {
                    int next = floor + delta(direction);
                    if (next < 0 || next > 5) continue;
                    Car car(0, start);
                    car.press(target);
                    int estimate = car.ticksToServe({floor, direction});
                    ElevatorSystem system(5, {start}, nearest);
                    system.press(0, target);
                    system.call(floor, direction);
                    assert(waitFor(system, floor, direction) == estimate);
                }
}
```

**Cost.** With C cars and S stops per car, `NearestCar` is O(C). `SweepAware` runs a trial for each car of at most about two trips through the building. Each trial step scans the car's stops, so it is roughly O(C × floors × S). For 8 cars and 50 floors that is small. If it ever matters, keep the stops in sorted sets.

## Concurrency considerations

The program above is single-threaded on purpose. In a real controller, button presses arrive on other threads while cars move.

- **Preferred: one control thread.** Buttons put events in a thread-safe queue. The control loop empties the queue, then calls `step()`. Only one thread touches cars, so no lock is needed inside the model.
- **Alternative: one lock** around `call`, `press` and `step`. Choosing a car and adding the call must be one step. Otherwise two presses of the same button can send two cars.
- **A lock per car** looks faster but makes choosing harder: comparing cars needs a consistent view of all of them.
- **Real motors report back.** A `step()` then becomes "send a command, wait for the floor sensor event". The control loop must never block on a motor.
- **Safety is separate.** Door locks and emergency brakes belong to hardware interlocks, not to this scheduler.

## Likely extensions

| Request | Where it goes |
|---|---|
| Minimise the average wait, or energy use | A new `Dispatcher` with another cost |
| Express cars that skip floors | Each car knows which floors it serves. The system filters cars before `choose`, and refuses a call when none is left |
| Car out of service | Stop offering it to the dispatcher and give its hall calls to other cars. Riders inside still need their stops |
| Idle cars return to the lobby | A parking policy that runs when a car becomes idle |
| Full car | Skip hall calls but keep car calls. The skipped call must be assigned again, so rule 1 needs care |
| Fire mode | A system mode that clears calls and sends every car to one floor. Here `Car` does gain modes, and state classes start to pay off |
| Target floor entered in the lobby | **Does not fit.** The call now carries a destination, so `HallCall`, `call` and the cost all change |

**A known gap:** someone who keeps pressing the current floor's button can hold a car there. A real controller limits how long the doors may be held.

## What a senior candidate says

> "There are two policies here: assigning a call to a car, and ordering stops within a car. You asked for the first to be replaceable, so that is the interface. For the second I will use LOOK and keep it inside `Car`."

## Rubric

- Separates choosing a car from ordering one car's stops
- Keeps the direction of a hall call and stops only when it matches
- Explains LOOK against SCAN and first come, first served
- Gives a concrete case where the nearest car is the wrong choice
- Makes the dispatch policy replaceable without editing the car
- Drives time with steps, so tests need no threads or sleeping
- Rejects impossible buttons and treats repeated presses as one call
- Says how button events and movement are kept from racing

## Sources

- [AlgoMaster: design elevator system](https://algomaster.io/learn/lld/design-elevator-system)
- [Tech Interview: elevator system low-level design](https://www.techinterview.org/post/3233463535/low-level-design-elevator-system/)
- [DEV: elevator scheduling with FCFS, SSTF, SCAN and LOOK](https://dev.to/thesaltree/elevator-scheduling-algorithms-fcfs-sstf-scan-and-look-2pae)
- [Educative: elevator system design](https://www.educative.io/blog/elevator-system-design)
