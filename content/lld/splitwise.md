# Splitwise: expense sharing

People in a group pay for things and split the cost. The program must always know who owes whom. Two things separate good answers: shares that add up to the exact total, and an honest explanation of what "simplify debts" can promise.

## Requirements

| Question | Answer assumed here |
|---|---|
| Which kinds of split? | Equal, exact amounts, and percentages |
| Who can pay? | One person per expense. They need not be part of the split |
| How precise are percentages? | Two decimals, stored as basis points (33.33% = 3333) |
| What happens to leftover cents? | They go to the shares that lost most in rounding. Ties go to whoever is listed first |
| Can an expense be deleted? | Yes, and its effect is undone |
| Can someone pay back more than they owe? | No, it is refused |
| Out of scope | Several currencies, several payers, real payments, notifications |

Rules that must always hold:

1. The shares of an expense add up to exactly its total.
2. The net balances in a group add up to zero.
3. Between two people there is one debt, in one direction.
4. Simplifying never changes anyone's net balance.
5. A refused operation changes nothing.

## Entities and relationships

```mermaid
classDiagram
  class Group {
    +addExpense(payer, total, split) int
    +deleteExpense(id)
    +settle(debtor, creditor, amount)
    +owed(debtor, creditor) int
    +net() Map
    +simplify() List
  }
  class Split {
    <<interface>>
    +shares(total) Map
  }
  class Expense {
    payer
    shares
  }
  class Transfer {
    debtor
    creditor
    amount
  }
  Group "1" *-- "many" Expense
  Group ..> Split : uses once
  Group ..> Transfer : returns
  Split <|.. EqualSplit
  Split <|.. ExactSplit
  Split <|.. PercentSplit
```

## Key design decisions

| Decision | Alternative | Why this one |
|---|---|---|
| Money in whole cents | Floating point | `0.1 + 0.2` is not `0.3`. Balances would drift |
| Percentages in basis points | Floating point | "Adds up to 100%" becomes an exact check |
| Largest-remainder rounding | Round each share | Rounding 10.00 / 3 three times gives 9.99 |
| Each split type validates itself | A `switch` on an enum in `Group` | A new split type does not touch `Group` |
| The expense stores computed shares | Store the split and recompute | Deleting must undo exactly what was added, even if rounding rules change later |
| One signed number per pair of people | Two numbers, one per direction | Debts cancel by themselves |
| Net balance is calculated | Stored beside the pair debts | Two copies can disagree. Cache it only if reads are slow |

**Rounding by largest remainder.** Give everyone the rounded-down share. A few cents are left over, always fewer than the number of people. Give one each to the shares with the largest lost fraction. Equal split is the same algorithm with every weight set to 1.

**Simplifying debts.** If Asha owes Ben 10 and Ben owes Chen 10, then Asha can pay Chen directly. Only net balances matter:

1. Add up each person's net balance and drop the zeros.
2. Match the person who owes most with the person who is owed most.
3. Transfer the smaller of the two amounts. At least one of them reaches zero.
4. Repeat until nobody is left.

Each transfer clears at least one person and the last clears two. So `n` people with a non-zero balance need **at most `n - 1` transfers**.

**It does not always give the fewest.** Suppose two people owe 8 and 6, and three are owed 6, 4 and 4:

| Method | Transfers | Count |
|---|---|---|
| Greedy | 8 pays 6; 6 pays 4; then two payments of 2 | 4 |
| Best | 6 pays 6; 8 pays 4 and 4 | 3 |

The best plan splits people into as many groups as possible that each add up to zero. A group of size `k` needs `k - 1` transfers. Finding that grouping is NP-hard, because it contains the subset-sum problem. For about 15 to 20 people an exact search over subsets is practical. Beyond that, greedy is a sensible choice if you describe it correctly: "few transfers", not "the fewest".

## Solution

