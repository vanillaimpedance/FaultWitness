"""Generate single byte-range edits. CPython AST columns count UTF-8 bytes."""

import ast
import difflib
import io
import itertools
import tokenize
from bisect import bisect_right

from .plan import check_encoding, physical_lines
from .project import targets
from .storage import digest, encode, require

SWAP = {
    ">": ">=",
    ">=": ">",
    "<": "<=",
    "<=": "<",
    "==": "!=",
    "!=": "==",
    "and": "or",
    "or": "and",
    "in": "not in",
    "+": "-",
    "-": "+",
}


def apply(raw, edit):
    a, b = edit["start"], edit["end"]
    require(
        digest(raw) == edit["source_hash"]
        and 0 <= a < b <= len(raw)
        and raw[a:b] == edit["before"].encode(),
        "stale mutation " + edit["id"],
    )
    return raw[:a] + edit["after"].encode() + raw[b:]


def numeric(node, annotations):
    if isinstance(node, ast.Constant):
        return type(node.value) in (float, int, complex)
    if isinstance(node, ast.Name):
        return annotations.get(node.id)
    if isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
        if node.func.id in ("len", "int", "float", "abs", "sum", "ord"):
            return True
        if node.func.id in ("str", "list", "tuple", "bytes"):
            return False
    if isinstance(node, (ast.List, ast.Tuple, ast.Dict, ast.Set, ast.JoinedStr)):
        return False
    if isinstance(node, ast.BinOp):
        sides = (numeric(node.left, annotations), numeric(node.right, annotations))
        return False if False in sides else True if True in sides else None
    return None


