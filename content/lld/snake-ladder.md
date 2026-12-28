# Snakes and ladders

A favourite warm-up problem because the rules look obvious. They are not: people play with different rules at home. Most of the marks come from asking which rules apply, refusing a broken board, and making the dice predictable in tests.

## Requirements

| Question | Answer assumed here |
|---|---|
| Board size? | Cells 1 to N. Players start at 0, off the board |
| Must the last roll be exact? | Yes. A roll that goes too far leaves the player where they are |
| Can a ladder end where a snake starts? | Yes. The player follows the whole chain |
| Extra turn? | A six gives another roll. The third six in a row cancels the entire turn |
| May two players share a cell? | Yes |
| When does it end? | At the first winner |
| Out of scope | Screens, computer players, saving games |

A **valid board**:

1. Every jump starts and ends on the board, at two different cells.
2. No cell starts two jumps. So it cannot be both a snake's head and a ladder's foot.
3. No jump starts on the last cell. Otherwise a winner would slide away.
4. Following jumps never goes round in a circle.

## Entities and relationships

```mermaid
classDiagram
  class Game {
    +playTurn() Turn
    +current() string
    +winner() string
    +position(player) int
  }
  class Board {
    size
    +landing(cell) int
  }
  class Jump {
    start
    end
  }
  class Rules {
    extraRollOn
    maxInARow
  }
  class Dice {
    <<function>>
    roll() int
  }
  class Turn {
    player
    rolls
    start
    end
  }
  Game --> Board
  Game --> Rules
  Game --> Dice
  Game ..> Turn : returns
  Board "1" ..> "many" Jump : built from
```

## Key design decisions

| Decision | Alternative | Why this one |
|---|---|---|
| One `Jump` type | `Snake` and `Ladder` classes | They do the same thing. The direction is just `end < start` |
| The board checks itself when created | Checks during play | A bad board never exists, so the game needs no defence against endless loops |
| Jumps arrive as a list | A map from start to end | A map silently drops the second jump from one cell, which hides the error |
| Final cells are worked out once | Follow the chain every move | O(1) per move, and the same walk finds cycles |
| Dice are a function | A `Dice` class calling the global random generator | Tests pass a fixed list of rolls. Real games pass a seeded generator |
| House rules are plain data | A strategy class per rule | They are only two numbers. Use an interface when rules differ in *logic* |
| `play_turn` returns a record | Printing inside the game | The caller decides what to show, and tests can compare it |

**Finding cycles.** Each cell has at most one jump out of it, so from any start there is only one path. Follow it and remember the visited cells. Meeting one again means a cycle. If the walk ends, its last cell is the landing cell. With J jumps this is O(J²) in the worst case, which is irrelevant for a board. Storing results along the way makes it O(J).

## Solution

