"""Pattern tiers and must-do picks.

Tiers are a reasoned judgement, not measured frequency (see brainstorming/03). They are only the
starting point: the app lets you move a pattern between tiers.

Each entry: (topic, pattern, [basics], hard-or-None). Questions are LeetCode numbers, except KNAP
(0/1 Knapsack, which is not on LeetCode). List order is study order.
"""
KNAP = "0/1 Knapsack"
AH, SW, BS, SQ, LL, TR, HP = ("Arrays & Hashing", "Sliding Window & Two Pointers", "Binary Search",
                              "Stack & Queue", "Linked List", "Trees", "Heaps")
IV, BT, GR, DP, TI = "Intervals", "Backtracking", "Graphs", "Dynamic Programming", "Tries"
GD, ST, BM, RC, DC, SG = "Greedy", "Strings", "Bit & Math", "Recursion", "Divide & Conquer", "Segment Tree"

TIER_A = [
    (AH, "Remember what you have seen", [1, 128], 36),
    (AH, "Prefix sum with a hash map", [560, 525], 523),
    (SW, "Two pointers from both ends", [125, 11], 42),
    (SW, "K-sum: sort and fix one", [15, 16], 18),
    (SW, "Longest or shortest valid window", [3, 209], 76),
    (BS, "First position that is true", [704, 34], 981),
    (BS, "Find the ordered half", [153, 33], 162),
    (BS, "Search on the answer", [875, 1011], 410),
    (SQ, "Match pairs", [20, 1249], 32),
    (SQ, "Stack of unfinished work", [735, 394], 1209),
    (SQ, "Monotonic stack: next greater", [739, 503], 1944),
    (SQ, "Monotonic stack: span of each minimum", [907], 84),
    (SQ, "Design with stacks and queues", [155, 232], 895),
    (LL, "Reverse links", [206, 92], 25),
    (LL, "Fast and slow pointers", [141, 19], 287),
    (LL, "Hash map plus linked list", [146], 460),
    (TR, "Postorder: return a value up", [104, 543], 124),
    (TR, "Level-order BFS", [102, 199], 103),
    (TR, "Pass state down the path", [1448, 113], 437),
    (TR, "BST: use the sorted order", [98, 230], 173),
    (TR, "Lowest common ancestor", [236, 235], None),
    (TR, "Build, flatten or serialise a tree", [108, 105], 297),
    (HP, "Top K with a size-K heap", [215, 347], 973),
    (HP, "Always take the best available", [621, 767], 871),
    (HP, "K-way merge", [373, 378], 23),
    (DP, "Linear DP: decide the last step", [70, 198], 91),
    (DP, "Kadane: best ending here", [53, 152], 918),
    (DP, "0/1 knapsack: each item once", [KNAP, 416], 494),
    (DP, "Unbounded knapsack: reuse items", [322, 518], 377),
    (DP, "Grid DP", [62, 64], 329),
    (DP, "Two-string DP", [1143, 72], 115),
    (DP, "LIS: best chain ending here", [300, 1048], 354),
    (IV, "Sort by start, merge overlaps", [56, 57], 729),
    (IV, "Sweep line: count what is active", [253, 1094], 2402),
    (BT, "Subsets: take or skip", [78, 90], None),
    (BT, "Combinations: move forward only", [17, 39], 40),
    (BT, "Fill slots, prune invalid choices", [22], 51),
    (BT, "Cut a string into pieces", [131, 93], 140),
    (GR, "Flood fill", [200, 695], 827),
    (GR, "Multi-source BFS", [994, 542], 317),
    (GR, "BFS for fewest steps", [1091, 752], 127),
    (GR, "Topological sort", [207, 210], 269),
    (GR, "Union-Find", [547, 684], 305),
    (GR, "Weighted shortest path", [743, 787], 778),
    (TI, "Trie: insert and walk", [208, 211], 1268),
]

TIER_B = [
    (AH, "Same signature, same group", [49]), (AH, "Prefix and suffix totals", [238]),
    (AH, "Matrix walks and in-place edits", [54]), (AH, "Reverse and swap in place", [31]),
    (AH, "Combine structures for O(1)", [380]), (AH, "Sort with a custom key", [179]),
    (SW, "Read and write pointers", [75]), (SW, "Fixed-size window", [438]),
    (SW, "Monotonic deque", [239]), (SW, "Count valid windows", [713]),
    (BS, "Search a sorted matrix", [74]), (SQ, "Evaluate expressions", [227]),
    (SQ, "Monotonic stack: drop to improve", [402]), (LL, "Dummy head: merge and build", [2]),
    (LL, "Rewire extra pointers", [138]), (TR, "Traversal with a stack", [94]),
    (TR, "Compare or mirror trees", [101]), (TR, "Column order with coordinates", [987]),
    (HP, "Two heaps for the median", [295]), (HP, "Heap design with lazy deletion", [355]),
    (IV, "Sort by end, keep the most", [435]), (GD, "Track the best so far", [121]),
    (GD, "Furthest reach", [55]), (GD, "Running balance", [134]),
    (GD, "Group by count or last position", [763]), (GD, "Sort, then take greedily", [1353]),
    (RC, "Recurse on a smaller copy", [50]), (DC, "Merge sort", [912]),
    (BT, "Permutations: used set", [46]), (BT, "Grid path with undo", [79]),
    (GR, "Graph DFS with a visited set", [133]), (GR, "Two-colouring", [785]),
    (TI, "Trie with grid search", [212]), (DP, "Partition DP: choose the last piece", [139]),
    (DP, "Palindrome DP: expand or shrink", [5]), (DP, "State machine DP", [309]),
    (DP, "Tree DP: take or skip a node", [337]), (ST, "Scan and rebuild", [151]),
    (ST, "Parse and format to exact rules", [8]), (BM, "XOR cancels pairs", [136]),
]
