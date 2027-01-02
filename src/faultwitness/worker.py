"""Private, isolated-interpreter entry point. Receipts never come from stdout."""

import hashlib
import itertools
import json
import os
import sys
import traceback
import unittest
from pathlib import Path


def filename(path):
    return os.path.normcase(os.path.abspath(path))


class Observation(unittest.TestResult):
    def __init__(self, request):
        super().__init__()
        self.target = request["test"]
        self.site = request["site"]
        self.source = filename(request["source"]) if request["line"] is not None else None
        self.sources = {filename(path): path for path in request.get("sources", [])}
        self.line = request["line"]
        self.covered = set()
        self.test_file = filename(request["test_file"])
        self.test_code = self.active = None
        self.events = []
        self.started = []
        self.passed = []
        self.failures_seen = []
        self.intact = True
        self.hit = False
        if self.site:
            self.assert_code = getattr(unittest.TestCase, self.site["method"]).__code__

    def startTest(self, test):
        super().startTest(test)
        self.started.append(test.id())
        if test.id() == self.target:
            self.active = test
            self.test_code = getattr(getattr(test, test._testMethodName), "__code__", None)
            sys.settrace(self.trace)

    def stopTest(self, test):
        if test is self.active:
            self.intact &= sys.gettrace() == self.trace
            sys.settrace(None)
            self.active = None
        super().stopTest(test)

    def at_site(self, offset):
        # CPython wordcode has one position per two-byte code unit, including
        # inline caches. A nested call in an argument has a different span.
        if offset < 0:
            return False
        pos = next(itertools.islice(self.test_code.co_positions(), offset // 2, None), None)
        line = self.site["line"]
        return pos == (line, line, *self.site["columns"])

    def trace(self, frame, event, arg):
        code = frame.f_code
        if event == "call":
            if code is self.test_code and filename(code.co_filename) == self.test_file:
                self.body = frame
                self.events.append(["body", self.target])
                return self.trace
            if (
                self.site
                and code is self.assert_code
                and frame.f_back is getattr(self, "body", None)
                and self.at_site(frame.f_back.f_lasti)
                and frame.f_locals.get("self") is self.active
            ):
                self.events.append(["assert", self.site])
            if self.line is None:
                if filename(code.co_filename) in self.sources:
                    return self.trace
                return None
            if not self.hit and filename(code.co_filename) == self.source:
                return self.trace
            return None
        if event == "return" and frame is getattr(self, "body", None):
            self.body = None
        if (
            event == "line"
            and not self.hit
            and getattr(self, "body", None) is not None
            and (self.line is None or frame.f_lineno == self.line)
            and (self.line is None or filename(code.co_filename) == self.source)
        ):
            if self.line is None:
                # Selection only counts visits before the direct assertion.
                path = self.sources.get(filename(code.co_filename))
                if path and len(self.events) == 1:
                    self.covered.add((path, frame.f_lineno))
                return self.trace
            self.hit = True
            self.events.append(
                ["line", self.line, hashlib.sha256(Path(self.source).read_bytes()).hexdigest()]
            )
        return self.trace

    def addSuccess(self, test):
        self.passed.append(test.id())
        super().addSuccess(test)

    def addFailure(self, test, err):
        # Attribute the failure to the direct call, including its innermost
        # frame. An AssertionError from the code under test is not a detection.
        tb = err[2]
        site = None
        while tb:
            if (
                self.site
                and test is self.active
                and tb.tb_frame.f_code is self.test_code
                and self.at_site(tb.tb_lasti)
                and tb.tb_next
                and tb.tb_next.tb_frame.f_code is self.assert_code
            ):
                site = self.site
            elif site and tb.tb_frame.f_globals is not vars(unittest.case):
                site = None
            tb = tb.tb_next
        self.failures_seen.append(
            {
                "test": test.id(),
                "site": site,
                "type": err[0].__name__,
                "message": str(err[1])[:2000],
            }
        )
        super().addFailure(test, err)

    def receipt(self):
        for _, trace in self.errors + self.failures:
            print(trace, file=sys.stderr)
        return {
            "ran": self.testsRun,
            "started": self.started,
            "passed": self.passed,
            "skipped": [t.id() for t, _ in self.skipped],
            "errors": [t.id() for t, _ in self.errors],
            "failures": self.failures_seen,
            "unsupported": (
                len(self.expectedFailures)
                + len(self.unexpectedSuccesses)
                + len(self.failures)
                - len(self.failures_seen)
            ),
            "events": self.events,
            "trace_intact": self.intact,
        }


def main():
    request = json.loads(sys.stdin.buffer.read())
    receipt = Path.cwd().parent / "receipt.json"
    sys.path.insert(0, str(Path.cwd()))
    result = Observation(request)
    try:
        suite = unittest.defaultTestLoader.loadTestsFromNames(request["command"][3:])
        suite.run(result)
        facts = result.receipt()
        if request["line"] is None:
            facts["covered"] = sorted(result.covered)
    except BaseException:
        traceback.print_exc()
        return 2
    with receipt.open("x", encoding="utf-8") as file:
        json.dump({"request": request, "result": facts}, file)
    return int(not result.wasSuccessful())


if __name__ == "__main__":
    raise SystemExit(main())