```python
import random
from collections.abc import Callable
from dataclasses import dataclass


class InvalidBoard(Exception):
    pass


@dataclass(frozen=True)
class Jump:
    """A ladder if end > start, otherwise a snake."""

    start: int
    end: int


class Board:
    """Cells 1..size. Cannot be changed after it has been checked."""

    def __init__(self, size: int, jumps: list[Jump]) -> None:
        if size < 2:
            raise InvalidBoard("at least two cells are needed")
        self.size = size
        next_cell: dict[int, int] = {}
        for jump in jumps:
            if not (1 <= jump.start <= size and 1 <= jump.end <= size):
                raise InvalidBoard(f"{jump} leaves the board")
            if jump.start == jump.end:
                raise InvalidBoard(f"{jump} goes nowhere")
            if jump.start == size:
                raise InvalidBoard("no jump may start on the last cell")
            if jump.start in next_cell:
                raise InvalidBoard(f"two jumps start at {jump.start}")
            next_cell[jump.start] = jump.end
        self._landing = {start: self._follow(start, next_cell) for start in next_cell}

    @staticmethod
    def _follow(cell: int, next_cell: dict[int, int]) -> int:
        seen = set()
        while cell in next_cell:
            if cell in seen:
                raise InvalidBoard(f"jumps form a cycle through {cell}")
            seen.add(cell)
            cell = next_cell[cell]
        return cell

    def landing(self, cell: int) -> int:
        """Where a player who reaches this cell ends up."""
        return self._landing.get(cell, cell)


Dice = Callable[[], int]


def random_dice(rng: random.Random, count: int = 1, sides: int = 6) -> Dice:
    return lambda: sum(rng.randint(1, sides) for _ in range(count))


@dataclass(frozen=True)
class Rules:
    extra_roll_on: int = 6  # use 0 for no extra rolls
    max_in_a_row: int = 3  # this many extra rolls in a row cancel the turn


@dataclass(frozen=True)
class Turn:
    player: str
    rolls: tuple[int, ...]
    start: int
    end: int


class Game:
    def __init__(self, board: Board, players: list[str], dice: Dice, rules: Rules = Rules()) -> None:
        if len(players) < 2 or len(set(players)) != len(players):
            raise ValueError("at least two players with different names are needed")
        if rules.max_in_a_row < 1:
            raise ValueError("max_in_a_row must be at least 1")
        self._board = board
        self._players = list(players)
        self._dice = dice
        self._rules = rules
        self._positions = {name: 0 for name in players}
        self._turn = 0
        self._winner: str | None = None

    @property
    def winner(self) -> str | None:
        return self._winner

    @property
    def current(self) -> str:
        return self._players[self._turn]

    def position(self, player: str) -> int:
        return self._positions[player]

    def play_turn(self) -> Turn:
        """Plays one whole turn, extra rolls included."""
        if self._winner is not None:
            raise ValueError("the game is over")
        player = self.current
        start = position = self._positions[player]
        rolls: list[int] = []
        while True:
            roll = self._dice()
            if roll < 1:
                raise ValueError("a roll must be positive")
            rolls.append(roll)
            extra = roll == self._rules.extra_roll_on
            if extra and len(rolls) == self._rules.max_in_a_row:
                position = start  # the whole turn is cancelled
                break
            position = self._move(position, roll)
            if position == self._board.size or not extra:
                break
        self._positions[player] = position
        if position == self._board.size:
            self._winner = player
        else:
            self._turn = (self._turn + 1) % len(self._players)
        return Turn(player, tuple(rolls), start, position)

    def _move(self, position: int, roll: int) -> int:
        target = position + roll
        if target > self._board.size:
            return position  # too far: stay
        return self._board.landing(target)


def fixed_dice(*rolls: int) -> Dice:
    remaining = iter(rolls)
    return lambda: next(remaining)


def raises(error: type[Exception], action: Callable[[], object], reason: str) -> bool:
    try:
        action()
    except error as caught:
        return reason in str(caught)
    return False


# Boards that must be refused.
def bad(size: int, jumps: list[Jump], reason: str) -> bool:
    return raises(InvalidBoard, lambda: Board(size, jumps), reason)


assert bad(1, [], "two cells")
assert bad(20, [Jump(5, 21)], "leaves the board")
assert bad(20, [Jump(0, 5)], "leaves the board")
assert bad(20, [Jump(5, 5)], "nowhere")
assert bad(20, [Jump(20, 3)], "last cell")
assert bad(20, [Jump(5, 9), Jump(5, 2)], "two jumps start at 5")
assert bad(20, [Jump(3, 9), Jump(9, 3)], "cycle")
assert bad(20, [Jump(2, 4), Jump(4, 8), Jump(8, 12), Jump(12, 4)], "cycle")

# Chains are fine, and two jumps may end on the same cell.
chain = Board(20, [Jump(2, 10), Jump(10, 5), Jump(12, 5)])
assert [chain.landing(cell) for cell in (2, 10, 12, 5, 7)] == [5, 5, 5, 5, 7]

# Known rolls: ladder, snake, extra roll.
board = Board(20, [Jump(3, 11), Jump(14, 4)])
game = Game(board, ["asha", "ben"], fixed_dice(3, 6, 2, 3, 5, 6, 6, 1, 4))
assert game.play_turn() == Turn("asha", (3,), 0, 11)  # ladder 3 -> 11
assert game.play_turn() == Turn("ben", (6, 2), 0, 8)  # six rolls again
assert game.play_turn() == Turn("asha", (3,), 11, 4)  # snake 14 -> 4
assert game.play_turn() == Turn("ben", (5,), 8, 13)
assert game.play_turn() == Turn("asha", (6, 6, 1), 4, 17)  # 10, 16, 17
assert game.current == "ben"
assert game.play_turn() == Turn("ben", (4,), 13, 17)
assert game.position("ben") == 17

# Too far, then exact.
game = Game(Board(10, []), ["asha", "ben"], fixed_dice(5, 1, 6, 1, 2, 4))
for _ in range(2):
    game.play_turn()
assert game.play_turn() == Turn("asha", (6, 1), 5, 6)  # 11 is too far, but the six still rolls again
game.play_turn()
assert game.position("ben") == 3
assert game.play_turn().end == 10  # exact
assert game.winner == "asha"

# Three sixes cancel the turn, and the turn passes on.
game = Game(Board(50, []), ["asha", "ben"], fixed_dice(2, 1, 6, 6, 6))
game.play_turn()
game.play_turn()
assert game.play_turn() == Turn("asha", (6, 6, 6), 2, 2)
assert game.current == "ben" and game.winner is None

# Winning by ladder, with no extra roll after the win.
game = Game(Board(20, [Jump(6, 20)]), ["asha", "ben"], fixed_dice(6))
assert game.play_turn().end == 20
assert game.winner == "asha"
assert raises(ValueError, game.play_turn, "over")

# Extra rolls can be switched off.
game = Game(Board(20, []), ["asha", "ben"], fixed_dice(6), Rules(extra_roll_on=0))
assert game.play_turn() == Turn("asha", (6,), 0, 6)

# Many seeded games finish with a legal result.
board = Board(100, [Jump(4, 56), Jump(56, 60), Jump(99, 5), Jump(70, 91), Jump(47, 12)])
for seed in range(50):
    game = Game(board, ["a", "b", "c"], random_dice(random.Random(seed)))
    turns = 0
    while game.winner is None:
        turn = game.play_turn()
        assert 0 <= turn.end <= 100 and board.landing(turn.end) == turn.end
        turns += 1
        assert turns < 100_000
    assert game.position(game.winner) == 100
```

