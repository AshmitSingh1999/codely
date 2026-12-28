# Tic-tac-toe, extensible board game

Everyone can write 3x3 tic-tac-toe, so the interviewer looks at two other things: whether a move can be checked for a win in constant time on an N x N board, and whether the code survives the question "now make it five in a row".

## Requirements

| Question | Answer assumed here |
|---|---|
| Board size? | N x N, chosen at the start |
| How do you win? | Fill a whole row, column or diagonal. The rule must be replaceable |
| How many players? | Two or more, in a fixed order |
| Undo? | Yes, back to the start, even after the game has ended |
| When is it a draw? | When the board is full and nobody has won |
| Out of scope | Computer opponent, network play, saving games |

Rules that must always hold:

1. A cell is taken at most once.
2. Players move in turn, and only while the game is running.
3. A refused move changes nothing.
4. Undo restores exactly the state before the move, counters included.

## Entities and relationships

```mermaid
classDiagram
  class Game {
    +play(player, row, col) Status
    +undo()
    +status() Status
    +winner() Player
    +turn() Player
  }
  class Board {
    size
    +get(row, col)
    +set(row, col, player)
    +clear(row, col)
  }
  class WinRule {
    <<interface>>
    +placed(board, move) bool
    +removed(move)
  }
  class Move {
    player
    row
    col
  }
  Game *-- Board
  Game --> WinRule
  Game "1" *-- "many" Move : history
  WinRule <|.. FullLine
  WinRule <|.. KInARow
```

## Key design decisions

| Decision | Alternative | Why this one |
|---|---|---|
| Counters per line and player | Scan the row, column and diagonals | O(1) per move instead of O(N) |
| The win rule is an interface | An `if` inside `Game` | It is the rule most likely to change |
| The rule hears about every placed *and* removed piece | A pure function of the board | Counters need to follow the moves. A rule without memory ignores `removed` |
| One count for each player | A single +1 / -1 sum | The sum trick is compact but works for two players only |
| A player is a number from 0; names live outside | `Player` class with subclasses | Nothing here depends on the kind of player |
| Undo uses a list of moves | Copy the board every move | O(1) memory per move |
| `play` receives the player | Assume it is the current player's | Catches a double click or a message out of order |

**Constant-time win check.** An N x N board has `2N + 2` lines: N rows, N columns and two diagonals. Keep a count for each line and player. A move touches its row, its column, and a diagonal if it lies on one. So at most four counters change. If one reaches N, that player has won.

- On the main diagonal, `row == col`.
- On the other diagonal, `row + col == N - 1`.
- On an odd board the centre lies on **both**. Using `else if` for the second diagonal is the classic bug.

Only the player who just moved can win, so nobody else needs checking.

**These counters do not work for "K in a row"** when K is smaller than N. A row with three pieces could be `X X _ X`, which is not three together. For that rule, start at the new piece and walk outwards in four directions: O(K) per move, independent of the board size.

## Solution

