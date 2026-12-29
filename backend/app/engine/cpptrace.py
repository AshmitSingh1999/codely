"""Reads C++ with a real parser: adds a recorder call before every statement, finds the entry point, and makes empty starters.

Nothing is ever inserted on a new line, so line numbers in messages and steps are the ones in the editor."""

import re

import tree_sitter_cpp
from tree_sitter import Language, Parser

_PARSER = Parser(Language(tree_sitter_cpp.language()))
CLASSES = ("class_specifier", "struct_specifier")
NAMES = ("identifier", "field_identifier")


def parse(code):
    return _PARSER.parse(code.encode()).root_node


def txt(n):
    return n.text.decode()


def walk(n):
    yield n
    for c in n.named_children:
        yield from walk(c)


def leaf(n):
    """The names a declarator introduces."""
    if n is None:
        return []
    if n.type in NAMES:
        return [txt(n)]
    if n.type == "structured_binding_declarator":
        return [txt(c) for c in n.named_children if c.type == "identifier"]
    inner = n.child_by_field_name("declarator")
    if inner:
        return leaf(inner)
    return (
        leaf(n.named_children[0])
        if n.type in ("reference_declarator", "parenthesized_declarator") and n.named_children
        else []
    )


def func(n):
    """The function_declarator inside pointers and references, or None."""
    while n is not None and n.type != "function_declarator":
        n = n.child_by_field_name("declarator") or (
            n.named_children[-1] if n.type == "reference_declarator" and n.named_children else None
        )
    return n


def params(fd):
    ps = fd.child_by_field_name("parameters") if fd else None
    return [x for p in (ps.named_children if ps else []) for x in leaf(p.child_by_field_name("declarator"))]


def fixed(n):
    """const and constexpr values only add noise to the picture."""
    return any(c.type == "type_qualifier" and txt(c) in ("const", "constexpr") for c in n.children)


TOKEN = re.compile(
    r"""//[^\n]*|/\*.*?\*/|"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*'|[A-Za-z_]\w*|(?m:^[ \t]*\#(?:\\\n|[^\n])*)""", re.S
)


def expand(code):
    """Writes out macros that hide a loop or a condition, such as rep(i, n), so that the parser sees them. Lines stay where they are."""
    macros = {}
    for m in re.finditer(r"^[ \t]*#[ \t]*define[ \t]+(\w+)(\(([^)]*)\))?((?:\\\n|[^\n])*)", code, re.M):
        macros[m[1]] = (
            [p.strip() for p in m[3].split(",")] if m[2] else None,
            re.sub(r"\\\n", " ", m[4]).split("//")[0].strip(),
        )
    flow = {k for k, (_, b) in macros.items() if re.search(r"\b(for|if|while|else|do|switch)\b", b)}
    while more := {k for k, (_, b) in macros.items() if k not in flow and words(b) & flow}:
        flow |= more
    flow = {k for k in flow if "#" not in macros[k][1] and "..." not in (macros[k][0] or [])}
    for _ in range(8 if flow else 0):
        out, i, hit = [], 0, False
        for m in TOKEN.finditer(code):
            if m.start() < i or m[0] not in flow:
                continue
            ps, body = macros[m[0]]
            end, args = m.end(), []
            if ps is not None:
                k = end + len(code[end:]) - len(code[end:].lstrip())
                if code[k : k + 1] != "(":
                    continue
                depth, at = 0, k + 1
                for j in range(k, len(code)):
                    if code[j] in "([{":
                        depth += 1
                    elif code[j] in ")]}":
                        depth -= 1
                    if depth == 0 or depth == 1 and code[j] == ",":
                        args.append(code[at:j])
                        at = j + 1
                    if depth == 0:
                        end = j + 1
                        break
                if depth or len(args) != len(ps):
                    continue
                put = {p: " ".join(a.split()) for p, a in zip(ps, args)}
                body = re.sub(r"[A-Za-z_]\w*", lambda w, put=put: put.get(w[0], w[0]), body)
            out += [code[i : m.start()], body, "\n" * code.count("\n", m.start(), end)]
            i, hit = end, True
        code = "".join(out) + code[i:]
        if not hit or len(code) > 200_000:
            break
    return code