```cpp
#include <cassert>
#include <functional>
#include <optional>
#include <random>
#include <set>
#include <stdexcept>
#include <string>
#include <unordered_map>
#include <unordered_set>
#include <utility>
#include <vector>

struct InvalidBoard : std::runtime_error {
    using std::runtime_error::runtime_error;
};

// A ladder if end > start, otherwise a snake.
struct Jump {
    int start;
    int end;
};

// Cells 1..size. Cannot be changed after it has been checked.
class Board {
public:
    Board(int size, const std::vector<Jump>& jumps) : size_(size) {
        if (size < 2) throw InvalidBoard("at least two cells are needed");
        std::unordered_map<int, int> nextCell;
        for (auto [start, end] : jumps) {
            if (start < 1 || start > size || end < 1 || end > size) throw InvalidBoard("a jump leaves the board");
            if (start == end) throw InvalidBoard("a jump goes nowhere");
            if (start == size) throw InvalidBoard("no jump may start on the last cell");
            if (!nextCell.emplace(start, end).second)
                throw InvalidBoard("two jumps start at " + std::to_string(start));
        }
        for (auto [start, end] : nextCell) landing_[start] = follow(start, nextCell);
    }
    int size() const { return size_; }
    // Where a player who reaches this cell ends up.
    int landing(int cell) const {
        auto it = landing_.find(cell);
        return it == landing_.end() ? cell : it->second;
    }

private:
    static int follow(int cell, const std::unordered_map<int, int>& nextCell) {
        std::unordered_set<int> seen;
        for (auto it = nextCell.find(cell); it != nextCell.end(); it = nextCell.find(cell)) {
            if (!seen.insert(cell).second)
                throw InvalidBoard("jumps form a cycle through " + std::to_string(cell));
            cell = it->second;
        }
        return cell;
    }
    int size_;
    std::unordered_map<int, int> landing_;
};

using Dice = std::function<int()>;

Dice randomDice(unsigned seed, int count = 1, int sides = 6) {
    return [rng = std::mt19937(seed), face = std::uniform_int_distribution<int>(1, sides), count]() mutable {
        int total = 0;
        for (int i = 0; i < count; ++i) total += face(rng);
        return total;
    };
}

struct Rules {
    int extraRollOn = 6;  // use 0 for no extra rolls
    int maxInARow = 3;    // this many extra rolls in a row cancel the turn
};

struct Turn {
    std::string player;
    std::vector<int> rolls;
    int start;
    int end;
    bool operator==(const Turn& o) const {
        return player == o.player && rolls == o.rolls && start == o.start && end == o.end;
    }
};

class Game {
public:
    Game(Board board, std::vector<std::string> players, Dice dice, Rules rules = {})
        : board_(std::move(board)), players_(std::move(players)), dice_(std::move(dice)), rules_(rules) {
        if (players_.size() < 2 || std::set<std::string>(players_.begin(), players_.end()).size() != players_.size())
            throw std::invalid_argument("at least two players with different names are needed");
        if (rules_.maxInARow < 1) throw std::invalid_argument("maxInARow must be at least 1");
        for (const auto& name : players_) positions_[name] = 0;
    }

    const std::optional<std::string>& winner() const { return winner_; }
    const std::string& current() const { return players_[turn_]; }
    int position(const std::string& player) const { return positions_.at(player); }

    // Plays one whole turn, extra rolls included.
    Turn playTurn() {
        if (winner_) throw std::invalid_argument("the game is over");
        const std::string player = current();
        const int start = positions_[player];
        int position = start;
        std::vector<int> rolls;
        while (true) {
            int roll = dice_();
            if (roll < 1) throw std::invalid_argument("a roll must be positive");
            rolls.push_back(roll);
            bool extra = roll == rules_.extraRollOn;
            if (extra && static_cast<int>(rolls.size()) == rules_.maxInARow) {
                position = start;  // the whole turn is cancelled
                break;
            }
            position = move(position, roll);
            if (position == board_.size() || !extra) break;
        }
        positions_[player] = position;
        if (position == board_.size())
            winner_ = player;
        else
            turn_ = (turn_ + 1) % players_.size();
        return {player, rolls, start, position};
    }

private:
    int move(int position, int roll) const {
        int target = position + roll;
        return target > board_.size() ? position : board_.landing(target);  // too far: stay
    }

    Board board_;
    std::vector<std::string> players_;
    Dice dice_;
    Rules rules_;
    std::unordered_map<std::string, int> positions_;
    std::size_t turn_ = 0;
    std::optional<std::string> winner_;
};

Dice fixedDice(std::vector<int> rolls) {
    return [rolls = std::move(rolls), next = std::size_t{0}]() mutable { return rolls.at(next++); };
}

template <typename Error, typename F>
bool raises(F action, const std::string& reason) {
    try {
        action();
    } catch (const Error& error) {
        return std::string(error.what()).find(reason) != std::string::npos;
    }
    return false;
}

bool bad(int size, const std::vector<Jump>& jumps, const std::string& reason) {
    return raises<InvalidBoard>([&] { Board(size, jumps); }, reason);
}

int main() {
    // Boards that must be refused.
    assert(bad(1, {}, "two cells"));
    assert(bad(20, {{5, 21}}, "leaves the board"));
    assert(bad(20, {{0, 5}}, "leaves the board"));
    assert(bad(20, {{5, 5}}, "nowhere"));
    assert(bad(20, {{20, 3}}, "last cell"));
    assert(bad(20, {{5, 9}, {5, 2}}, "two jumps start at 5"));
    assert(bad(20, {{3, 9}, {9, 3}}, "cycle"));
    assert(bad(20, {{2, 4}, {4, 8}, {8, 12}, {12, 4}}, "cycle"));

    // Chains are fine, and two jumps may end on the same cell.
    Board chain(20, {{2, 10}, {10, 5}, {12, 5}});
    for (int cell : {2, 10, 12, 5}) assert(chain.landing(cell) == 5);
    assert(chain.landing(7) == 7);

    // Known rolls: ladder, snake, extra roll.
    {
        Game game(Board(20, {{3, 11}, {14, 4}}), {"asha", "ben"}, fixedDice({3, 6, 2, 3, 5, 6, 6, 1, 4}));
        assert((game.playTurn() == Turn{"asha", {3}, 0, 11}));  // ladder 3 -> 11
        assert((game.playTurn() == Turn{"ben", {6, 2}, 0, 8}));  // six rolls again
        assert((game.playTurn() == Turn{"asha", {3}, 11, 4}));  // snake 14 -> 4
        assert((game.playTurn() == Turn{"ben", {5}, 8, 13}));
        assert((game.playTurn() == Turn{"asha", {6, 6, 1}, 4, 17}));  // 10, 16, 17
        assert(game.current() == "ben");
        assert((game.playTurn() == Turn{"ben", {4}, 13, 17}));
        assert(game.position("ben") == 17);
    }
    // Too far, then exact.
    {
        Game game(Board(10, {}), {"asha", "ben"}, fixedDice({5, 1, 6, 1, 2, 4}));
        game.playTurn();
        game.playTurn();
        assert((game.playTurn() == Turn{"asha", {6, 1}, 5, 6}));  // 11 is too far, but the six still rolls again
        game.playTurn();
        assert(game.position("ben") == 3);
        assert(game.playTurn().end == 10);  // exact
        assert(game.winner() == "asha");
    }
    // Three sixes cancel the turn, and the turn passes on.
    {
        Game game(Board(50, {}), {"asha", "ben"}, fixedDice({2, 1, 6, 6, 6}));
        game.playTurn();
        game.playTurn();
        assert((game.playTurn() == Turn{"asha", {6, 6, 6}, 2, 2}));
        assert(game.current() == "ben" && !game.winner());
    }
    // Winning by ladder, with no extra roll after the win.
    {
        Game game(Board(20, {{6, 20}}), {"asha", "ben"}, fixedDice({6}));
        assert(game.playTurn().end == 20);
        assert(game.winner() == "asha");
        assert(raises<std::invalid_argument>([&] { game.playTurn(); }, "over"));
    }
    // Extra rolls can be switched off.
    {
        Game game(Board(20, {}), {"asha", "ben"}, fixedDice({6}), Rules{0, 3});
        assert((game.playTurn() == Turn{"asha", {6}, 0, 6}));
    }
    // Many seeded games finish with a legal result.
    Board board(100, {{4, 56}, {56, 60}, {99, 5}, {70, 91}, {47, 12}});
    for (unsigned seed = 0; seed < 50; ++seed) {
        Game game(board, {"a", "b", "c"}, randomDice(seed));
        int turns = 0;
        while (!game.winner()) {
            Turn turn = game.playTurn();
            assert(turn.end >= 0 && turn.end <= 100 && board.landing(turn.end) == turn.end);
            assert(++turns < 100'000);
        }
        assert(game.position(*game.winner()) == 100);
    }
}
```