```python
import random
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum


class Status(Enum):
    RUNNING = "running"
    WON = "won"
    DRAW = "draw"


class IllegalMove(Exception):
    pass


@dataclass(frozen=True)
class Move:
    player: int
    row: int
    col: int


class Board:
    def __init__(self, size: int) -> None:
        if size < 1:
            raise ValueError("size must be at least 1")
        self.size = size
        self._cells: list[list[int | None]] = [[None] * size for _ in range(size)]

    def contains(self, row: int, col: int) -> bool:
        return 0 <= row < self.size and 0 <= col < self.size

    def get(self, row: int, col: int) -> int | None:
        return self._cells[row][col]

    def set(self, row: int, col: int, player: int) -> None:
        self._cells[row][col] = player

    def clear(self, row: int, col: int) -> None:
        self._cells[row][col] = None


class WinRule(ABC):
    """Belongs to one game, because it may remember moves."""

    @abstractmethod
    def placed(self, board: Board, move: Move) -> bool:
        """Called after the piece is on the board. True if this move wins."""

    def removed(self, move: Move) -> None:
        """Called on undo. Rules without memory need nothing here."""


class FullLine(WinRule):
    """A whole row, column or diagonal. O(1) per move."""

    def __init__(self, size: int, players: int) -> None:
        self._size = size
        # rows 0..n-1, columns n..2n-1, then the two diagonals
        self._counts = [[0] * players for _ in range(2 * size + 2)]

    def _lines(self, move: Move) -> list[int]:
        lines = [move.row, self._size + move.col]
        if move.row == move.col:
            lines.append(2 * self._size)
        if move.row + move.col == self._size - 1:  # not elif: the centre is on both
            lines.append(2 * self._size + 1)
        return lines

    def placed(self, board: Board, move: Move) -> bool:
        won = False
        for line in self._lines(move):
            self._counts[line][move.player] += 1
            won = won or self._counts[line][move.player] == self._size
        return won

    def removed(self, move: Move) -> None:
        for line in self._lines(move):
            self._counts[line][move.player] -= 1


class KInARow(WinRule):
    """K neighbouring pieces in any direction. O(K) per move, no memory."""

    def __init__(self, k: int) -> None:
        if k < 1:
            raise ValueError("k must be at least 1")
        self._k = k

    def _run(self, board: Board, move: Move, dr: int, dc: int) -> int:
        """Own pieces next to the move in one direction, at most k - 1."""
        length = 0
        row, col = move.row + dr, move.col + dc
        while length < self._k - 1 and board.contains(row, col) and board.get(row, col) == move.player:
            length += 1
            row, col = row + dr, col + dc
        return length

    def placed(self, board: Board, move: Move) -> bool:
        return any(
            1 + self._run(board, move, dr, dc) + self._run(board, move, -dr, -dc) >= self._k
            for dr, dc in ((0, 1), (1, 0), (1, 1), (1, -1))
        )


class Game:
    def __init__(self, size: int, players: int, rule: WinRule) -> None:
        if players < 2:
            raise ValueError("at least two players are needed")
        self._board = Board(size)
        self._players = players
        self._rule = rule
        self._history: list[Move] = []
        self._status = Status.RUNNING

    @property
    def status(self) -> Status:
        return self._status

    @property
    def turn(self) -> int:
        return len(self._history) % self._players

    @property
    def winner(self) -> int | None:
        return self._history[-1].player if self._status is Status.WON else None

    def play(self, player: int, row: int, col: int) -> Status:
        if self._status is not Status.RUNNING:
            raise IllegalMove("the game is over")
        if player != self.turn:
            raise IllegalMove(f"it is player {self.turn}'s turn")
        if not self._board.contains(row, col):
            raise IllegalMove("outside the board")
        if self._board.get(row, col) is not None:
            raise IllegalMove("cell is taken")

        move = Move(player, row, col)
        self._board.set(row, col, player)
        self._history.append(move)
        if self._rule.placed(self._board, move):  # first, because the last cell can also win
            self._status = Status.WON
        elif len(self._history) == self._board.size**2:
            self._status = Status.DRAW
        return self._status

    def undo(self) -> None:
        if not self._history:
            raise IllegalMove("nothing to undo")
        move = self._history.pop()
        self._board.clear(move.row, move.col)
        self._rule.removed(move)
        self._status = Status.RUNNING


def classic(size: int, players: int = 2) -> Game:
    return Game(size, players, FullLine(size, players))


def play_all(game: Game, cells: list[tuple[int, int]]) -> Status:
    for row, col in cells:
        game.play(game.turn, row, col)
    return game.status


def illegal(action: Callable[[], object], reason: str) -> bool:
    try:
        action()
    except IllegalMove as error:
        return reason in str(error)
    return False


# Each kind of line. Player 0 starts.
assert play_all(classic(3), [(0, 0), (1, 0), (0, 1), (1, 1), (0, 2)]) is Status.WON
assert play_all(classic(3), [(0, 0), (0, 1), (1, 0), (1, 1), (2, 0)]) is Status.WON
assert play_all(classic(3), [(0, 0), (0, 1), (2, 2), (0, 2), (1, 1)]) is Status.WON  # centre last
assert play_all(classic(3), [(0, 2), (0, 1), (2, 0), (0, 0), (1, 1)]) is Status.WON  # other diagonal

# A draw, and a win with the very last cell.
draw = [(0, 0), (1, 1), (0, 2), (0, 1), (2, 1), (1, 0), (1, 2), (2, 2), (2, 0)]
assert play_all(classic(3), draw) is Status.DRAW
last = [(0, 0), (0, 1), (0, 2), (1, 0), (1, 1), (1, 2), (2, 1), (2, 0), (2, 2)]
assert play_all(classic(3), last) is Status.WON

# Refused moves change nothing; undo after a win reopens the game.
game = classic(3)
game.play(0, 0, 0)
assert illegal(lambda: game.play(0, 1, 1), "player 1's turn")
assert illegal(lambda: game.play(1, 0, 0), "taken")
assert illegal(lambda: game.play(1, 3, 0), "outside")
assert game.turn == 1
play_all(game, [(1, 0), (0, 1), (1, 1), (0, 2)])
assert game.winner == 0
assert illegal(lambda: game.play(1, 2, 2), "over")
game.undo()
assert game.status is Status.RUNNING and game.winner is None and game.turn == 0
assert game.play(0, 2, 2) is Status.RUNNING  # the row counter went back down
assert game.play(1, 1, 2) is Status.WON and game.winner == 1

# Another rule, three players: no change in Game.
gomoku = Game(5, 3, KInARow(3))
assert play_all(gomoku, [(0, 0), (4, 0), (4, 4), (0, 1), (4, 1), (4, 3), (0, 3), (3, 0), (3, 4)]) is Status.RUNNING
assert gomoku.play(0, 0, 2) is Status.WON  # fills the gap in the middle

# On random games both rules agree when k equals the board size, also after undoing everything.
rng = random.Random(7)
for _ in range(300):
    cells = [(row, col) for row in range(4) for col in range(4)]
    rng.shuffle(cells)
    fast, slow = classic(4), Game(4, 2, KInARow(4))
    for _ in range(2):
        moves = 0
        for row, col in cells:
            if fast.status is not Status.RUNNING:
                break
            assert fast.play(fast.turn, row, col) is slow.play(slow.turn, row, col)
            moves += 1
        for _ in range(moves):
            fast.undo()
            slow.undo()
```