def late(d):
    """How to show an array whose size is an expression, or None for anything else."""
    sizes = []
    while d is not None and d.type == "init_declarator":
        d = d.child_by_field_name("declarator")
    while d is not None and d.type == "array_declarator":
        sizes.append(d.child_by_field_name("size"))
        d = d.child_by_field_name("declarator")
    if not sizes or d is None or d.type != "identifier" or all(s is None or s.type == "number_literal" for s in sizes):
        return None
    x = txt(d)
    return (
        ""
        if len(sizes) > 2
        else f"hz::arr(&{x}[0],sizeof {x}/sizeof {x}[0])"
        if len(sizes) == 1
        else f"hz::grid(&{x}[0][0],sizeof {x}/sizeof {x}[0],sizeof {x}[0]/sizeof {x}[0][0])"
    )


class Recorder:
    def __init__(self, code):
        self.src, self.ins = code.encode(), []
        self.root = parse(code)

    def put(self, at, text):
        self.ins.append((at, len(self.ins), text))

    def step(self, at, line, scope):
        names = [n for n in scope if scope[n]]
        args = "".join("," + scope[n] for n in names)
        self.put(at, f'hz::step({line},"{",".join(names)}"{args});')

    def cond(self, n, line, scope):
        names = [x for x in scope if scope[x]]
        self.put(n.start_byte, f'(hz::step({line},"{",".join(names)}"{"".join("," + scope[x] for x in names)}),(')
        self.put(n.end_byte, "))")

    # ---- declarations ----
    def top(self, n, scope):
        """File, namespace or class level."""
        for c in n.named_children:
            if (
                c.type == "declaration"
                and not fixed(c)
                and not any(func(d) for d in c.children_by_field_name("declarator"))
            ):
                for d in c.children_by_field_name("declarator"):
                    scope.update({x: x for x in leaf(d)})
            elif c.type in CLASSES:
                self.klass(c, scope)
            elif c.type == "function_definition":
                self.function(c, scope, {})
            elif c.type in ("namespace_definition", "declaration_list", "template_declaration", "field_declaration"):
                self.top(
                    c, dict(scope) if c.type == "namespace_definition" and c.child_by_field_name("name") else scope
                )

    def klass(self, c, scope):
        body = c.child_by_field_name("body")
        name = c.child_by_field_name("name")
        if not body or not name:
            return
        fields = [
            x
            for f in body.named_children
            if f.type == "field_declaration" and not fixed(f)
            for d in f.children_by_field_name("declarator")
            if not func(d)
            for x in leaf(d)
        ]
        mine = {f: f"this->{f}" for f in fields}
        for f in body.named_children:
            if f.type == "function_definition":
                static = any(x.type == "storage_class_specifier" and txt(x) == "static" for x in f.children)
                self.function(f, scope, {} if static else mine)
            elif f.type in CLASSES:
                self.klass(f, scope)
            elif f.type == "field_declaration" and (t := f.child_by_field_name("type")) and t.type in CLASSES:
                self.klass(t, scope)
        calls = "".join(f'hz_w("{f}",this->{f});' for f in fields)
        self.put(
            body.end_byte - 1,
            f' public: static const char* hz_name(){{return "{txt(name)}";}} template<class HZW> void hz_fields(HZW&& hz_w) const {{{calls}}} ',
        )

    def function(self, n, scope, fields):
        fd, body = func(n.child_by_field_name("declarator")), n.child_by_field_name("body")
        if not fd or not body or not body.named_children or fixed(n):
            return
        name = txt(fd.child_by_field_name("declarator"))
        if name.startswith("operator") or fd.child_by_field_name("declarator").type == "destructor_name":
            return
        t = n.child_by_field_name("type")
        ret = None
        if t:
            d = n.child_by_field_name("declarator")
            stars = "*" * len([x for x in walk(d) if x.type == "pointer_declarator" and x.start_byte < fd.start_byte])
            ret = None if t.type == "placeholder_type_specifier" or d.type == "reference_declarator" else txt(t) + stars
        self.body(body, {**scope, **fields, **{p: p for p in params(fd)}}, name, ret)

    def body(self, body, scope, name, ret):
        self.put(body.start_byte + 1, f'hz::Frame hz_frame("{name}");')
        scope = self.block(body, scope, ret)
        last = next((c for c in reversed(body.named_children) if c.type != "comment"), None)
        if last is not None and last.type not in ("return_statement", "throw_statement"):
            end = body.end_byte - 1
            self.step(end, body.end_point[0] + 1, scope)
            if ret and ret != "void":
                self.put(end, "hz::no_return();")

    # ---- statements ----
    def block(self, n, scope, ret):
        scope = dict(scope)
        for c in n.named_children:
            self.stmt(c, scope, ret)
        return scope

    def sub(self, n, scope, ret):
        """A branch or loop body, which may lack braces."""
        if n is None:
            return
        if n.type == "compound_statement":
            self.block(n, scope, ret)
            return
        self.put(n.start_byte, "{")
        self.stmt(n, dict(scope), ret)
        self.put(n.end_byte, "}")

    def declare(self, n, scope):
        for d in n.children_by_field_name("declarator"):
            if not func(d) or d.type == "init_declarator":
                how = late(d)
                scope.update({x: x if how is None else how for x in leaf(d)})

    def stmt(self, n, scope, ret):
        k, line, at = n.type, n.start_point[0] + 1, n.start_byte
        if (
            k
            in (
                "comment",
                "using_declaration",
                "type_definition",
                "alias_declaration",
                "static_assert_declaration",
                *CLASSES,
            )
            or txt(n) == ";"
        ):
            return
        if k == "compound_statement":
            self.block(n, scope, ret)
        elif k == "declaration":
            self.step(at, line, scope)
            self.lambdas(n, scope)
            self.declare(n, scope)
        elif k == "if_statement":
            self.step(at, line, scope)
            inner = dict(scope)
            c = n.child_by_field_name("condition")
            self.lambdas(c, scope)
            for d in walk(c):
                if d.type == "declaration":
                    self.declare(d, inner)
            self.sub(n.child_by_field_name("consequence"), inner, ret)
            alt = n.child_by_field_name("alternative")
            if alt:
                self.sub(alt.named_children[-1], inner, ret)
        elif k == "for_statement":
            inner = dict(scope)
            init, c = n.child_by_field_name("initializer"), n.child_by_field_name("condition")
            if init is not None:
                self.lambdas(init, scope)
                self.declare(init, inner)
            if c is not None and c.type != "declaration":
                self.cond(c, line, inner)
            else:
                self.step(at, line, scope)
            self.sub(n.child_by_field_name("body"), inner, ret)
        elif k == "for_range_loop":
            self.step(at, line, scope)
            inner = {**scope, **{x: x for x in leaf(n.child_by_field_name("declarator"))}}
            self.sub(n.child_by_field_name("body"), inner, ret)
        elif k == "while_statement":
            c = n.child_by_field_name("condition")
            v = c.child_by_field_name("value")
            inner = dict(scope)
            if v is None or v.type == "declaration" or c.child_by_field_name("initializer"):
                self.step(at, line, scope)
                for d in walk(c):
                    if d.type == "declaration":
                        self.declare(d, inner)
            else:
                self.cond(v, line, scope)
            self.sub(n.child_by_field_name("body"), inner, ret)
        elif k == "do_statement":
            self.sub(n.child_by_field_name("body"), scope, ret)
            c = n.child_by_field_name("condition")
            if c is not None and c.named_children:
                self.cond(c.named_children[0], c.start_point[0] + 1, scope)
        elif k == "switch_statement":
            self.step(at, line, scope)
            for case in n.child_by_field_name("body").named_children:
                if case.type == "case_statement":
                    inner, label = dict(scope), case.child_by_field_name("value")
                    for c in case.named_children:
                        if label is None or c.start_byte > label.start_byte:
                            self.stmt(c, inner, ret)
        elif k == "try_statement":
            self.block(n.child_by_field_name("body"), scope, ret)
            for c in n.named_children:
                if c.type == "catch_clause":
                    self.block(c.child_by_field_name("body"), scope, ret)
        elif k == "return_statement":
            self.step(at, line, scope)
            self.lambdas(n, scope)
            v = next((c for c in n.named_children if c.type != "comment"), None)
            if ret and ret != "void" and v is not None and v.type != "comma_expression":
                names = [x for x in scope if scope[x] and not scope[x].startswith("hz::")]
                move = "unique_ptr" in ret and v.type == "identifier"
                self.put(v.start_byte, f"hz::ret<{ret}>(" + "std::move(" * move)
                self.put(
                    v.end_byte,
                    ")" * move
                    + f',{line},[&]{{return hz::vars("{",".join(names)}"{"".join("," + scope[x] for x in names)});}})',
                )
        elif k in ("expression_statement", "break_statement", "continue_statement", "throw_statement"):
            self.step(at, line, scope)
            self.lambdas(n, scope)

    def lambdas(self, n, scope):
        """Record inside lambdas too, except one-line comparators."""
        for x in n.named_children if n is not None else []:
            if x.type != "lambda_expression":
                self.lambdas(x, scope)
                continue
            body = x.child_by_field_name("body")
            real = [c for c in body.named_children if c.type != "comment"] if body else []
            if not real or len(real) == 1 and real[0].type == "return_statement":
                continue
            cap = x.child_by_field_name("captures")
            names, made = [], {}
            for c in cap.named_children:
                t = txt(c)
                name = t.split("=")[0].strip("&* .")
                if "=" in t and c.type != "lambda_default_capture":
                    made[name] = name
                else:
                    names.append(name)
            everything = any(c.type == "lambda_default_capture" for c in walk(cap))
            this = everything or "this" in txt(cap)
            seen = {
                k: v
                for k, v in scope.items()
                if (v.startswith("this->") and this)
                or (not v.startswith(("this->", "hz::")) and (everything or k in names))
            } | made
            d = x.child_by_field_name("declarator")
            tail = next((c for c in walk(d) if c.type == "trailing_return_type"), None) if d else None
            p = x.parent
            name = (
                (leaf(p.child_by_field_name("declarator")) or ["lambda"])[0]
                if p.type == "init_declarator"
                else "lambda"
            )
            self.body(body, {**seen, **{q: q for q in params(d)}}, name, txt(tail)[2:].strip() if tail else None)

    def result(self):
        self.top(self.root, {})
        out, at = [], 0
        for pos, _, text in sorted(self.ins):
            out += [self.src[at:pos], text.encode()]
            at = pos
        return b"".join([*out, self.src[at:]]).decode()