**A gap to name: a valid board can still be impossible to win.** Put snakes on the six cells before the last one. With one die and no ladder to the last cell, nobody can ever finish, although there is no cycle. To detect this, build a graph with an edge from each cell to every cell one roll can reach. Search backwards from the last cell. If a cell that players can reach is not found, refuse the board. This depends on the dice, so it belongs where board and dice meet, not in `Board`.

## Concurrency considerations

- **Local game:** none needed. Turns are one after another by definition.
- **Online game:** one lock or one queue per game. The step "check whose turn it is, roll, move, pass the turn" must not be interrupted.
- **Roll on the server.** A client that sends its own roll can cheat. The client only asks for a turn.
- **Repeated requests.** `play_turn` has no player argument here, so a double click would play the *next* player's turn. Online, pass the player and turn number, and return the stored `Turn` if that number was already played.
- **Sharing.** A `Board` never changes after creation, so many games can use one board without locks. A random generator does change, so give each game its own.

## Likely extensions

| Request | Where it goes |
|---|---|
| Two dice | `random_dice(rng, count=2)`. Ask what earns an extra roll: a total, or a double. A double needs the separate faces, so `Dice` would return a list |
| Loaded dice | Another function |
| Play on for second and third place | Keep a list of finished players and skip them. The game ends when one is left |
| Landing on a player sends them back to the start | A step after each move. Decide whether it also applies halfway through a chain |
| Need a six to start | A field in `Rules` and one check in `_move` |
| Cells with special effects, such as "miss a turn" | **A real change.** A jump maps a cell to a cell. This needs an effect that can alter the game, so replace the landing map by effects per cell |
| Random board | A generator that proposes jumps and keeps only boards that pass the same checks |