```cpp
#include <algorithm>
#include <cassert>
#include <memory>
#include <optional>
#include <random>
#include <stdexcept>
#include <string>
#include <utility>
#include <vector>

enum class Status { Running, Won, Draw };

struct IllegalMove : std::runtime_error {
    using std::runtime_error::runtime_error;
};

struct Move {
    int player;
    int row;
    int col;
};

class Board {
public:
    explicit Board(int size) : size_(size) {
        if (size < 1) throw std::invalid_argument("size must be at least 1");
        cells_.assign(size, std::vector<int>(size, EMPTY));
    }
    int size() const { return size_; }
    bool contains(int row, int col) const { return row >= 0 && row < size_ && col >= 0 && col < size_; }
    bool isEmpty(int row, int col) const { return cells_[row][col] == EMPTY; }
    int get(int row, int col) const { return cells_[row][col]; }
    void set(int row, int col, int player) { cells_[row][col] = player; }
    void clear(int row, int col) { cells_[row][col] = EMPTY; }

private:
    static constexpr int EMPTY = -1;
    int size_;
    std::vector<std::vector<int>> cells_;
};

// Belongs to one game, because it may remember moves.
class WinRule {
public:
    virtual ~WinRule() = default;
    // Called after the piece is on the board. True if this move wins.
    virtual bool placed(const Board& board, const Move& move) = 0;
    // Called on undo. Rules without memory need nothing here.
    virtual void removed(const Move&) {}
};

// A whole row, column or diagonal. O(1) per move.
class FullLine : public WinRule {
public:
    FullLine(int size, int players)
        : size_(size), counts_(2 * size + 2, std::vector<int>(players, 0)) {}  // rows, columns, two diagonals
    bool placed(const Board&, const Move& move) override {
        bool won = false;
        for (int line : lines(move)) won = ++counts_[line][move.player] == size_ || won;
        return won;
    }
    void removed(const Move& move) override {
        for (int line : lines(move)) --counts_[line][move.player];
    }

private:
    std::vector<int> lines(const Move& move) const {
        std::vector<int> result{move.row, size_ + move.col};
        if (move.row == move.col) result.push_back(2 * size_);
        if (move.row + move.col == size_ - 1) result.push_back(2 * size_ + 1);  // not else: the centre is on both
        return result;
    }
    int size_;
    std::vector<std::vector<int>> counts_;
};

// K neighbouring pieces in any direction. O(K) per move, no memory.
class KInARow : public WinRule {
public:
    explicit KInARow(int k) : k_(k) {
        if (k < 1) throw std::invalid_argument("k must be at least 1");
    }
    bool placed(const Board& board, const Move& move) override {
        constexpr int directions[4][2] = {{0, 1}, {1, 0}, {1, 1}, {1, -1}};
        for (auto [dr, dc] : directions)
            if (1 + run(board, move, dr, dc) + run(board, move, -dr, -dc) >= k_) return true;
        return false;
    }

private:
    // Own pieces next to the move in one direction, at most k - 1.
    int run(const Board& board, const Move& move, int dr, int dc) const {
        int length = 0;
        int row = move.row + dr, col = move.col + dc;
        while (length < k_ - 1 && board.contains(row, col) && board.get(row, col) == move.player) {
            ++length;
            row += dr;
            col += dc;
        }
        return length;
    }
    int k_;
};

class Game {
public:
    Game(int size, int players, std::unique_ptr<WinRule> rule)
        : board_(size), players_(players), rule_(std::move(rule)) {
        if (players < 2) throw std::invalid_argument("at least two players are needed");
    }

    Status status() const { return status_; }
    int turn() const { return static_cast<int>(history_.size()) % players_; }
    std::optional<int> winner() const {
        return status_ == Status::Won ? std::optional<int>(history_.back().player) : std::nullopt;
    }

    Status play(int player, int row, int col) {
        if (status_ != Status::Running) throw IllegalMove("the game is over");
        if (player != turn()) throw IllegalMove("it is player " + std::to_string(turn()) + "'s turn");
        if (!board_.contains(row, col)) throw IllegalMove("outside the board");
        if (!board_.isEmpty(row, col)) throw IllegalMove("cell is taken");

        Move move{player, row, col};
        board_.set(row, col, player);
        history_.push_back(move);
        if (rule_->placed(board_, move))  // first, because the last cell can also win
            status_ = Status::Won;
        else if (static_cast<int>(history_.size()) == board_.size() * board_.size())
            status_ = Status::Draw;
        return status_;
    }

    void undo() {
        if (history_.empty()) throw IllegalMove("nothing to undo");
        Move move = history_.back();
        history_.pop_back();
        board_.clear(move.row, move.col);
        rule_->removed(move);
        status_ = Status::Running;
    }

private:
    Board board_;
    int players_;
    std::unique_ptr<WinRule> rule_;
    std::vector<Move> history_;
    Status status_ = Status::Running;
};

using Cells = std::vector<std::pair<int, int>>;

Game classic(int size, int players = 2) { return Game(size, players, std::make_unique<FullLine>(size, players)); }

Status playAll(Game& game, const Cells& cells) {
    for (auto [row, col] : cells) game.play(game.turn(), row, col);
    return game.status();
}

Status resultOf(const Cells& cells) {
    Game game = classic(3);
    return playAll(game, cells);
}

template <typename F>
bool illegal(F action, const std::string& reason) {
    try {
        action();
    } catch (const IllegalMove& error) {
        return std::string(error.what()).find(reason) != std::string::npos;
    }
    return false;
}

int main() {
    // Each kind of line. Player 0 starts.
    assert(resultOf({{0, 0}, {1, 0}, {0, 1}, {1, 1}, {0, 2}}) == Status::Won);
    assert(resultOf({{0, 0}, {0, 1}, {1, 0}, {1, 1}, {2, 0}}) == Status::Won);
    assert(resultOf({{0, 0}, {0, 1}, {2, 2}, {0, 2}, {1, 1}}) == Status::Won);  // centre last
    assert(resultOf({{0, 2}, {0, 1}, {2, 0}, {0, 0}, {1, 1}}) == Status::Won);  // other diagonal

    // A draw, and a win with the very last cell.
    assert(resultOf({{0, 0}, {1, 1}, {0, 2}, {0, 1}, {2, 1}, {1, 0}, {1, 2}, {2, 2}, {2, 0}}) == Status::Draw);
    assert(resultOf({{0, 0}, {0, 1}, {0, 2}, {1, 0}, {1, 1}, {1, 2}, {2, 1}, {2, 0}, {2, 2}}) == Status::Won);

    // Refused moves change nothing; undo after a win reopens the game.
    Game game = classic(3);
    game.play(0, 0, 0);
    assert(illegal([&] { game.play(0, 1, 1); }, "player 1's turn"));
    assert(illegal([&] { game.play(1, 0, 0); }, "taken"));
    assert(illegal([&] { game.play(1, 3, 0); }, "outside"));
    assert(game.turn() == 1);
    playAll(game, {{1, 0}, {0, 1}, {1, 1}, {0, 2}});
    assert(game.winner() == 0);
    assert(illegal([&] { game.play(1, 2, 2); }, "over"));
    game.undo();
    assert(game.status() == Status::Running && !game.winner() && game.turn() == 0);
    assert(game.play(0, 2, 2) == Status::Running);  // the row counter went back down
    assert(game.play(1, 1, 2) == Status::Won && game.winner() == 1);

    // Another rule, three players: no change in Game.
    Game gomoku(5, 3, std::make_unique<KInARow>(3));
    assert(playAll(gomoku, {{0, 0}, {4, 0}, {4, 4}, {0, 1}, {4, 1}, {4, 3}, {0, 3}, {3, 0}, {3, 4}}) ==
           Status::Running);
    assert(gomoku.play(0, 0, 2) == Status::Won);  // fills the gap in the middle

    // On random games both rules agree when k equals the board size, also after undoing everything.
    std::mt19937 rng(7);
    for (int round = 0; round < 300; ++round) {
        Cells cells;
        for (int row = 0; row < 4; ++row)
            for (int col = 0; col < 4; ++col) cells.emplace_back(row, col);
        std::shuffle(cells.begin(), cells.end(), rng);
        Game fast = classic(4);
        Game slow(4, 2, std::make_unique<KInARow>(4));
        for (int repeat = 0; repeat < 2; ++repeat) {
            int moves = 0;
            for (auto [row, col] : cells) {
                if (fast.status() != Status::Running) break;
                Status a = fast.play(fast.turn(), row, col);
                Status b = slow.play(slow.turn(), row, col);
                assert(a == b);
                ++moves;
            }
            for (; moves > 0; --moves) {
                fast.undo();
                slow.undo();
            }
        }
    }
}
```

