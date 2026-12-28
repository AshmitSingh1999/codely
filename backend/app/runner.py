"""Child process: runs one stored solution on JSON inputs. Launched by tracer.py with python -I."""
import collections, heapq, bisect, functools, itertools, json, math, random, resource, string, sys, typing  # noqa: E401,F401

FILE = "<solution>"
MAX_ITEMS = 64


class ListNode:
    def __init__(self, val=0, next=None):
        self.val, self.next = val, next


class TreeNode:
    def __init__(self, val=0, left=None, right=None):
        self.val, self.left, self.right = val, left, right


def to_list(v):
    if v is None:
        return None
    vals, pos = (v["vals"], v["pos"]) if isinstance(v, dict) else (v, -1)
    nodes = [ListNode(x) for x in vals]
    for a, b in zip(nodes, nodes[1:]):
        a.next = b
    if pos >= 0:
        nodes[-1].next = nodes[pos]
    return nodes[0] if nodes else None


def to_tree(v):
    if not v or v[0] is None:
        return None
    root, i = TreeNode(v[0]), 1
    q = collections.deque([root])
    while q and i < len(v):
        n = q.popleft()
        for side in ("left", "right"):
            if i < len(v):
                if v[i] is not None:
                    c = TreeNode(v[i])
                    setattr(n, side, c)
                    q.append(c)
                i += 1
    return root


CONV = {"list": to_list, "tree": to_tree, "lists": lambda v: [to_list(x) for x in v]}


def out(v):
    """Result -> plain JSON, in the same shape LeetCode prints."""
    if isinstance(v, ListNode):
        r, seen = [], set()
        while v and id(v) not in seen:
            seen.add(id(v))
            r.append(v.val)
            v = v.next
        return r
    if isinstance(v, TreeNode):
        r, q = [], collections.deque([v])
        while q:
            n = q.popleft()
            r.append(n.val if n else None)
            if n:
                q += [n.left, n.right]
        while r and r[-1] is None:
            r.pop()
        return r
    if isinstance(v, (list, tuple, collections.deque)):
        return [out(x) for x in v]
    if isinstance(v, (set, frozenset)):
        return sorted(out(x) for x in v)
    if isinstance(v, float) and math.isinf(v):
        return "inf" if v > 0 else "-inf"
    return v


def snap(v, ids, depth=0):
    """Variable -> JSON for the player. Nodes get stable ids so pointers can be drawn."""
    def nid(o):
        return ids.setdefault(id(o), len(ids) + 1)
    if v is None or isinstance(v, (bool, int, str)):
        return v
    if isinstance(v, float):
        return ("∞" if v > 0 else "-∞") if math.isinf(v) else round(v, 6)
    if depth > 5:
        return "…"
    go = lambda x: snap(x, ids, depth + 1)
    if isinstance(v, ListNode):
        nodes, seen = [], {}
        while v and id(v) not in seen and len(nodes) < MAX_ITEMS:
            seen[id(v)] = len(nodes)
            nodes.append([nid(v), go(v.val)])
            v = v.next
        return {"$": "link", "nodes": nodes, "cycle": seen.get(id(v)) if v else None}
    if isinstance(v, TreeNode):
        def walk(n, d):
            return None if n is None or d > 8 else [nid(n), go(n.val), walk(n.left, d + 1), walk(n.right, d + 1)]
        return {"$": "tree", "root": walk(v, 0)}
    if isinstance(v, list):
        return [go(x) for x in v[:MAX_ITEMS]]
    if isinstance(v, tuple):
        return {"$": "tuple", "v": [go(x) for x in v]}
    if isinstance(v, dict):
        return {"$": "dict", "v": [[go(k), go(x)] for k, x in list(v.items())[:MAX_ITEMS]]}
    if isinstance(v, (set, frozenset)):
        try:
            v = sorted(v)
        except TypeError:
            v = list(v)
        return {"$": "set", "v": [go(x) for x in v[:MAX_ITEMS]]}
    if isinstance(v, collections.deque):
        return {"$": "deque", "v": [go(x) for x in list(v)[:MAX_ITEMS]]}
    if hasattr(v, "__dict__") and not callable(v) and type(v).__module__ == "solution":
        return {"$": "obj", "id": nid(v), "name": type(v).__name__,
                "v": [[k, go(x)] for k, x in vars(v).items()] if depth < 2 else []}
    return None if callable(v) else str(v)[:60]


class TooLong(Exception):
    pass


def main():
    job = json.load(sys.stdin)
    resource.setrlimit(resource.RLIMIT_CPU, (job["cpu"], job["cpu"]))
    sys.setrecursionlimit(6000)
    ns = {"__name__": "solution", "ListNode": ListNode, "TreeNode": TreeNode, "collections": collections, "heapq": heapq,
          "bisect": bisect, "functools": functools, "itertools": itertools, "math": math, "random": random, "string": string}
    for mod, names in ((collections, "deque defaultdict Counter OrderedDict"), (heapq, "heappush heappop heapify heapreplace heappushpop"),
                       (bisect, "bisect_left bisect_right"), (functools, "lru_cache cache cmp_to_key"), (typing, "List Optional Dict")):
        ns.update({n: getattr(mod, n) for n in names.split()})
    ns["inf"] = math.inf
    exec(compile(job["code"], FILE, "exec"), ns)
    if job.get("driver"):
        exec(compile(job["driver"], "<driver>", "exec"), ns)
    fn, types, inplace = ns[job["entry"]], job.get("types") or [], job.get("inplace")

    def call(args):
        a = [CONV[types[i]](x) if i < len(types) and types[i] in CONV else x for i, x in enumerate(args)]
        r = fn(*a)
        return out(a[inplace] if inplace is not None else r)

    if job["mode"] == "run":
        res = [call(json.loads(json.dumps(c))) for c in job["cases"]]
        empty = [] if job.get("ret") in ("list", "tree") else None
        print(json.dumps([empty if r is None else r for r in res]))
        return

    steps, ids, cap, hold = [], {}, job["cap"], []

    def tracer(frame, event, arg):
        if frame.f_code.co_filename != FILE or frame.f_code.co_name.startswith("<"):
            return None
        if event in ("line", "return"):
            if len(steps) >= cap:
                raise TooLong
            loc = {}
            for k, v in frame.f_locals.items():
                if not k.startswith("__") and (v is None or not callable(v)) and not isinstance(v, type):
                    hold.append(v)  # keep objects alive so ids are never reused
                    loc[k] = snap(v, ids)
            d, f = 0, frame.f_back
            while f:
                d += f.f_code.co_filename == FILE
                f = f.f_back
            s = {"l": frame.f_lineno, "f": frame.f_code.co_name, "d": d, "v": loc}
            if event == "return":
                s["r"] = snap(arg, ids)
            steps.append(s)
        return tracer

    truncated, result = False, None
    sys.settrace(tracer)
    try:
        result = call(job["cases"][0])
    except TooLong:
        truncated = True
    finally:
        sys.settrace(None)
    if result is None and job.get("ret") in ("list", "tree"):
        result = []
    print(json.dumps({"steps": steps, "result": result, "truncated": truncated}))


if __name__ == "__main__":
    try:
        main()
    except Exception as e:  # reported to the parent as data
        import traceback
        line = next((f.lineno for f in reversed(traceback.extract_tb(e.__traceback__)) if f.filename == FILE), None)
        print(json.dumps({"error": f"{type(e).__name__}: {e}", "line": line}))