When rules start to interact (captures, blocks, skipped turns), move the turn logic behind an interface. Two numbers do not justify that yet.

## What a senior candidate says

> "Snakes and ladders are the same thing with a different direction, so I use one type. The board validates itself once, and the dice are passed in. That way I can test an entire game with a fixed list of rolls."

## Rubric

- Asks about exact finish, extra rolls and chained jumps
- Refuses two jumps from one cell, cycles, and a jump from the last cell
- Validates in one place, before the game starts
- Models snakes and ladders without a needless class hierarchy
- Injects dice and tests with fixed rolls
- Handles overshoot, a cancelled turn and a win by ladder
- Keeps printing out of the game logic
- Notices that an acyclic board may still be unwinnable

## Sources

- [workat.tech: how to design snake and ladder](https://workat.tech/machine-coding/editorial/how-to-design-snake-and-ladder-machine-coding-ehskk9c40x2w)
- [workat.tech: snake and ladder problem](https://workat.tech/machine-coding/practice/snake-and-ladder-problem-zgtac9lxwntg)
- [LeetCode discussion: snake and ladder low-level design](https://leetcode.com/discuss/post/7744140/design-snake-and-ladder-low-level-design-1tco/)
- [AlgoMaster: design snake and ladder](https://algomaster.io/learn/lld/design-snake-and-ladder)
