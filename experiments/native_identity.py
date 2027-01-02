"""Independent framework-native oracle. Run only on an isolated trusted experiment VM.

Uses the framework's own command semantics and result callbacks, not FaultWitness's
instrumented discovery, selection, mutation, or trace implementation. Identity
encoding is intentionally shared; observed paths and callable metadata are not.
"""

import sys
import time
import unittest
from collections import defaultdict, deque
from pathlib import Path

from faultwitness.native import Identities, native_spec, ordinary_flatten, pathkey, validate_native_paths
from faultwitness.project import snapshot


def native_records(adapter, argv):
    root = Path.cwd()
    frozen = snapshot(root, [], None)
    validate_native_paths(adapter, native_spec(adapter, argv), frozen)
    observed_paths = {pathkey(root / name): name for name in frozen if name.endswith(".py")}
    book = Identities(adapter, observed_paths)
    records, issues = [], []
    # Match the documented default source-root precedence, without replacing
    # framework import/discovery behavior or reading the scanner's observed IDs.
    sys.path[:0] = [str(root / "src"), str(root)]

    def collect(item):
        try:
            record = dict(book.add(item), status="incomplete", seconds=0)
        except ValueError as exc:
            issues.append(str(exc))
            record = None
        if record is not None:
            records.append(record)
        return record

    if adapter == "unittest":
        class Result(unittest.TextTestResult):
            def startTest(self, test):
                super().startTest(test)
                self.current = queues[id(test)].popleft()
                self.started = time.perf_counter()

            def stopTest(self, test):
                super().stopTest(test)
                if self.current is not None:
                    self.current["seconds"] = time.perf_counter() - self.started
                self.current = None

            def mark(self, status):
                if self.current is not None and self.current["status"] not in ("fail", "error"):
                    self.current["status"] = status

            current = None

            def addSuccess(self, test):
                self.mark("pass")
                super().addSuccess(test)

            def addSkip(self, test, reason):
                self.mark("skip")
                super().addSkip(test, reason)

            def addError(self, test, err):
                self.mark("error")
                super().addError(test, err)

            def addExpectedFailure(self, test, err):
                self.mark("xfail")
                super().addExpectedFailure(test, err)

            def addUnexpectedSuccess(self, test):
                self.mark("xpass")
                super().addUnexpectedSuccess(test)

            def addFailure(self, test, err):
                self.mark("fail")
                super().addFailure(test, err)

            def addSubTest(self, test, subtest, err):
                if err:
                    self.mark("fail")
                super().addSubTest(test, subtest, err)

        queues = defaultdict(deque)

        class Runner(unittest.TextTestRunner):
            resultclass = Result

            def run(self, suite):
                try:
                    ordinary = list(ordinary_flatten(suite))
                except ValueError as exc:
                    issues.append(str(exc))
                    return super().run(unittest.TestSuite())
                for item in ordinary:
                    queues[id(item)].append(collect(item))
                return super().run(suite)

        program = unittest.main(module=None, argv=["unittest", *argv], exit=False, testRunner=Runner)
        ok = program.result.wasSuccessful()
    else:
        import pytest

        queues = defaultdict(deque)

        class Collector:
            current = None

            def pytest_collection_finish(self, session):
                for item in session.items:
                    queues[id(item)].append(collect(item))

            @pytest.hookimpl(hookwrapper=True, tryfirst=True)
            def pytest_runtest_protocol(self, item, nextitem):
                self.current = queues[id(item)].popleft()
                try:
                    yield
                finally:
                    self.current = None

            def pytest_runtest_logreport(self, report):
                row = self.current
                if row is None:
                    return
                row["seconds"] += report.duration
                if report.failed:
                    row["status"] = "fail"
                elif row["status"] != "fail":
                    if hasattr(report, "wasxfail"):
                        row["status"] = "xfail" if report.skipped else "xpass"
                    elif report.skipped:
                        row["status"] = "skip"
                    elif report.when == "call":
                        row["status"] = "pass"

        ok = pytest.main(argv, plugins=[Collector()]) == 0
    if book.ambiguous:
        issues.append("ambiguous duplicate source identity (occurrences retained, not accepted)")
    return records, ok and bool(records) and not issues and all(r["status"] != "incomplete" for r in records), issues
