# Tracker inventory

Source: `~/Downloads/DSA_Tracker (1).xlsx`, inspected read-only on 28 Dec 2026.

## What it is

A ready-made, untouched tracker: 23 sheets, 350 planned questions, 113 patterns, and a master list of 753 questions. No progress has been recorded. It covers DSA only.

| # | Sheet | Purpose |
|---|---|---|
| 1 | Dashboard | Formula-driven summary: solved, reviews due, cold-solve rate, average minutes, mistakes by type, next 8 reviews, topic-by-set grid |
| 2 | Plan | Written study method |
| 3 | Patterns | 113 patterns: Topic, Pattern, How to spot it, What to do, Usual cost, Learn it on, Problems, Solved, Cold rate |
| 4-21 | 18 topic sheets | The 350 planned questions with progress columns |
| 22 | Helper (hidden) | Formulas feeding the Dashboard; matches rows by problem name |
| 23 | All Problems | 753 questions: LC #, Problem, Topic, Pattern, Difficulty, Section |

Topic sheet columns (header is on row 2):
`LC # | Problem | Difficulty | Pattern | Date solved | Mins | Cold? (Y/N) | Trigger | Mistake type | D+3 | D+10 | D+21 | Next review | Notes`

## The method written into the sheet

- Order: Basics, then Core, then Depth, then Optional.
- Each session: reviews first; hide Pattern and Notes; 35 minutes for a Medium; take a hint after 15-20 minutes and mark it not cold.
- Mistake types: PATTERN, MISFIRE, TRANSLATE, EDGE, COMPLEXITY.
- Reviews at 3, 10 and 21 days after solving.
- Weekly: mock on Saturday evening, contest on Sunday morning.
- Finish line: Basics, Core and Depth done with reviews passed, plus three mocks in a row solving an unseen Medium in 35 minutes.

The app keeps these fields and the 35-minute and hint rules. It replaces the fixed 3/10/21 intervals with adaptive ones (decision Q11).

## Counts

Planned: 350. Easy 42, Medium 234, Hard 74. Basics 80, Core 140, Depth 80, Optional 50.
All Problems: 753 (403 "Not in plan"). Easy 133, Medium 453, Hard 167.

| Topic | Planned | Basics | Core | Depth | Optional | Easy | Medium | Hard | In All Problems |
|---|---|---|---|---|---|---|---|---|---|
| Recursion | 3 | 1 | 0 | 2 | 0 | 0 | 3 | 0 | 6 |
| Backtracking | 18 | 6 | 4 | 6 | 2 | 0 | 12 | 6 | 30 |
| Divide & Conquer | 6 | 1 | 0 | 3 | 2 | 0 | 4 | 2 | 10 |
| Dynamic Programming | 49 | 10 | 19 | 12 | 8 | 1 | 35 | 13 | 101 |
| Graphs | 45 | 8 | 15 | 9 | 13 | 1 | 31 | 13 | 85 |
| Trees | 37 | 10 | 12 | 7 | 8 | 9 | 22 | 6 | 75 |
| Heaps | 18 | 2 | 8 | 6 | 2 | 0 | 12 | 6 | 41 |
| Tries | 6 | 1 | 2 | 3 | 0 | 0 | 4 | 2 | 27 |
| Segment Tree | 3 | 1 | 0 | 1 | 1 | 0 | 1 | 2 | 9 |
| Greedy | 12 | 2 | 7 | 0 | 3 | 1 | 10 | 1 | 29 |
| Intervals | 8 | 3 | 2 | 3 | 0 | 0 | 7 | 1 | 14 |
| Binary Search | 19 | 6 | 11 | 2 | 0 | 3 | 14 | 2 | 52 |
| Sliding Window & Two Pointers | 31 | 7 | 16 | 5 | 3 | 6 | 20 | 5 | 64 |
| Stack & Queue | 26 | 5 | 14 | 7 | 0 | 2 | 18 | 6 | 46 |
| Linked List | 17 | 4 | 10 | 3 | 0 | 5 | 9 | 3 | 37 |
| Arrays & Hashing | 26 | 8 | 10 | 5 | 3 | 5 | 19 | 2 | 63 |
| Strings | 12 | 2 | 6 | 1 | 3 | 3 | 6 | 3 | 24 |
| Bit & Math | 14 | 3 | 4 | 5 | 2 | 6 | 7 | 1 | 40 |

Tab colours mark Recursion through Intervals as "heavy" topics and Binary Search through Bit & Math as "light".

## Patterns (113), with planned question counts