def record(code):
    return Recorder(expand(code)).result()


def pointers(code):
    """{"nums": ["i"], "dp": [["i","j"]]}: which index variables point into which array, read from the code itself."""
    out = {}

    def add(name, hint):
        if hint and hint not in out.setdefault(name, []) and len(out[name]) < 6:
            out[name].append(hint)

    def index(n):
        k = n.child_by_field_name("indices")
        k = k.named_children[0] if k is not None and k.named_children else None
        return txt(k) if k is not None and k.type == "identifier" else None

    for n in walk(parse(expand(code))):
        if n.type == "subscript_expression":
            a = n.child_by_field_name("argument")
            if a.type == "identifier":
                add(txt(a), index(n))
            elif (
                a.type == "subscript_expression"
                and a.child_by_field_name("argument").type == "identifier"
                and index(a)
                and index(n)
            ):
                add(txt(a.child_by_field_name("argument")), [index(a), index(n)])
    return out


def _classes(root):
    return [
        c
        for c in root.named_children
        if c.type in CLASSES and c.child_by_field_name("body") and c.child_by_field_name("name")
    ]


def _methods(c):
    """(name, node, is it public) for each method written in the class."""
    public = c.type == "struct_specifier"
    for f in c.child_by_field_name("body").named_children:
        if f.type == "access_specifier":
            public = txt(f).startswith("public")
        elif f.type == "function_definition" and func(f.child_by_field_name("declarator")):
            yield txt(func(f.child_by_field_name("declarator")).child_by_field_name("declarator")), f, public


