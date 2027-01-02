"""One project-wide coverage pass followed by standard mutation trials."""

import ast
import sys
from collections import defaultdict
from pathlib import Path

from .evidence import capture, run_project
from .generate import make_check, mutations, test_names, trace_check
from .plan import check_encoding, parse, test_file
from .storage import encode, fresh, inside, location, require, write_new

EXCLUDED = {"__pycache__", "build", "dist", "venv", "env", "node_modules", "site-packages"}


def modules(root, directory):
    for entry in sorted(directory.iterdir()):
        if entry.name.startswith(".") or entry.name.casefold() in EXCLUDED:
            continue
        path = entry.relative_to(root).as_posix()
        if entry.name.isidentifier() and entry.is_dir():
            child = inside(root, path, directory=True)
            if not (child / "pyvenv.cfg").exists():
                yield from modules(root, child)
        elif entry.suffix == ".py" and entry.stem.isidentifier():
            inside(root, path)
            yield path


def functions(tree, prefix=""):
    for node in tree.body:
        if isinstance(node, ast.ClassDef):
            yield from functions(node, prefix + node.name + ".")
        elif isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            yield prefix + node.name, node


def scan(project, output):
    root, out = location(project), location(output, new=True)
    require(not out.resolve().is_relative_to(root.resolve()), "output must be outside project")
    require(not out.exists(), "choose a new scan directory")
    paths = list(modules(root, root))
    require("tests/__init__.py" in paths, "include tests/__init__.py")
    require(len({p.casefold() for p in paths}) == len(paths), "ambiguous module paths")
    files = capture(root, paths)
    names = []
    sources = []
    for path, source in files.items():
        check_encoding(source)
        if path.startswith("tests/") and Path(path).name.startswith("test"):
            names.extend(test_names(path[:-3].replace("/", "."), source))
        elif not test_file(path):
            sources.append(path)
    require(names and len(set(names)) == len(names), "expected unique tests in tests/**/test*.py")
    skipped = []
    checks = []
    for index, name in enumerate(names, 1):
        try:
            checks.append(make_check(root, name, index, files=files))
        except ValueError as exc:
            skipped.append(str(exc))
    require(checks, "no supported tests\n" + "\n".join(skipped))

    candidates = []
    for index, path in enumerate(sources, 1):
        for name, node in functions(ast.parse(files[path], filename=path)):
            candidates.extend(
                mutations(files, path, node, f"{path} / {name}", [], skipped, f"M{index}")
            )
    require(candidates, "no eligible mutations\n" + "\n".join(skipped))
    fresh(out)
    print(f"Tracing tests: {len(checks)}. Source modules: {len(sources)}.", flush=True)
    by_line = defaultdict(list)
    failed = {}
    timeout = 5
    for check in checks:
        reached, error = trace_check(files, sources, check, timeout)
        if error:
            failed[check["test"]] = error
            continue
        for key in reached:
            by_line[key].append(check)

    cases = []
    uncovered = []
    for case, number in candidates:
        selected = by_line.get((case["file"], number))
        if selected:
            case["checks"] = selected
            cases.append(case)
        else:
            uncovered.append(case)
    coverage = {
        "sources": sources,
        "traced": [c["test"] for c in checks],
        "lines": [
            {"file": p, "line": n, "tests": [c["test"] for c in group]}
            for (p, n), group in sorted(by_line.items())
        ],
        "uncovered": uncovered,
        "failed": failed,
        "skipped": skipped,
    }
    write_new(out / "coverage.json", encode(coverage))
    for reason in skipped:
        print(f"Skipped {reason}", file=sys.stderr)
    for name, error in failed.items():
        print(f"{name}: {error}", file=sys.stderr)
    count = sum(len(c["checks"]) for c in cases)
    print(
        f"{len(cases)} covered mutations, {len(uncovered)} uncovered, {count} checks. See {output}/coverage.json",
        flush=True,
    )
    require(cases, "no covered mutations")
    raw = encode({"schema": 1, "timeout": timeout, "files": paths, "cases": cases})
    parse(raw)
    write_new(out / "plan.json", raw)
    report = run_project(
        project, "plan.json", f"{output}/evidence", scan_inputs=(files, raw.decode())
    )
    print(f"Verified {output}/evidence/report.md")
    if failed or uncovered or len(checks) != len(names):
        print("Incomplete scan: review coverage.json", file=sys.stderr)
        return dict(report, exit=2)
    return report