- **Recursion:** Recurse on a smaller copy 3
- **Backtracking:** Subsets: take or skip 2; Combinations: move forward only 3; Permutations: used set 2; Grid path with undo 1; Fill slots, prune invalid choices 6; Cut a string into pieces 4
- **Divide & Conquer:** Merge sort 2; Count pairs during a merge 2; Split, solve both sides, combine 2
- **Dynamic Programming:** Linear DP: decide the last step 6; Kadane: best ending here 3; 0/1 knapsack: each item once 4; Unbounded knapsack: reuse items 3; LIS: best chain ending here 4; Grid DP 7; Two-string DP 6; Palindrome DP: expand or shrink 3; Partition DP: choose the last piece 2; State machine DP 2; Weighted interval scheduling 1; Interval DP: choose the last action 2; Game DP (minimax) 2; Tree DP: take or skip a node 1; Bitmask DP 1; Probability DP 1; Digit DP 1
- **Graphs:** Flood fill 6; Graph DFS with a visited set 4; Multi-source BFS 4; Two-colouring 1; Topological sort 5; Union-Find 6; Weighted shortest path 5; BFS for fewest steps 7; BFS with extra state 4; Minimum spanning tree 1; Euler path 1; Bridges (low-link) 1
- **Trees:** Traversal with a stack 1; Level-order BFS 5; Compare or mirror trees 3; Postorder: return a value up 7; Pass state down the path 3; BST: use the sorted order 5; Lowest common ancestor 3; Build, flatten or serialise a tree 5; Column order with coordinates 2; Tree as a graph 1; Rerooting 1; Binary lifting 1
- **Heaps:** Top K with a size-K heap 4; Always take the best available 6; K-way merge 4; Two heaps for the median 1; Heap design with lazy deletion 2; Sweep line with a heap 1
- **Tries:** Trie: insert and walk 4; Trie with grid search 1; Bitwise trie 1
- **Segment Tree:** Point update, range query 2; Range update (lazy propagation) 1
- **Greedy:** Track the best so far 3; Furthest reach 2; Running balance 2; Group by count or last position 2; Sort, then take greedily 2; Two passes, left then right 1
- **Intervals:** Sort by start, merge overlaps 4; Sort by end, keep the most 1; Sweep line: count what is active 3
- **Binary Search:** First position that is true 8; Find the ordered half 4; Search on the answer 4; Search a sorted matrix 2; Partition two sorted arrays 1
- **Sliding Window & Two Pointers:** Read and write pointers 5; Two pointers from both ends 6; K-sum: sort and fix one 3; Fixed-size window 3; Longest or shortest valid window 9; Count valid windows 2; Monotonic deque 3
- **Stack & Queue:** Match pairs 3; Stack of unfinished work 5; Evaluate expressions 3; Monotonic stack: next greater 5; Design with stacks and queues 5; Monotonic stack: drop to improve 2; Monotonic stack: span of each minimum 3
- **Linked List:** Dummy head: merge and build 2; Reverse links 3; Fast and slow pointers 7; Rewire extra pointers 2; Hash map plus linked list 3
- **Arrays & Hashing:** Remember what you have seen 4; Same signature, same group 2; Prefix and suffix totals 2; Prefix sum with a hash map 3; Reverse and swap in place 2; Matrix walks and in-place edits 4; Boyer-Moore voting 2; Sort with a custom key 1; Use the index as a hash 1; Combine structures for O(1) 5
- **Strings:** Scan and rebuild 5; Parse and format to exact rules 4; Substring matching: KMP and hashing 3
- **Bit & Math:** XOR cancels pairs 2; Read and set single bits 6; Digit by digit 4; Primes and divisors 1; Slopes in a hash map 1

Nine further patterns appear only on "Not in plan" questions and have no row in the Patterns sheet: Bucket sort, Count degrees, Greedy colouring, Work backwards, Reservoir sampling, Skip list, Sparse table, Walk two sequences together, Queue simulation.

## Links and tags

- Every planned question has a hyperlink on its Problem cell: 349 LeetCode, 1 GeeksforGeeks (0/1 Knapsack).
- All Problems: 731 LeetCode, 14 GeeksforGeeks, 4 Hello Interview, 2 CSES, 1 TutorialsPoint, 1 InterviewBit.
- No column for importance, frequency or company. The four sets are the priority system.
- Notes are filled on 119 of 350 rows and contain: 12 "Pairs with LC ..." relations, 14 "LeetCode Premium" flags, and company mentions (Amazon 10, Uber 5, Google 2, Flipkart 1, Microsoft 1).

## Parsing rules for the importer

1. Row 1 is a title; the header is row 2.
2. A row with only column A set to Basics, Core, Depth or Optional is a set heading, not a question.
3. LC numbers are stored as text. One planned row and 23 All Problems rows have "-"; use the URL as the identifier.
4. Patterns have no IDs; key them by (topic, pattern text).
5. Links are real hyperlinks, not cell text.
6. One All Problems title is a note: `Connect the Dots (closest match: LC 1559 Detect Cycles in 2D Grid)`.
7. No duplicates; topic sheets and All Problems agree on all 350 planned rows.
8. British spellings ("colouring", "serialise").

## Also on the machine

- `~/Desktop/Prep/dsa_patterns.todo`: a 526-line pattern checklist (143 items, none ticked) with P1/P2/P3 priorities and a mark for "asked at top startups". Its header names another person, so it is used only as one input for ranking pattern frequency.
- Tools present: Node 22.23.4, npm 10.9.9, Python 3.14.7, git 2.50.1, Apple clang 21, Claude Code CLI 2.1.352.