```python
from abc import ABC, abstractmethod
from collections.abc import Callable
from dataclasses import dataclass
from heapq import heapify, heappop, heappush


class ExpenseError(Exception):
    pass


def allocate(total: int, weights: dict[str, int]) -> dict[str, int]:
    """Splits total by weight. The result adds up to exactly total."""
    whole = sum(weights.values())
    shares = {name: total * weight // whole for name, weight in weights.items()}
    left_over = total - sum(shares.values())
    # sorted is stable, so ties go to whoever is listed first
    by_lost_fraction = sorted(weights, key=lambda name: -(total * weights[name] % whole))
    for name in by_lost_fraction[:left_over]:
        shares[name] += 1
    return shares


class Split(ABC):
    @abstractmethod
    def shares(self, total: int) -> dict[str, int]:
        """Cents for each person, adding up to total. Raises if impossible."""


class EqualSplit(Split):
    def __init__(self, people: list[str]) -> None:
        if not people or len(set(people)) != len(people):
            raise ExpenseError("people must be listed once each")
        self._people = people

    def shares(self, total: int) -> dict[str, int]:
        return allocate(total, {name: 1 for name in self._people})


class ExactSplit(Split):
    def __init__(self, amounts: dict[str, int]) -> None:
        if any(amount < 0 for amount in amounts.values()):
            raise ExpenseError("a share cannot be negative")
        self._amounts = dict(amounts)

    def shares(self, total: int) -> dict[str, int]:
        if sum(self._amounts.values()) != total:
            raise ExpenseError("shares do not add up to the total")
        return dict(self._amounts)


class PercentSplit(Split):
    """Percentages in basis points: 2550 means 25.50%."""

    def __init__(self, basis_points: dict[str, int]) -> None:
        if any(points < 0 for points in basis_points.values()):
            raise ExpenseError("a percentage cannot be negative")
        if sum(basis_points.values()) != 10_000:
            raise ExpenseError("percentages do not add up to 100")
        self._points = dict(basis_points)

    def shares(self, total: int) -> dict[str, int]:
        return allocate(total, self._points)


@dataclass(frozen=True)
class Expense:
    payer: str
    shares: dict[str, int]


@dataclass(frozen=True)
class Transfer:
    debtor: str
    creditor: str
    amount: int


def settle_up_plan(net: dict[str, int]) -> list[Transfer]:
    """Greedy: at most n - 1 transfers, but not always the fewest possible."""
    creditors = [(-amount, name) for name, amount in net.items() if amount > 0]
    debtors = [(amount, name) for name, amount in net.items() if amount < 0]
    heapify(creditors)  # both heaps hold negative numbers, so the largest amount is first
    heapify(debtors)
    plan = []
    while creditors:
        credit, creditor = heappop(creditors)
        debt, debtor = heappop(debtors)
        amount = min(-credit, -debt)
        plan.append(Transfer(debtor, creditor, amount))
        if credit + amount < 0:
            heappush(creditors, (credit + amount, creditor))
        if debt + amount < 0:
            heappush(debtors, (debt + amount, debtor))
    return plan


class Group:
    def __init__(self, members: list[str]) -> None:
        if len(set(members)) != len(members):
            raise ExpenseError("member names must be unique")
        self._members = set(members)
        self._expenses: dict[int, Expense] = {}
        self._pairs: dict[tuple[str, str], int] = {}  # (a, b) with a < b: what a owes b, may be negative
        self._next_id = 1

    def add_expense(self, payer: str, total: int, split: Split) -> int:
        if total <= 0:
            raise ExpenseError("total must be positive")
        shares = split.shares(total)
        self._check_members(payer, *shares)
        expense_id = self._next_id
        self._next_id += 1
        self._expenses[expense_id] = Expense(payer, shares)
        for name, share in shares.items():
            self._add_debt(name, payer, share)
        return expense_id

    def delete_expense(self, expense_id: int) -> None:
        expense = self._expenses.pop(expense_id, None)
        if expense is None:
            raise ExpenseError(f"no expense {expense_id}")
        for name, share in expense.shares.items():
            self._add_debt(name, expense.payer, -share)

    def settle(self, debtor: str, creditor: str, amount: int) -> None:
        """Records that debtor paid creditor outside the app."""
        self._check_members(debtor, creditor)
        if not 0 < amount <= self.owed(debtor, creditor):
            raise ExpenseError("can only pay back what is owed")
        self._add_debt(debtor, creditor, -amount)

    def owed(self, debtor: str, creditor: str) -> int:
        """Negative when the creditor is the one who owes."""
        if debtor < creditor:
            return self._pairs.get((debtor, creditor), 0)
        return -self._pairs.get((creditor, debtor), 0)

    def net(self) -> dict[str, int]:
        """Positive: the group owes this person."""
        result = {name: 0 for name in self._members}
        for (a, b), amount in self._pairs.items():
            result[a] -= amount
            result[b] += amount
        return result

    def simplify(self) -> list[Transfer]:
        """Replaces the debts by fewer ones with the same net balances."""
        plan = settle_up_plan(self.net())
        self._pairs.clear()
        for transfer in plan:
            self._add_debt(transfer.debtor, transfer.creditor, transfer.amount)
        return plan

    def _add_debt(self, debtor: str, creditor: str, amount: int) -> None:
        if debtor == creditor:
            return  # your own share of what you paid
        if debtor > creditor:
            debtor, creditor, amount = creditor, debtor, -amount
        key = (debtor, creditor)
        self._pairs[key] = self._pairs.get(key, 0) + amount

    def _check_members(self, *names: str) -> None:
        for name in names:
            if name not in self._members:
                raise ExpenseError(f"{name} is not in the group")


def raises(action: Callable[[], object]) -> bool:
    try:
        action()
    except ExpenseError:
        return True
    return False


# Rounding: every cent is assigned, in a predictable way.
assert EqualSplit(["a", "b", "c"]).shares(1000) == {"a": 334, "b": 333, "c": 333}
assert EqualSplit(["a", "b", "c"]).shares(2) == {"a": 1, "b": 1, "c": 0}
assert PercentSplit({"a": 3333, "b": 3333, "c": 3334}).shares(100) == {"a": 33, "b": 33, "c": 34}
assert PercentSplit({"a": 1250, "b": 8750, "c": 0}).shares(101) == {"a": 13, "b": 88, "c": 0}
for total in range(1, 500):
    assert sum(PercentSplit({"a": 1, "b": 4999, "c": 5000}).shares(total).values()) == total

# Balances.
group = Group(["asha", "ben", "chen"])
group.add_expense("asha", 3000, EqualSplit(["asha", "ben", "chen"]))
assert group.owed("ben", "asha") == 1000
assert group.owed("asha", "ben") == -1000
taxi = group.add_expense("ben", 1500, ExactSplit({"asha": 400, "chen": 1100}))  # ben did not ride
assert group.owed("ben", "asha") == 600  # debts in both directions cancel
assert group.net() == {"asha": 1600, "ben": 500, "chen": -2100}

# Refused operations change nothing.
before = group.net()
assert raises(lambda: group.add_expense("ben", 1000, ExactSplit({"asha": 400, "chen": 500})))
assert raises(lambda: group.add_expense("ben", 1000, EqualSplit(["ben", "stranger"])))
assert raises(lambda: group.add_expense("ben", 0, EqualSplit(["ben"])))
assert raises(lambda: PercentSplit({"asha": 5000, "ben": 4999}))
assert raises(lambda: ExactSplit({"asha": -5, "ben": 5}))
assert raises(lambda: EqualSplit([]))
assert raises(lambda: group.settle("ben", "asha", 601))
assert raises(lambda: group.settle("asha", "ben", 1))  # wrong direction
assert group.net() == before

# Paying back and deleting.
group.settle("ben", "asha", 600)
assert group.owed("ben", "asha") == 0
group.delete_expense(taxi)
assert group.owed("ben", "asha") == 400  # 1000 for dinner, 600 already paid
assert raises(lambda: group.delete_expense(taxi))

# Simplify: a chain becomes one payment and net balances stay the same.
chain = Group(["asha", "ben", "chen"])
chain.add_expense("ben", 1000, ExactSplit({"asha": 1000}))
chain.add_expense("chen", 1000, ExactSplit({"ben": 1000}))
before = chain.net()
assert chain.simplify() == [Transfer("asha", "chen", 1000)]
assert chain.net() == before
chain.settle("asha", "chen", 1000)
assert set(chain.net().values()) == {0}
assert chain.simplify() == []

# Greedy is correct, but here it needs 4 transfers where 3 are enough.
net = {"p": -8, "q": -6, "x": 6, "y": 4, "z": 4}
best = [Transfer("q", "x", 6), Transfer("p", "y", 4), Transfer("p", "z", 4)]
greedy = settle_up_plan(net)
assert len(greedy) == 4
for plan in (greedy, best):
    left = dict(net)
    for transfer in plan:
        left[transfer.debtor] += transfer.amount
        left[transfer.creditor] -= transfer.amount
    assert set(left.values()) == {0}
```