def entry(code):
    """The method a site would call: the last public one of Solution that nothing else in the code calls."""
    root = parse(code)
    called = {txt(n.child_by_field_name("function")) for n in walk(root) if n.type == "call_expression"}
    for c in _classes(root):
        if txt(c.child_by_field_name("name")) == "Solution":
            names = [m for m, _, public in _methods(c) if public and m != "Solution"]
            return next((m for m in reversed(names) if m not in called), names[-1] if names else None)
    return None


def _head(f):
    body, init = (
        f.child_by_field_name("body"),
        next((c for c in f.named_children if c.type == "field_initializer_list"), None),
    )
    return f.text[: (init or body).start_byte - f.start_byte].decode().strip()


def starter(code, used):
    """The same classes and signatures with empty bodies. `used`: the names the tests call; classes that only hold data stay whole."""
    out = []
    for c in _classes(parse(code)):
        name = txt(c.child_by_field_name("name"))
        if name not in used:
            continue
        ms = [(m, f) for m, f, _ in _methods(c) if m in used]
        if all(m == name for m, _ in ms):
            out.append(txt(c) + ";")
            continue
        out.append(
            f"class {name} {{\npublic:\n" + "\n\n".join(f"    {_head(f)} {{\n        \n    }}" for _, f in ms) + "\n};"
        )
    return "\n\n".join(out) + "\n"


def words(text):
    return set(re.findall(r"[A-Za-z_]\w*", text or ""))
