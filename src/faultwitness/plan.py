"""Closed specification, single-line patches and static assertion locations."""

import ast
import codecs
import difflib
import io
import re
import textwrap
import tokenize

from .storage import decode, relative, require


def fields(obj, names):
    require(isinstance(obj, dict) and set(obj) == set(names.split()), f"expected fields: {names}")


def sequence(value):
    require(type(value) is list and value, "expected a non-empty list")
    return value


def line(value):
    require(
        isinstance(value, str) and value.strip() and value.splitlines() == [value],
        "expected one non-empty line",
    )


def key(value, used):
    require(
        isinstance(value, str)
        and re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_-]{0,47}", value)
        and value.casefold() not in used,
        "invalid or duplicate id/label",
    )
    used.add(value.casefold())


def test_path(check):
    return check["test"].rsplit(".", 2)[0].replace(".", "/") + ".py"


def test_file(path):
    parts = path.casefold().split("/")
    return (
        any(p in ("test", "tests") for p in parts)
        or parts[-1].startswith("test")
        or parts[-1].endswith(("_test.py", "_tests.py"))
        or parts[-1] == "conftest.py"
    )


def parse(raw):
    data = decode(raw)
    fields(data, "schema timeout files cases")
    require(type(data["schema"]) is int and data["schema"] == 1, "expected schema 1")
    require(
        type(data["timeout"]) in (int, float) and 0 < data["timeout"] <= 600,
        "timeout must be in (0, 600] seconds",
    )
    files = sequence(data["files"])
    paths = set()
    for path in files:
        require(
            relative(path).endswith(".py")
            and path.casefold() not in paths
            and all(part.isidentifier() for part in path[:-3].split("/")),
            "expected unique Python module paths",
        )
        paths.add(path.casefold())
    require("tests/__init__.py" in files, "include tests/__init__.py")
    ids = set()
    for case in sequence(data["cases"]):
        fields(case, "id requirement file before after reach checks")
        key(case["id"], ids)
        line(case["requirement"])
        require(case["requirement"].isprintable(), "use printable requirement text")
        line(case["before"])
        line(case["after"])
        require(case["file"] in files and not test_file(case["file"]), "invalid source target")
        require(case["reach"] == "line", "only line reach is supported")
        labels = set()
        for check in sequence(case["checks"]):
            fields(check, "label command test assertion")
            key(check["label"], labels)
            line(check["assertion"])
            cmd = sequence(check["command"])
            require(
                cmd[:3] == ["python", "-m", "unittest"] and len(cmd) >= 4,
                "expected python -m unittest and explicit test names",
            )
            for name in [check["test"], *cmd[3:]]:
                require(
                    isinstance(name, str)
                    and name.startswith("tests.")
                    and all(p.isidentifier() for p in name.split(".")),
                    "expected tests.* dotted names",
                )
            require(
                check["test"].count(".") >= 3 and test_path(check) in files,
                "expected a target method in the file list",
            )
    return data


def physical_lines(source):
    # str.splitlines() counts form feeds and other Unicode separators that
    # CPython ignores in comments. Tracebacks use physical Python line numbers.
    return io.StringIO(source, newline="").readlines()


def check_encoding(source):
    # Import machinery honors encoding cookies. Parsing a decoded string alone
    # would silently ignore a cookie that changes the program or its line map.
    normalized = source.replace("\r\n", "\n").replace("\r", "\n")
    encoding, _ = tokenize.detect_encoding(io.BytesIO(normalized.encode()).readline)
    if codecs.lookup(encoding).name != "utf-8":
        raise ValueError("use UTF-8 Python files without BOM or other coding declarations")


def prepare(files, case):
    path = case["file"]
    original = files[path]
    lines = physical_lines(original)
    matches = [i for i, x in enumerate(lines) if x.rstrip("\r\n") == case["before"]]
    if len(matches) != 1:
        return None, {"error": f"matched {len(matches)} lines"}
    i = matches[0]
    lines[i] = case["after"] + lines[i][len(case["before"]) :]
    changed = "".join(lines)
    hunks = difflib.unified_diff(physical_lines(original), lines, "a/" + path, "b/" + path)
    diff = "".join(
        s if s.endswith(("\n", "\r")) else s + "\n\\ No newline at end of file\n" for s in hunks
    )
    details = {"line": i + 1, "diff": diff}
    if re.match(r"[ \t]*", case["before"])[0] != re.match(r"[ \t]*", case["after"])[0]:
        return None, dict(details, error="indentation must match")
    trees = []
    for source, label in ((original, "original"), (changed, "replacement")):
        try:
            check_encoding(source)
            compile(source, path, "exec", dont_inherit=True)
            tree = ast.parse(source)
        except (SyntaxError, ValueError):
            return None, dict(details, error=f"{label} does not compile")
        # A physical line inside a continued expression is not an independent site.
        statements = [
            n
            for n in ast.walk(tree)
            if isinstance(n, ast.stmt) and n.lineno == i + 1 and n.end_lineno == i + 1
        ]
        if len(statements) != 1 or not isinstance(
            statements[0],
            (ast.Return, ast.Assign, ast.AugAssign, ast.Expr, ast.Raise, ast.AnnAssign),
        ):
            return None, dict(details, error="expected one simple statement")
        if any(
            isinstance(n, ast.ClassDef)
            and any(isinstance(m, ast.FunctionDef) and m.name.startswith("test") for m in n.body)
            for n in ast.walk(tree)
        ):
            return None, dict(details, error="source looks like a test module")
        trees.append(ast.dump(tree))
    if trees[0] == trees[1]:
        return None, dict(details, error="no syntax tree change")
    return {**files, path: changed}, details


def assertion_site(files, check):
    path = test_path(check)
    _, cls, method = check["test"].rsplit(".", 2)
    try:
        tree = ast.parse(files[path])
        call = ast.parse(textwrap.dedent(check["assertion"])).body
    except (SyntaxError, ValueError):
        return None
    if len(call) != 1 or not isinstance(call[0], ast.Expr):
        return None
    expr = call[0].value
    if not (
        isinstance(expr, ast.Call)
        and isinstance(expr.func, ast.Attribute)
        and isinstance(expr.func.value, ast.Name)
        and expr.func.value.id == "self"
        and expr.func.attr
        in {
            "assertEqual",
            "assertTrue",
            "assertFalse",
            "assertIs",
            "assertIsNone",
            "assertIn",
            "assertNotEqual",
        }
    ):
        return None
    lines = [s.rstrip("\r\n") for s in physical_lines(files[path])]
    sites = [
        stmt
        for c in tree.body
        if isinstance(c, ast.ClassDef) and c.name == cls
        for f in c.body
        if isinstance(f, ast.FunctionDef) and f.name == method
        for stmt in f.body
        if isinstance(stmt, ast.Expr)
        and stmt.lineno == stmt.end_lineno
        and lines[stmt.lineno - 1] == check["assertion"]
        and isinstance(stmt.value, ast.Call)
    ]
    if len(sites) == 1:
        node = sites[0].value
        return {
            "path": path,
            "line": node.lineno,
            "method": expr.func.attr,
            "columns": [node.col_offset, node.end_col_offset],
        }
    return None