```cpp
#include <algorithm>
#include <cassert>
#include <map>
#include <numeric>
#include <queue>
#include <set>
#include <stdexcept>
#include <string>
#include <tuple>
#include <utility>
#include <vector>

struct ExpenseError : std::runtime_error {
    using std::runtime_error::runtime_error;
};

using Cents = long long;
using Shares = std::vector<std::pair<std::string, Cents>>;  // keeps the listed order; also used for weights

Cents sum(const Shares& shares) {
    return std::accumulate(shares.begin(), shares.end(), Cents{0},
                           [](Cents total, const auto& share) { return total + share.second; });
}

void checkShares(const Shares& shares) {
    std::set<std::string> names;
    for (const auto& [name, value] : shares) {
        if (value < 0) throw ExpenseError("a share cannot be negative");
        if (!names.insert(name).second) throw ExpenseError("people must be listed once each");
    }
}

// Splits total by weight. The result adds up to exactly total.
Shares allocate(Cents total, const Shares& weights) {
    Cents whole = sum(weights);
    Shares shares = weights;
    for (auto& [name, value] : shares) value = total * value / whole;
    auto leftOver = static_cast<std::size_t>(total - sum(shares));
    std::vector<std::size_t> order(weights.size());
    std::iota(order.begin(), order.end(), 0);
    // stable, so ties go to whoever is listed first
    std::stable_sort(order.begin(), order.end(), [&](std::size_t a, std::size_t b) {
        return total * weights[a].second % whole > total * weights[b].second % whole;
    });
    for (std::size_t i = 0; i < leftOver; ++i) ++shares[order[i]].second;
    return shares;
}

class Split {
public:
    virtual ~Split() = default;
    // Cents for each person, adding up to total. Throws if impossible.
    virtual Shares shares(Cents total) const = 0;
};

class EqualSplit : public Split {
public:
    explicit EqualSplit(const std::vector<std::string>& people) {
        if (people.empty()) throw ExpenseError("nobody to split between");
        for (const auto& name : people) weights_.emplace_back(name, 1);
        checkShares(weights_);
    }
    Shares shares(Cents total) const override { return allocate(total, weights_); }

private:
    Shares weights_;
};

class ExactSplit : public Split {
public:
    explicit ExactSplit(Shares amounts) : amounts_(std::move(amounts)) { checkShares(amounts_); }
    Shares shares(Cents total) const override {
        if (sum(amounts_) != total) throw ExpenseError("shares do not add up to the total");
        return amounts_;
    }

private:
    Shares amounts_;
};

// Percentages in basis points: 2550 means 25.50%.
class PercentSplit : public Split {
public:
    explicit PercentSplit(Shares basisPoints) : points_(std::move(basisPoints)) {
        checkShares(points_);
        if (sum(points_) != 10'000) throw ExpenseError("percentages do not add up to 100");
    }
    Shares shares(Cents total) const override { return allocate(total, points_); }

private:
    Shares points_;
};

struct Expense {
    std::string payer;
    Shares shares;
};

struct Transfer {
    std::string debtor;
    std::string creditor;
    Cents amount;
    bool operator==(const Transfer& o) const {
        return std::tie(debtor, creditor, amount) == std::tie(o.debtor, o.creditor, o.amount);
    }
};

using Net = std::map<std::string, Cents>;

// Greedy: at most n - 1 transfers, but not always the fewest possible.
std::vector<Transfer> settleUpPlan(const Net& net) {
    std::priority_queue<std::pair<Cents, std::string>> creditors, debtors;  // largest amount first
    for (const auto& [name, amount] : net) {
        if (amount > 0) creditors.emplace(amount, name);
        if (amount < 0) debtors.emplace(-amount, name);
    }
    std::vector<Transfer> plan;
    while (!creditors.empty()) {
        auto [credit, creditor] = creditors.top();
        auto [debt, debtor] = debtors.top();
        creditors.pop();
        debtors.pop();
        Cents amount = std::min(credit, debt);
        plan.push_back({debtor, creditor, amount});
        if (credit > amount) creditors.emplace(credit - amount, creditor);
        if (debt > amount) debtors.emplace(debt - amount, debtor);
    }
    return plan;
}

class Group {
public:
    explicit Group(const std::vector<std::string>& members) : members_(members.begin(), members.end()) {
        if (members_.size() != members.size()) throw ExpenseError("member names must be unique");
    }

    int addExpense(const std::string& payer, Cents total, const Split& split) {
        if (total <= 0) throw ExpenseError("total must be positive");
        Shares shares = split.shares(total);
        checkMember(payer);
        for (const auto& [name, share] : shares) checkMember(name);
        for (const auto& [name, share] : shares) addDebt(name, payer, share);
        expenses_.emplace(nextId_, Expense{payer, shares});
        return nextId_++;
    }

    void deleteExpense(int id) {
        auto it = expenses_.find(id);
        if (it == expenses_.end()) throw ExpenseError("no expense " + std::to_string(id));
        for (const auto& [name, share] : it->second.shares) addDebt(name, it->second.payer, -share);
        expenses_.erase(it);
    }

    // Records that debtor paid creditor outside the app.
    void settle(const std::string& debtor, const std::string& creditor, Cents amount) {
        checkMember(debtor);
        checkMember(creditor);
        if (amount <= 0 || amount > owed(debtor, creditor)) throw ExpenseError("can only pay back what is owed");
        addDebt(debtor, creditor, -amount);
    }

    // Negative when the creditor is the one who owes.
    Cents owed(const std::string& debtor, const std::string& creditor) const {
        bool ordered = debtor < creditor;
        auto it = pairs_.find(ordered ? std::pair(debtor, creditor) : std::pair(creditor, debtor));
        if (it == pairs_.end()) return 0;
        return ordered ? it->second : -it->second;
    }

    // Positive: the group owes this person.
    Net net() const {
        Net result;
        for (const auto& name : members_) result[name] = 0;
        for (const auto& [pair, amount] : pairs_) {
            result[pair.first] -= amount;
            result[pair.second] += amount;
        }
        return result;
    }

    // Replaces the debts by fewer ones with the same net balances.
    std::vector<Transfer> simplify() {
        auto plan = settleUpPlan(net());
        pairs_.clear();
        for (const auto& t : plan) addDebt(t.debtor, t.creditor, t.amount);
        return plan;
    }

private:
    void addDebt(const std::string& debtor, const std::string& creditor, Cents amount) {
        if (debtor == creditor) return;  // your own share of what you paid
        if (debtor < creditor)
            pairs_[{debtor, creditor}] += amount;
        else
            pairs_[{creditor, debtor}] -= amount;
    }
    void checkMember(const std::string& name) const {
        if (!members_.count(name)) throw ExpenseError(name + " is not in the group");
    }

    std::set<std::string> members_;
    std::map<int, Expense> expenses_;
    std::map<std::pair<std::string, std::string>, Cents> pairs_;  // (a, b) with a < b: what a owes b, may be negative
    int nextId_ = 1;
};

template <typename F>
bool raises(F action) {
    try {
        action();
    } catch (const ExpenseError&) {
        return true;
    }
    return false;
}

bool allZero(const Net& net) {
    return std::all_of(net.begin(), net.end(), [](const auto& entry) { return entry.second == 0; });
}

int main() {
    // Rounding: every cent is assigned, in a predictable way.
    assert((EqualSplit({"a", "b", "c"}).shares(1000) == Shares{{"a", 334}, {"b", 333}, {"c", 333}}));
    assert((EqualSplit({"a", "b", "c"}).shares(2) == Shares{{"a", 1}, {"b", 1}, {"c", 0}}));
    assert((PercentSplit({{"a", 3333}, {"b", 3333}, {"c", 3334}}).shares(100) ==
            Shares{{"a", 33}, {"b", 33}, {"c", 34}}));
    assert((PercentSplit({{"a", 1250}, {"b", 8750}, {"c", 0}}).shares(101) ==
            Shares{{"a", 13}, {"b", 88}, {"c", 0}}));
    for (Cents total = 1; total < 500; ++total)
        assert(sum(PercentSplit({{"a", 1}, {"b", 4999}, {"c", 5000}}).shares(total)) == total);

    // Balances.
    Group group({"asha", "ben", "chen"});
    group.addExpense("asha", 3000, EqualSplit({"asha", "ben", "chen"}));
    assert(group.owed("ben", "asha") == 1000);
    assert(group.owed("asha", "ben") == -1000);
    int taxi = group.addExpense("ben", 1500, ExactSplit({{"asha", 400}, {"chen", 1100}}));  // ben did not ride
    assert(group.owed("ben", "asha") == 600);  // debts in both directions cancel
    assert((group.net() == Net{{"asha", 1600}, {"ben", 500}, {"chen", -2100}}));

    // Refused operations change nothing.
    Net before = group.net();
    assert(raises([&] { group.addExpense("ben", 1000, ExactSplit({{"asha", 400}, {"chen", 500}})); }));
    assert(raises([&] { group.addExpense("ben", 1000, EqualSplit({"ben", "stranger"})); }));
    assert(raises([&] { group.addExpense("ben", 0, EqualSplit({"ben"})); }));
    assert(raises([] { PercentSplit({{"asha", 5000}, {"ben", 4999}}); }));
    assert(raises([] { ExactSplit({{"asha", -5}, {"ben", 5}}); }));
    assert(raises([] { EqualSplit(std::vector<std::string>{}); }));
    assert(raises([&] { group.settle("ben", "asha", 601); }));
    assert(raises([&] { group.settle("asha", "ben", 1); }));  // wrong direction
    assert(group.net() == before);

    // Paying back and deleting.
    group.settle("ben", "asha", 600);
    assert(group.owed("ben", "asha") == 0);
    group.deleteExpense(taxi);
    assert(group.owed("ben", "asha") == 400);  // 1000 for dinner, 600 already paid
    assert(raises([&] { group.deleteExpense(taxi); }));

    // Simplify: a chain becomes one payment and net balances stay the same.
    Group chain({"asha", "ben", "chen"});
    chain.addExpense("ben", 1000, ExactSplit({{"asha", 1000}}));
    chain.addExpense("chen", 1000, ExactSplit({{"ben", 1000}}));
    before = chain.net();
    assert((chain.simplify() == std::vector<Transfer>{{"asha", "chen", 1000}}));
    assert(chain.net() == before);
    chain.settle("asha", "chen", 1000);
    assert(allZero(chain.net()));
    assert(chain.simplify().empty());

    // Greedy is correct, but here it needs 4 transfers where 3 are enough.
    Net net{{"p", -8}, {"q", -6}, {"x", 6}, {"y", 4}, {"z", 4}};
    std::vector<Transfer> best{{"q", "x", 6}, {"p", "y", 4}, {"p", "z", 4}};
    auto greedy = settleUpPlan(net);
    assert(greedy.size() == 4);
    for (const auto& plan : {greedy, best}) {
        Net left = net;
        for (const auto& t : plan) {
            left[t.debtor] += t.amount;
            left[t.creditor] -= t.amount;
        }
        assert(allZero(left));
    }
}
```