class Generator(ast.NodeVisitor):
    def __init__(self, path, text, snapshot):
        check_encoding(text)
        self.path, self.text, self.snapshot = path, text, snapshot
        self.raw = text.encode()
        self.hash = digest(self.raw)
        self.lines = physical_lines(text)
        self.offset = list(itertools.accumulate([len(x.encode()) for x in self.lines], initial=0))
        self.tokens = []
        for tok in tokenize.generate_tokens(io.StringIO(text).readline):
            if tok.type in (tokenize.NAME, tokenize.OP, tokenize.COMMENT):
                line, col = tok.start
                a = self.offset[line - 1] + len(self.lines[line - 1][:col].encode())
                self.tokens.append((a, a + len(tok.string.encode()), tok.string))
        self.positions = [t[0] for t in self.tokens]
        self.stack, self.edits, self.rejected = [], [], []
        self.seen, self.special, self.types = set(), {}, {}
        self.tree = ast.parse(text, path)
        self.original = ast.dump(self.tree)
        self.visit(self.tree)

    def start(self, n):
        return self.offset[n.lineno - 1] + n.col_offset

    def end(self, n):
        return self.offset[n.end_lineno - 1] + n.end_col_offset

    def tokens_between(self, a, b):
        return self.tokens[
            bisect_right(self.positions, a - 1) : bisect_right(self.positions, b - 1)
        ]

    def reject(self, a, reason):
        self.rejected.append(dict(file=self.path, start=a, reason=reason))

    def propose(self, node, op, new, bounds=None):
        a, b = bounds or (self.start(node), self.end(node))
        if (a, b, new) in self.seen:
            return self.reject(a, "duplicate edit")
        self.seen.add((a, b, new))
        old = self.raw[a:b].decode()
        if any(t.startswith("#") for _, _, t in self.tokens_between(a, b)):
            return self.reject(a, "comment inside replacement")
        changed = (self.raw[:a] + new.encode() + self.raw[b:]).decode()
        try:
            compile(changed, self.path, "exec", dont_inherit=True)
            tree = ast.dump(ast.parse(changed))
        except (ValueError, SyntaxError, RecursionError):
            return self.reject(a, "does not compile")
        key = digest(tree.encode())
        if self.original == tree or key in self.seen:
            return self.reject(a, "duplicate or unchanged AST")
        self.seen.add(key)
        line = bisect_right(self.offset, a)
        end = bisect_right(self.offset, b - 1)
        diff = difflib.unified_diff(
            self.lines, physical_lines(changed), "a/" + self.path, "b/" + self.path, n=1
        )
        self.edits.append(
            dict(
                id=digest(encode([self.path, self.hash, a, b, new]))[:20],
                file=self.path,
                function=".".join(self.stack) or "<module>",
                operator=op,
                source_hash=self.hash,
                snapshot=self.snapshot,
                start=a,
                end=b,
                line=line,
                column=a - self.offset[line - 1],
                end_line=end,
                end_column=b - self.offset[end - 1],
                before=old,
                after=new,
                lines=list(range(node.lineno, node.end_lineno + 1)),
                diff="".join(x if x.endswith("\n") else x + "\n" for x in diff),
            )
        )

    def visit_FunctionDef(self, node):
        self.stack.append(node.name)
        prev = self.types
        self.types = {}
        for arg in (*node.args.args, *node.args.kwonlyargs, *node.args.posonlyargs):
            if isinstance(arg.annotation, ast.Name):
                if arg.annotation.id in (
                    "str",
                    "bytes",
                    "list",
                    "tuple",
                    "float",
                    "int",
                    "complex",
                ):
                    self.types[arg.arg] = arg.annotation.id in ("float", "int", "complex")
        for d in (*node.args.defaults, *node.args.kw_defaults):
            if d:
                self.special[d] = "default"
                self.visit(d)
        for stmt in node.body:
            self.visit(stmt)
        self.types = prev
        self.stack.pop()

    visit_AsyncFunctionDef = visit_FunctionDef

    def visit_ClassDef(self, node):
        self.stack.append(node.name)
        for stmt in node.body:
            self.visit(stmt)
        self.stack.pop()

    def visit_Assign(self, node):
        for target in node.targets:
            if isinstance(target, ast.Name):
                self.types[target.id] = numeric(node.value, self.types)
        self.generic_visit(node)

    def visit_Constant(self, node):
        if type(node.value) is bool:
            self.propose(node, self.special.get(node, "boolean"), str(not node.value))
        elif type(node.value) in (int, float):
            for delta in (-1, 1):
                value = node.value + delta
                if value == node.value or str(value).endswith("inf"):
                    self.reject(self.start(node), "numeric precision")
                else:
                    new = str(value) if value >= 0 else f"({value})"
                    self.propose(node, self.special.get(node, "number"), new)

    def visit_BinOp(self, node):
        if isinstance(node.op, (ast.Add, ast.Sub)):
            sides = (numeric(node.left, self.types), numeric(node.right, self.types))
            if False in sides or (isinstance(node.op, ast.Add) and True not in sides):
                self.reject(self.start(node), "non-numeric or unproven addition")
            elif isinstance(node.right, ast.Constant) and node.right.value == 0:
                self.reject(self.start(node), "zero offset")
            else:
                self.gap(node, node.left, node.right, "arithmetic")
        self.generic_visit(node)

    def gap(self, node, left, right, op):
        tokens = self.tokens_between(self.end(left), self.start(right))
        for a, b, word in tokens:
            if word in SWAP:
                self.propose(node, op, SWAP[word], (a, b))
                return

    def visit_Compare(self, node):
        for kind, (left, right) in zip(
            node.ops, itertools.pairwise([node.left, *node.comparators])
        ):
            if isinstance(kind, ast.NotIn):
                for a, b, word in self.tokens_between(self.end(left), self.start(right)):
                    if word == "not":
                        self.propose(node, "membership", "", (a, b))
            elif not isinstance(kind, (ast.Is, ast.IsNot)):
                op = (
                    "membership"
                    if isinstance(kind, ast.In)
                    else "equality"
                    if isinstance(kind, (ast.Eq, ast.NotEq))
                    else "boundary"
                )
                self.gap(node, left, right, op)
        self.generic_visit(node)

    def visit_BoolOp(self, node):
        for left, right in itertools.pairwise(node.values):
            previous = len(self.edits)
            self.gap(node, left, right, "logic")
            if (
                len(self.edits) > previous
                and len(node.values) == 2
                and isinstance(left, ast.Name)
                and isinstance(right, ast.Name)
                and left.id == right.id
            ):
                self.edits[-1]["annotation"] = "SUSPECTED_EQUIVALENT"
                self.edits[-1]["hint"] = "Both operands read the same name. Check for side effects."
        self.generic_visit(node)

    def visit_UnaryOp(self, node):
        if isinstance(node.op, ast.Not):
            self.propose(node, "negation", "", (self.start(node), self.start(node) + 3))
        self.generic_visit(node)

    def visit_Return(self, node):
        value = node.value
        if value and not (isinstance(value, ast.Constant) and value.value is None):
            self.propose(value, "return", "None")
        self.generic_visit(node)

    def visit_If(self, node):
        test = node.test
        op = (
            "exception"
            if any(isinstance(n, ast.Raise) for n in node.body + node.orelse)
            else "condition"
        )
        self.propose(test, op, "not (" + self.raw[self.start(test) : self.end(test)].decode() + ")")
        self.generic_visit(node)

    def visit_Subscript(self, node):
        sub = node.slice
        slices = isinstance(sub, ast.Slice)
        for v in [sub.lower, sub.upper] if slices else [sub]:
            if not v:
                continue
            op = "slice" if slices else "index"
            if isinstance(v, ast.Constant):
                if type(v.value) is int:
                    self.special[v] = op
            elif isinstance(v, (ast.Name, ast.BinOp)) and numeric(v, self.types) is not False:
                text = self.raw[self.start(v) : self.end(v)].decode()
                for sign in "+-":
                    self.propose(v, op, f"({text}) {sign} 1")
        self.generic_visit(node)


def generate(sources, snapshot, test_paths=()):
    edits, skipped = [], []
    for path in sorted(targets(sources, test_paths)):
        try:
            result = Generator(path, sources[path], snapshot)
        except (SyntaxError, ValueError, tokenize.TokenError, RecursionError) as exc:
            skipped.append(dict(file=path, start=0, reason="source: " + type(exc).__name__))
            continue
        edits.extend(result.edits)
        skipped.extend(result.rejected)
    return edits, skipped
