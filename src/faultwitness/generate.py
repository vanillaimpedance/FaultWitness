"""Draft ordinary schema-1 plans without importing project code."""

import ast
import itertools
import re
from pathlib import Path

from .evidence import capture, execute
from .plan import (
    assertion_site,
    check_encoding,
    parse,
    physical_lines,
    prepare,
    test_file,
    test_path,
)
from .storage import (
    encode,
    inside,
    location,
    manifest,
    read_text,
    relative,
    require,
    write_new,
)

SWAPS = {
    "<": "<=",
    "<=": "<",
    ">": ">=",
    ">=": ">",
    "==": "!=",
    "!=": "==",
    "and": "or",
    "or": "and",
    "+": "-",
    "-": "+",
    "True": "False",
    "False": "True",
}


def edits(node, lines):
    if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef, ast.Lambda)):
        return
    if isinstance(node, ast.Constant) and type(node.value) is bool:
        yield node.lineno, node.col_offset, str(node.value)
    if isinstance(node, ast.Compare):
        operands = [node.left, *node.comparators]
    elif isinstance(node, ast.BoolOp):
        operands = node.values
    elif isinstance(node, ast.BinOp):
        operands = [node.left, node.right]
    else:
        operands = []
    for left, right in itertools.pairwise(operands):
        if left.end_lineno != right.lineno:
            continue
        # AST columns count UTF-8 bytes. Only inspect the gap between operands.
        start = left.end_col_offset
        gap = lines[right.lineno - 1].encode()[start : right.col_offset]
        match = re.fullmatch(rb"[ \t)]*([a-z]+|[<>=!]+|[+-])[ \t(]*", gap)
        if match and match[1].decode() in SWAPS:
            yield right.lineno, start + match.start(1), match[1].decode()
    for child in ast.iter_child_nodes(node):
        yield from edits(child, lines)


def make_check(root, name, index, *, files=None):
    parts = name.split(".")
    require(
        len(parts) >= 4 and parts[0] == "tests" and all(p.isidentifier() for p in parts),
        "expected tests.module.Class.method",
    )
    check = {"label": f"test{index}", "test": name, "command": ["python", "-m", "unittest", name]}
    path = test_path(check)
    source = files[path] if files is not None else read_text(root, path)
    lines = physical_lines(source)
    matches = []
    for cls in ast.parse(source).body:
        if not isinstance(cls, ast.ClassDef) or cls.name != parts[-2]:
            continue
        for method in cls.body:
            if not isinstance(method, ast.FunctionDef) or method.name != parts[-1]:
                continue
            for stmt in method.body:
                if isinstance(stmt, ast.Expr) and stmt.lineno == stmt.end_lineno:
                    candidate = dict(check, assertion=lines[stmt.lineno - 1].rstrip("\r\n"))
                    if assertion_site({path: source}, candidate):
                        matches.append(candidate)
    require(
        len(matches) == 1,
        f"{name}: expected one supported assertion, found {len(matches)}",
    )
    return matches[0]


def discover(root):
    directory = inside(root, "tests", directory=True)
    for path in sorted(directory.glob("test*.py")):
        if not path.stem.isidentifier():
            continue
        source = read_text(root, f"tests/{path.name}")
        yield from test_names(f"tests.{path.stem}", source)


def test_names(module, source):
    for cls in ast.parse(source).body:
        if isinstance(cls, ast.ClassDef):
            for method in cls.body:
                if isinstance(method, ast.FunctionDef) and method.name.startswith("test"):
                    yield f"{module}.{cls.name}.{method.name}"