**Why `simplify` rewrites the debts.** Suppose it only returned a suggestion, and Asha then paid Chen. The old pair debts would still say that Asha owes Ben and Ben owes Chen, with a strange new debt from Chen to Asha. Everyone's net would be zero, but the screen would be confusing. The cost of rewriting is that someone may now owe a person they never shared an expense with, so real products make it a setting.

## Concurrency considerations

- **One lock per group.** Adding an expense changes several pairs and stores the record. Readers must not see half of it. Groups share nothing, so they never block each other.
- **Settle is check then act.** "Is this much owed?" and "reduce it" must happen under the same lock, or two taps on *Pay* both pass the check.
- **Retries.** A phone may send the same expense twice after a timeout. Accept a client-generated ID, and return the first result when it is seen again.
- **With a database**, write the expense, its shares and the balance change in one transaction. The expense and payment rows are the truth. Stored balances are a cache you can rebuild.
- **Simplify against new expenses.** If a plan is shown first and confirmed later, attach a group version number and refuse a plan that is out of date.

## Likely extensions

| Request | Where it goes |
|---|---|
| Split by shares ("2 parts for me, 1 for you") | A new `Split` that calls `allocate` with those weights |
| Itemised bill with tax and tip | A `Split` that adds items per person, then allocates tax by those sums |
| Fairer leftover cents | Rotate the order of names between expenses. Only `allocate`'s input changes |
| Edit an expense | Delete and add under one lock. Validate the new one first |
| History | Record settlements as rows too. This version keeps only their effect |
| Several payers | `payer` becomes a map of amounts paid. Work out paid minus share for each person, then assign debts. This changes `Expense` and `addExpense` |
| Several currencies | **A real change.** Keep separate balances per currency. Converting silently would make old debts move with the exchange rate |

## What a senior candidate says

> "I round once, with the largest remainder, so the shares always add up. For settling up I use a greedy plan. It needs at most n minus 1 payments, but it is not always the minimum. The exact minimum is NP-hard, and I would only compute it for small groups."

## Rubric

- Uses whole cents and exact percentages, never floating point
- Shares always add up to the total, with a stated rule for leftover cents
- Adds a split type without changing the group
- Checks everything before changing any balance
- Nets debts per pair and shows that all balances add up to zero
- Explains greedy settle-up and its limit of n - 1 transfers
- Admits that greedy is not always minimal, ideally with an example
- Protects settling from double submission

## Sources

- [The debts' clearing problem: a new approach (arXiv)](https://arxiv.org/pdf/1111.3663)
- [Algorithm behind Splitwise's debt simplification feature](https://medium.com/@mithunmk93/algorithm-behind-splitwises-debt-simplification-feature-8ac485e97688)
- [HackerNoon: a misleadingly difficult NP-hard interview problem](https://hackernoon.com/adventures-in-programming-interviews-misleadingly-difficult-np-hard-problem-43092597018c)