**Memory.** The counters need `(2N + 2) × players` numbers, so O(N) for a fixed number of players. The board itself is O(N²). On a 3 x 3 board the counters are actually larger, which does not matter.

## Concurrency considerations

A local game needs no locks. For an online game:

- **One lock per game**, or one queue per game. `play` checks the turn and the cell, then writes. Two requests between those steps could both take the same cell. Different games share nothing.
- **Lost replies.** A client that repeats a move after a timeout gets "not your turn", although the first try worked. Send the expected move number with each move. If that move is already recorded with the same cell, return success again.
- **Several servers.** Store the moves as rows with a unique key on `(game_id, move_number)` and another on `(game_id, row, col)`. The database then rejects the loser of a race.
- **Watchers** should receive finished, unchanging events ("move 5: player 0 at 2,2"), never the live board.
- **Undo online** needs the opponent's agreement. That is a product rule, so ask.

## Likely extensions

| Request | Where it goes |
|---|---|
| Five in a row on 15 x 15 | `KInARow(5)`. Already works |
| Connect Four | `KInARow(4)` for the win. Choosing a column and letting the piece fall is a new *placement* rule, so `play` needs a second small interface, and the board must allow different width and height |
| Player with a time limit | An injected clock and a check in `play` |
| Computer opponent | A function from game to cell. It uses the same `play` and `undo`, which suits a minimax search |
| Announce a draw early | With `FullLine`, a line is dead once two players have a piece in it. When all lines are dead, it is a draw |
| Save and replay | Store size, rule and moves, and play them again |
| Chess | **Does not fit.** Pieces move and differ. Sharing a base class with chess would leave almost nothing in it |

Do not build a general `BoardGame` framework in the interview. One interface for the rule that varies is enough.

## What a senior candidate says

> "I keep a counter per line and player, so a win check costs at most four increments. That only works when the whole line must be filled. For K in a row I walk from the last move instead, and both sit behind the same win-rule interface."

## Rubric

- Asks about board size, win rule and number of players
- Detects a win in O(1) and explains the counters
- Handles the centre cell on both diagonals
- Checks for a win before a draw
- Refuses a wrong turn, a taken cell and play after the end, without side effects
- Puts the win rule behind an interface, and knows why counters fail for K in a row
- Implements undo by reversing the move and the counters
- Avoids needless classes and says which games would not fit

## Sources

- [Tech Interview: tic-tac-toe low-level design](https://www.techinterview.org/post/3233463788/lld-tic-tac-toe-game/)
- [NeetCode: design tic-tac-toe](https://neetcode.io/solutions/design-tic-tac-toe)
- [LeetCode 348 notes: design tic-tac-toe](https://tamnd.github.io/brain/practice/leetcode/03/0348.md)
- [DEV: tic-tac-toe with O(1) win detection](https://dev.to/machinecodingmaster/java-lld-design-tic-tac-toe-with-o1-win-detection-5gpg)