def trace_check(files, sources, check, timeout):
    name = check["test"]
    site = assertion_site(files, check)
    require(site, f"assertion changed for {name}")
    request = {
        "sources": sources,
        "line": None,
        "test": name,
        "test_file": test_path(check),
        "site": site,
        "hashes": manifest(files),
        "command": check["command"],
        "timeout": timeout,
        "flags": ["-I", "-B", "-S", "-X", "utf8"],
    }
    record = execute(Path.cwd(), request, files)
    if record["timeout"]:
        return set(), "timeout"
    if record["error"]:
        return set(), record["error"]
    receipt = record["receipt"]
    require(receipt["request"] == request, "wrong trace receipt")
    facts = receipt["result"]
    if record["exit"] or facts["errors"] or facts["failures"]:
        return set(), "baseline failed: " + record["log"].strip()[-300:]
    if not (
        facts["ran"] == 1
        and facts["started"] == facts["passed"] == [name]
        and facts["trace_intact"]
        and not facts["unsupported"]
        and not facts["skipped"]
        and facts["events"] == [["body", name], ["assert", site]]
    ):
        return set(), "skipped or inconclusive baseline"
    return {(path, number) for path, number in facts["covered"]}, None


def mutations(files, file, node, function, checks, skipped, prefix=""):
    lines = [s.rstrip("\r\n") for s in physical_lines(files[file])]
    sites = sorted({edit for stmt in node.body for edit in edits(stmt, lines)})
    for number, column, old in sites:
        before = lines[number - 1]
        raw = before.encode()
        new = SWAPS[old]
        after = (raw[:column] + new.encode() + raw[column + len(old) :]).decode()
        case = {
            "id": f"{prefix}L{number}B{column}",
            "file": file,
            "before": before,
            "after": after,
            "requirement": f"Check {function} when {old} changes to {new} on line {number}.",
            "reach": "line",
            "checks": checks,
        }
        changed, details = prepare(files, case)
        if changed is None:
            skipped.append(f"{file} line {number}: {details['error']}")
        else:
            yield case, number


def generate(project, file, function, tests, output, include=(), *, auto_tests=False):
    root = location(project)
    require(
        relative(output).endswith(".json") and "/" not in output,
        "use a new .json filename",
    )
    require(relative(file).endswith(".py") and not test_file(file), "invalid source target")
    if (root / output).exists():
        raise FileExistsError(f"output already exists: {output}")
    skipped = []
    discovering = auto_tests and not tests
    if discovering:
        tests = list(discover(root))
    require(tests, "no test candidates: specify --test or use --auto-tests with tests/test*.py")
    require(len(set(tests)) == len(tests), "duplicate test")
    checks = []
    for i, name in enumerate(tests, 1):
        try:
            checks.append(make_check(root, name, i))
        except ValueError as exc:
            if not discovering:
                raise
            skipped.append(str(exc))
    require(checks, "no supported tests\n" + "\n".join(skipped))
    paths = list(dict.fromkeys([file, "tests/__init__.py", *map(test_path, checks), *include]))
    require(all(relative(p).endswith(".py") for p in paths), "include only Python files")
    files = {p: read_text(root, p) for p in paths}
    functions = [
        n
        for n in ast.parse(files[file]).body
        if isinstance(n, (ast.FunctionDef, ast.AsyncFunctionDef)) and n.name == function
    ]
    require(len(functions) == 1, "expected one matching top-level function")
    cases = []
    numbers = {}
    for case, number in mutations(files, file, functions[0], function, checks, skipped):
        cases.append(case)
        numbers[case["id"]] = number
    require(cases, "no eligible mutations" + (f" ({skipped[0]})" if skipped else ""))
    plan = {"schema": 1, "timeout": 5, "files": paths, "cases": cases}
    if auto_tests:
        parse(encode(plan))
        for source in files.values():
            check_encoding(source)
        coverage = {}
        for check in checks:
            reached, error = trace_check(files, [file], check, plan["timeout"])
            if error:
                skipped.append(f"{check['test']}: {error}")
            coverage[check["test"]] = reached
        selected = []
        for case in cases:
            number = numbers[case["id"]]
            case["checks"] = [c for c in checks if (file, number) in coverage[c["test"]]]
            if case["checks"]:
                selected.append(case)
            else:
                skipped.append(
                    f"{case['id']}: no eligible test reached line {number} before assertion"
                )
        require(selected, "no covered mutations\n" + "\n".join(skipped))
        plan["cases"] = cases = selected
        require(capture(root, paths) == files, "project changed during test selection")
    raw = encode(plan)
    parse(raw)
    write_new(root / output, raw)
    return cases, skipped
