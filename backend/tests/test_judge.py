"""The editor's engine: half-written, wrong and hostile code must give a clear answer, never a hang."""
import pytest

from app import cpptrace, judge

ARGS = [[2, 7, 11, 15], 9]


def cpp(body):
    return "class Solution {\npublic:\n    vector<int> twoSum(vector<int>& nums, int target) {\n" + body + "\n    }\n};"


GOOD = """        unordered_map<int, int> seen;
        for (int i = 0; i < nums.size(); i++) {
            if (seen.count(target - nums[i])) return {seen[target - nums[i]], i};
            seen[nums[i]] = i;
        }
        return {};"""


def test_cpp_is_recorded_line_by_line():
    r = judge.live("two-sum", cpp(GOOD), "cpp", ARGS)
    assert r["result"] == [0, 1] and r["steps"][-1]["r"] == [0, 1] and r["view"] == {"nums": ["i"]}
    assert [s["l"] for s in r["steps"][:4]] == [4, 5, 6, 7]
    assert r["steps"][4]["v"]["seen"] == {"$": "dict", "v": [[2, 0]]}


@pytest.mark.parametrize("body,line,why", [
    ("        int x = ;\n        return {};", 4, "expected"),
    ("        int x = 1;", 5, "without returning"),
    ("        int s = 0;\n        s += nums[7];\n        return {s};", 5, "out of range"),
    ("        return {nums.at(9)};", 4, "out of range"),
])
def test_cpp_problems_point_at_the_line(body, line, why):
    try:
        r = judge.live("two-sum", cpp(body), "cpp", ARGS)
        assert r["line"] == line and why in r["error"]
    except judge.Problem as e:
        assert e.lines[0]["line"] == line and why in str(e)


@pytest.mark.parametrize("lang,code", [("cpp", cpp("        while (true);")), ("python", "def twoSum(nums, target):\n    while True:\n        try:\n            x = 1\n        except Exception:\n            pass\n")])
def test_endless_loops_stop(lang, code):
    r = judge.live("two-sum", code, lang, ARGS)
    assert r["truncated"] and r["steps"]


@pytest.mark.parametrize("lang,code", [("cpp", cpp(GOOD)), ("python", "class Solution:\n    def twoSum(self, nums: List[int], target: int) -> List[int]:\n        print('hi')\n        seen = {}\n        for i, x in enumerate(nums):\n            if target - x in seen:\n                return [seen[target - x], i]\n            seen[x] = i\n")])
def test_correct_code_passes(lang, code):
    r = judge.test("two-sum", code, lang)
    assert r["passed"] == r["total"] == 64 and r["fail"] is None


def test_wrong_code_shows_the_first_failing_case():
    r = judge.test("two-sum", cpp("        return {0, 1};"), "cpp")
    assert 0 < r["passed"] < r["total"] and r["fail"] == {"args": [[3, 2, 4], 6], "want": [1, 2], "got": [0, 1], "ran": True, "random": False}


def test_starters_never_contain_the_solution():
    s = judge.starters("lru-cache")
    assert "def get(self, key):\n        pass" in s["python"] and "items" not in s["python"] + s["cpp"]


def test_entry_point_is_found_without_a_guide():
    code = "class Solution {\n    int go(TreeNode* r) { return r ? 1 + max(go(r->left), go(r->right)) : 0; }\npublic:\n    int maxDepth(TreeNode* root) { return go(root); }\n};"
    assert cpptrace.entry(code) == "maxDepth"
    assert judge.live("no-such-guide", code, "cpp", [[3, 9, 20, None, None, 15, 7]])["result"] == 3


def test_examples_in_every_shape():
    assert judge.examples('Input: s = "a = [1, 2]", ok = true\nOutput: "x, y"') == [(["a = [1, 2]", True], "x, y")]
    assert judge.examples('Input\n["LRUCache","get"]\n[[2],[1]]\nOutput\n[null,-1]\n\nExplanation\nInput is fine') == [([["LRUCache", "get"], [[2], [1]]], [None, -1])]
    with pytest.raises(judge.Problem):
        judge.examples("Input: nums = [1,2\nOutput: 3")


def test_a_live_run_says_what_the_right_answer_is():
    r = judge.live("two-sum", "def twoSum(nums, target):\n    return [0, 2]\n", "python", [[2, 7, 11], 9])
    assert r["want"] == [0, 1] and r["ok"] is False
    assert judge.live("two-sum", "def twoSum(nums, target):\n    return [0, 1]\n", "python", [[2, 7, 11], 9])["ok"] is True
