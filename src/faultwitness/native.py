"""Standalone trusted worker. stdin is released only after process-group assignment."""

import ast
import dis
import hashlib
import itertools
import inspect
import re
import json
import os
import sys
import time
import unittest
from collections import Counter, defaultdict
from pathlib import Path


def pathkey(name):
    absolute = os.path.abspath(name)
    # Windows can supply an 8.3 alias for TEMP or an ancestor of the scratch
    # tree. Python imports use resolved long paths in that case. Resolve the
    # same filesystem path before identifying a source, without equating
    # distinct files by basename or changing the frozen relative identity.
    if os.name == "nt":
        absolute = os.path.realpath(absolute)
    return os.path.normcase(absolute)


# This identity is independent of import spelling and absolute scratch paths.
# Both native controls and traced workers use the same source observations.
IDENTITY_FIELDS = {
    "framework", "path", "owner", "name", "callable_path", "callable", "line", "parameter",
    "occurrence",
}


def _project_relative(name, *, allow_dot=False):
    if allow_dot and name == ".":
        return name
    if (
        not isinstance(name, str) or not name or "\\" in name or name.startswith("/")
        or any(part in ("", ".", "..") for part in name.split("/"))
        or any(ord(c) < 32 or c in ':*?"<>|' for c in name)
    ):
        raise ValueError("native selectors must stay inside the project")
    return name


def native_spec(adapter, argv=None):
    """Only a small documented framework argv subset, never a command or shell."""
    if adapter not in ("unittest", "pytest"):
        raise ValueError("invalid native framework")
    if argv is None:
        return {"identity": "source-v1", "mode": "auto", "argv": []}
    if not isinstance(argv, list) or not all(isinstance(a, str) and a and "\0" not in a for a in argv):
        raise ValueError("native args must be a JSON array of strings")
    if adapter == "unittest":
        if argv and argv[0] == "discover":
            i = 1
            seen = set()
            while i < len(argv):
                flag = argv[i]
                if flag not in ("-s", "-t", "-p") or i + 1 == len(argv) or flag in seen:
                    raise ValueError("supported unittest discover args: -s START -p PATTERN -t TOP")
                value = argv[i + 1]
                if flag == "-p":
                    if value in (".", "..") or any(c in value for c in "/\\:") or any(ord(c)<32 for c in value):
                        raise ValueError("native discovery pattern must be a filename pattern")
                else:
                    _project_relative(value, allow_dot=True)
                seen.add(flag)
                i += 2
        else:
            for arg in argv:
                if arg.endswith(".py"):
                    _project_relative(arg)
                elif not re.fullmatch(r"[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)*", arg):
                    raise ValueError("supported unittest selectors: relative .py paths or dotted names")
    else:
        for arg in argv:
            # Restrict to selectors. No arbitrary plugins, config files, output paths,
            # external executables, or collection-altering flags in evidence argv.
            if arg.startswith("-"):
                raise ValueError("pytest native args accept project-relative paths and node IDs only")
            path, sep, node = arg.partition("::")
            _project_relative(path, allow_dot=True)
            if sep and (not node or any(ord(c) < 32 for c in node)):
                raise ValueError("invalid pytest node ID")
    return {"identity": "source-v1", "mode": "explicit", "argv": argv}


def checked_native_spec(adapter, value):
    if not isinstance(value, dict) or set(value) != {"identity", "mode", "argv"}:
        raise ValueError("invalid native collection spec")
    argv = value["argv"] if value["mode"] == "explicit" else None
    if value != native_spec(adapter, argv):
        raise ValueError("invalid native collection spec")
    return value


def validate_native_paths(adapter, value, paths):
    """Reject explicit selectors with no source in the frozen project before importing."""
    checked_native_spec(adapter, value)
    if value["mode"] == "auto":
        return value
    paths = set(paths)
    argv = value["argv"]

    def exists(path):
        return path == "." or path in paths or any(p.startswith(path + "/") for p in paths)

    if adapter == "pytest":
        if any(not exists(a.partition("::")[0]) for a in argv):
            raise ValueError("pytest selector is absent from the frozen project")
    elif argv and argv[0] == "discover":
        for flag, path in zip(argv[1::2], argv[2::2]):
            if flag in ("-s", "-t") and not (path == "." or any(p.startswith(path + "/") for p in paths)):
                raise ValueError("unittest discovery directory is absent from the frozen project")
    else:
        for arg in argv:
            if arg.endswith(".py"):
                present = arg in paths
            else:
                pieces = arg.split(".")
                # Imported test methods/classes may follow their module name.
                roots = ("", "src/")
                present = any(
                    root + "/".join(pieces[:i]) + suffix in paths
                    for root in roots for i in range(1,len(pieces)+1)
                    for suffix in (".py", "/__init__.py")
                )
            if not present:
                raise ValueError("unittest selector is absent from the frozen project")
    return value


def canonical_id(identity):
    width = json.dumps(identity, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    key = hashlib.sha256(width.encode()).hexdigest()
    name = identity["name"]
    if identity["parameter"] is not None:
        name += "[" + identity["parameter"] + "]"
    owner = identity["owner"]
    return f"{identity['framework']}:{identity['path']}:{key}::" + (owner + "." if owner else "") + name


def identity_base(identity):
    return json.dumps({k: v for k, v in identity.items() if k != "occurrence"}, sort_keys=True, separators=(",", ":"))


def actual_path(name, paths):
    value = paths.get(pathkey(name)) if name else None
    if value is None or not value.endswith(".py"):
        raise ValueError("test source is absent from the frozen Python input")
    return value


def callable_fields(obj, paths):
    # Framework skip/wrap decorators often expose a stdlib wrapper. Anchor
    # the source identity to the explicitly linked original callable, never
    # to the import name or the wrapper's stdlib path.
    code = getattr(inspect.unwrap(obj), "__code__", None)
    if code is None:
        raise ValueError("test callable has no verifiable Python source")
    return dict(callable_path=actual_path(code.co_filename, paths), callable=code.co_qualname, line=code.co_firstlineno)


def module_path(cls, paths):
    module = sys.modules.get(cls.__module__)
    return actual_path(getattr(module, "__file__", None), paths)


def unittest_identity(test, paths):
    if not isinstance(test, unittest.TestCase):
        raise ValueError("unsupported unittest item")
    cls = type(test)
    name = test._testMethodName
    return dict(
        framework="unittest", path=module_path(cls, paths), owner=cls.__qualname__,
        name=name, parameter=None, **callable_fields(getattr(test, name, None), paths),
    )


def pytest_identity(item, paths):
    # Python function/class collectors only. Doctests and custom collectors
    # without a callable bound to the frozen snapshot fail closed.
    obj = getattr(item, "obj", None)
    name = getattr(item, "originalname", None) or getattr(item, "name", None)
    cls = getattr(item, "cls", None)
    param = getattr(getattr(item, "callspec", None), "id", None)
    if not isinstance(name, str) or not name or (param is not None and not isinstance(param, str)):
        raise ValueError("unsupported pytest identity")
    return dict(
        framework="pytest", path=actual_path(str(item.path), paths), owner=cls.__qualname__ if cls else "",
        name=name, parameter=param, **callable_fields(obj, paths),
    )


class Identities:
    def __init__(self, framework, paths):
        self.framework = framework
        self.paths = paths
        self.counts = Counter()
        self.records = []
        self.ambiguous = False

    def add(self, item):
        maker = unittest_identity if self.framework == "unittest" else pytest_identity
        base = maker(item, self.paths)
        key = identity_base(base)
        self.counts[key] += 1
        self.ambiguous |= self.counts[key] > 1
        ident = dict(base, occurrence=self.counts[key])
        raw = item.id() if self.framework == "unittest" else item.nodeid
        if not isinstance(raw, str):
            raise ValueError("invalid raw native ID")
        record = {"id": canonical_id(ident), "identity": ident, "raw_id": raw}
        self.records.append(record)
        return record


def rows(mapping):
    return {p: sorted(lines) for p, lines in mapping.items()}


def position(frame, index):
    if index < 0:
        return None
    return next(itertools.islice(frame.f_code.co_positions(), index // 2, None), None)


def attribution(tb, tests, method):
    """Match the actual failing instruction. A call in an argument has a different span."""
    while tb and tb.tb_frame.f_code is not method:
        tb = tb.tb_next
    if not tb:
        return None
    frame = tb.tb_frame
    filename = tests.get(pathkey(method.co_filename))
    pos = position(frame, tb.tb_lasti)
    if not filename or not pos or None in pos:
        return None
    tree = ast.parse(Path(filename).read_bytes())
    for node in ast.walk(tree):
        if not isinstance(node, (ast.Assert, ast.Call)):
            continue
        span = (node.lineno, node.end_lineno, node.col_offset, node.end_col_offset)
        if isinstance(node, ast.Assert):
            # CPython may attach RAISE_VARARGS to the predicate instead of the statement.
            predicate = node.test
            condition = (
                predicate.lineno,
                predicate.end_lineno,
                predicate.col_offset,
                predicate.end_col_offset,
            )
            if pos not in (span, condition):
                continue
            if tb.tb_next or dis.opname[method.co_code[tb.tb_lasti]] != "RAISE_VARARGS":
                continue
            name = "assert"
        else:
            if pos != span:
                continue
            func = node.func
            if not (
                isinstance(func, ast.Attribute)
                and isinstance(func.value, ast.Name)
                and func.value.id == "self"
                and func.attr.startswith("assert")
            ):
                continue
            name = func.attr
            child = tb.tb_next
            if not child or child.tb_frame.f_code is not getattr(
                getattr(unittest.TestCase, name, None), "__code__", None
            ):
                continue
            while child:
                if child.tb_frame.f_globals is not vars(unittest.case):
                    return None
                child = child.tb_next
        return dict(file=filename, span=list(span), method=name)


class Monitor:
    def __init__(self, request):
        self.target = request["target"]
        self.paths = {pathkey(p): p for p in request["paths"]}
        self.source = {pathkey(p): p for p in request["sources"]}
        self.tests = []
        self.collected = []
        self.ambient = defaultdict(set)
        self.current = None
        self.intact = True
        self.issue = None
        self.test_paths = set()
        self.modules = {}
        self.native = request.get("native")
        self.identities = Identities(request["adapter"], self.paths) if self.native else None

    def start(self, name, method, identity=None):
        self.phase = "setup"
        self.method = method
        self.start_time = time.monotonic()
        self.current = dict(id=name, status="incomplete", failures=[], subtests=0)
        if identity is not None:
            self.current.update(identity)
        self.coverage = defaultdict(lambda: defaultdict(set))
        self.raised = {}
        if method:
            path = self.paths.get(pathkey(method.co_filename))
            if path:
                self.test_paths.add(path)

    def finish(self):
        self.intact &= sys.gettrace() == self.trace
        self.current.update(
            seconds=time.monotonic() - self.start_time,
            trace=self.intact and self.current["status"] != "incomplete",
            coverage={k: rows(v) for k, v in self.coverage.items()},
        )
        self.tests.append(self.current)
        self.current = None

    def trace(self, frame, event, arg):
        code = frame.f_code
        if event == "call":
            if self.current and code is self.method:
                self.phase = "body"
                return self.trace
            if code.co_filename not in self.modules:
                self.modules[code.co_filename] = self.source.get(pathkey(code.co_filename))
            if self.modules[code.co_filename]:
                return self.trace
            return
        if self.current and code is self.method:
            if event == "exception":
                self.raised[id(arg[1])] = self.hit()
            if event == "return":
                self.phase = "teardown"
        elif event == "line":
            path = self.modules.get(code.co_filename)
            if path:
                table = self.ambient if not self.current else self.coverage[self.phase]
                table[path].add(frame.f_lineno)
        return self.trace

    def hit(self):
        return bool(
            self.target
            and set(self.target["lines"]).intersection(
                self.coverage["body"].get(self.target["file"], ())
            )
        )

    def fail(self, err, phase):
        kind, exc, tb = err
        if not self.current:
            self.issue = "fixture or collection: " + kind.__name__
            return
        hit = self.raised.get(id(exc), False) and phase == "body"
        site = None
        if hit and kind is AssertionError and self.method:
            site = attribution(tb, self.paths, self.method)
        location = None
        while tb:
            path = self.paths.get(pathkey(tb.tb_frame.f_code.co_filename))
            if path:
                location = [path, tb.tb_lineno]
            tb = tb.tb_next
        # Compare the complete message, but never export log text or environment values.
        fingerprint = hashlib.sha256(str(exc).encode("utf8", "backslashreplace")).hexdigest()
        self.current["failures"].append(
            dict(
                type=kind.__module__ + "." + kind.__qualname__,
                phase=phase,
                location=location,
                hit=hit,
                message_sha256=fingerprint,
                site=site,
            )
        )
        self.current["status"] = "fail"


def flatten(suite):
    for test in suite:
        if isinstance(test, unittest.TestSuite):
            yield from flatten(test)
        else:
            yield test


# Preserve ordinary nested-suite ordering. Rebuilding an overridden suite as
# a normal TestSuite could change test execution or fixture behavior.
_STANDARD_SUITE = unittest.TestSuite
_STANDARD_RUN = unittest.TestSuite.run
_STANDARD_ITER = unittest.TestSuite.__iter__


def ordinary_flatten(suite):
    if (
        type(suite) is not _STANDARD_SUITE
        or getattr(getattr(suite, "run", None), "__func__", None) is not _STANDARD_RUN
        or type(suite).__iter__ is not _STANDARD_ITER
    ):
        raise ValueError("unsupported custom unittest suite semantics")
    for test in suite:
        if isinstance(test, unittest.BaseTestSuite):
            yield from ordinary_flatten(test)
        else:
            yield test


def unittests(monitor, selected):
    selected_entries = iter(())

    class Result(unittest.TestResult):
        def startTest(self, test):
            super().startTest(test)
            method = getattr(test, getattr(test, "_testMethodName", ""), None)
            identity = None
            if monitor.identities:
                actual, identity = next(selected_entries)
                if actual is not test:
                    raise ValueError("unittest execution order changed after collection")
            monitor.start(identity["id"] if identity else test.id(), getattr(method, "__code__", None), identity)

        def stopTest(self, test):
            monitor.finish()
            super().stopTest(test)

        def addFailure(self, test, err):
            monitor.fail(err, "body" if id(err[1]) in monitor.raised else monitor.phase)

        addError = addFailure

        def addSuccess(self, test):
            if not monitor.current["failures"]:
                monitor.current["status"] = "pass"

        def addSubTest(self, test, subtest, err):
            monitor.current["subtests"] += 1
            if err:
                monitor.fail(err, "body")

        def addSkip(self, test, reason):
            if monitor.current:
                if not monitor.current["failures"]:
                    monitor.current["status"] = "skip"
            else:
                monitor.issue = "class or module skipped"

        def addExpectedFailure(self, test, err):
            monitor.current["status"] = "xfail"

        def addUnexpectedSuccess(self, test):
            monitor.current["status"] = "xpass"

    def execute_suite(suite):
        nonlocal selected_entries
        if monitor.identities:
            entries = []
            try:
                ordinary = list(ordinary_flatten(suite))
            except ValueError as exc:
                monitor.issue = monitor.issue or str(exc)
                return Result()
            for t in ordinary:
                if isinstance(t, getattr(unittest.loader, "_FailedTest", ())):
                    monitor.issue = monitor.issue or "unittest import or discovery error"
                    continue
                try:
                    rec = monitor.identities.add(t)
                except ValueError as exc:
                    monitor.issue = monitor.issue or str(exc)
                    continue
                entries.append((t, rec))
                monitor.collected.append(rec["id"])
                monitor.test_paths.update((rec["identity"]["path"], rec["identity"]["callable_path"]))
            if monitor.identities.ambiguous:
                monitor.issue = "ambiguous duplicate unittest source identity"
            if monitor.issue:
                return Result()
            run_entries = [(t, r) for t, r in entries if not selected or r["id"] in selected]
            selected_entries = iter(run_entries)
            return unittest.TestSuite(t for t, _ in run_entries).run(Result())
        tests = list(flatten(suite))
        monitor.collected = [t.id() for t in tests]
        if len(set(monitor.collected)) != len(monitor.collected):
            monitor.issue = "duplicate test id"
        return unittest.TestSuite(t for t in tests if not selected or t.id() in selected).run(Result())

    if monitor.native and monitor.native["mode"] == "explicit":
        class Runner:
            def __init__(self, **kwargs):
                pass

            def run(self, suite):
                return execute_suite(suite)

        unittest.main(module=None, argv=["unittest", *monitor.native["argv"]], exit=False, testRunner=Runner)
        return

    loader = unittest.TestLoader()
    tests = []
    packages = set()
    for path in sorted(monitor.paths.values()):
        p = Path(path)
        if not (p.match("test*.py") or p.match("*_test.py")):
            continue
        parent = p.parent
        while (parent / "__init__.py").is_file():
            parent = parent.parent
        packages.add((parent, p))
    # A package load_tests hook owns the subtree, just as in unittest discover.
    owned = set()
    for path in sorted(monitor.paths.values()):
        p = Path(path)
        if p.name != "__init__.py" or not p.parent.name.isidentifier():
            continue
        if not any(t.is_relative_to(p.parent) for _, t in packages):
            continue
        if any(
            isinstance(n, ast.FunctionDef) and n.name == "load_tests"
            for n in ast.parse(p.read_bytes()).body
        ):
            root = p.parent.parent
            while (root / "__init__.py").is_file():
                root = root.parent
            packages.add((root, p))
    for root, path in sorted(packages, key=lambda pair: (len(pair[1].parts), pair)):
        if any(path.is_relative_to(d) for d in owned):
            continue
        sys.path.insert(0, str(root.resolve()))
        name = ".".join(path.relative_to(root).with_suffix("").parts)
        if path.name == "__init__.py":
            owned.add(path.parent)
            name = name.removesuffix(".__init__")
        suite = loader.loadTestsFromName(name)
        module = sys.modules.get(name)
        if module and pathkey(module.__file__) != pathkey(path):
            monitor.issue = "ambiguous import: " + str(path)
        try:
            tests.extend(ordinary_flatten(suite) if monitor.identities else flatten(suite))
        except ValueError as exc:
            monitor.issue = monitor.issue or str(exc)
    if loader.errors:
        monitor.issue = "unittest import or discovery error"
    execute_suite(unittest.TestSuite(tests))


def pytest_tests(monitor, selected):
    import pytest

    identities_by_item = {}

    class Plugin:
        @pytest.hookimpl(trylast=True)
        def pytest_collection_modifyitems(self, session, config, items):
            for item in items:
                if monitor.identities:
                    try:
                        rec = monitor.identities.add(item)
                    except ValueError as exc:
                        monitor.issue = str(exc)
                        continue
                    identities_by_item[id(item)] = rec
                    monitor.collected.append(rec["id"])
                    monitor.test_paths.update((rec["identity"]["path"], rec["identity"]["callable_path"]))
                else:
                    monitor.collected.append(item.nodeid)
                if item.path.is_relative_to(Path.cwd()):
                    monitor.test_paths.add(item.path.relative_to(Path.cwd()).as_posix())
            if monitor.identities and monitor.identities.ambiguous:
                monitor.issue = "ambiguous duplicate pytest source identity"
            if monitor.issue:
                dropped = list(items)
                items[:] = []
            elif selected:
                def key(i):
                    return identities_by_item[id(i)]["id"] if monitor.identities else i.nodeid
                dropped = [i for i in items if key(i) not in selected]
                items[:] = [i for i in items if key(i) in selected]
            else:
                dropped = []
            if dropped:
                config.hook.pytest_deselected(items=dropped)

        def pytest_collectreport(self, report):
            if report.failed:
                monitor.issue = "pytest import or collection error: " + report.nodeid

        @pytest.hookimpl(hookwrapper=True, tryfirst=True)
        def pytest_runtest_protocol(self, item, nextitem):
            identity = identities_by_item.get(id(item)) if monitor.identities else None
            if monitor.identities and identity is None:
                raise ValueError("pytest execution item missing from source collection")
            monitor.start(identity["id"] if identity else item.nodeid, getattr(getattr(item, "obj", None), "__code__", None), identity)
            try:
                yield
            finally:
                monitor.finish()

        @pytest.hookimpl(tryfirst=True)
        def pytest_runtest_call(self, item):
            monitor.phase = "body"

        @pytest.hookimpl(tryfirst=True)
        def pytest_runtest_teardown(self, item):
            monitor.phase = "teardown"

        @pytest.hookimpl(hookwrapper=True)
        def pytest_runtest_makereport(self, item, call):
            outcome = yield
            report = outcome.get_result()
            row = monitor.current
            if report.failed and call.excinfo:
                e = call.excinfo
                monitor.fail(
                    (e.type, e.value, e.value.__traceback__),
                    "body" if call.when == "call" else call.when,
                )
            elif report.failed:
                row["status"] = "xpass" if "XPASS" in str(report.longrepr) else "fail"
            elif row["status"] != "fail":
                if hasattr(report, "wasxfail"):
                    row["status"] = "xfail" if report.skipped else "xpass"
                elif report.skipped:
                    row["status"] = "skip"
                elif call.when == "call":
                    row["status"] = "pass"

    args = ["-q", "-p", "no:cacheprovider", "--tb=no", "--rootdir=.", "--confcutdir=."]
    # The scratch directory can be under another project. Never discover its
    # parent's pytest configuration or include a random scratch prefix in IDs.
    configs = [
        Path(p)
        for p in (
            "pytest.ini",
            ".pytest.ini",
            "pytest.toml",
            ".pytest.toml",
            "pyproject.toml",
            "tox.ini",
            "setup.cfg",
        )
        if Path(p).is_file()
    ]
    if not configs:
        empty = Path.cwd().parent / "empty.ini"
        empty.write_bytes(b"[pytest]\n")
        args += ["-c", str(empty)]
    if monitor.native and monitor.native["mode"] == "explicit":
        args += monitor.native["argv"]
    elif not any(b"python_files" in p.read_bytes() for p in configs):
        args += ["-o", "python_files=test_*.py *_test.py tests.py"]
    code = pytest.main(args, plugins=[Plugin()])
    if code not in (0, 1, 5) or (
        code == 1 and not any(t["status"] in ("fail", "xpass") for t in monitor.tests)
    ):
        monitor.issue = monitor.issue or f"pytest exit {code}"


def main():
    request = json.loads(sys.stdin.buffer.read())
    receipt = Path.cwd().parent / "receipt.json"
    sys.path.extend(request["libraries"])
    sys.path[:0] = [str(Path(p).resolve()) for p in request["roots"]] + [str(Path.cwd())]
    mon = Monitor(request)
    run = unittests if request["adapter"] == "unittest" else pytest_tests
    sys.settrace(mon.trace)
    try:
        if mon.native:
            validate_native_paths(request["adapter"], mon.native, request["paths"])
        run(mon, set(request["selected"]))
    except Exception as exc:
        mon.issue = "runner: " + type(exc).__name__
        if isinstance(exc, ModuleNotFoundError):
            mon.issue += " " + str(exc.name)
    finally:
        mon.intact &= sys.gettrace() == mon.trace
        sys.settrace(None)
    facts = dict(
        tests=mon.tests,
        collected=mon.collected,
        ambient=rows(mon.ambient),
        intact=mon.intact,
        issue=mon.issue,
        test_paths=sorted(mon.test_paths),
    )
    if mon.identities:
        facts["identities"] = mon.identities.records
    with receipt.open("x", encoding="utf-8") as file:
        json.dump({"request": request, "result": facts}, file)
    return int(bool(mon.issue or any(t["status"] in ("fail", "xpass") for t in mon.tests)))


if __name__ == "__main__":
    raise SystemExit(main())
