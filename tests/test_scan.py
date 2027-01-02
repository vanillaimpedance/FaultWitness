import contextlib
import io
from unittest.mock import patch

from support import METHOD, Workspace, read

from faultwitness.cli import main
from faultwitness.evidence import execute, verify


class Scan(Workspace):
    def scan(self, *args):
        log = io.StringIO()
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            code = main(["scan", str(self.root), "--legacy", *args])
        self.log = log.getvalue()
        return code

    def test_multiple_modules(self):
        (self.root / "pkg").mkdir()
        (self.root / "pkg/__init__.py").touch()
        (self.root / "pkg/count.py").write_text(
            "def lower(n):\n    return n - 2\n\nclass Count:\n    def plus(self, n):\n        return n + 2\n"
        )
        nested = self.root / "tests/nested"
        nested.mkdir()
        (nested / "__init__.py").touch()
        (nested / "test_more.py").write_text(
            "import unittest\nfrom pkg.count import lower, Count\nfrom units import size\n"
            "class More(unittest.TestCase):\n"
            "    def test_lower(self):\n        self.assertEqual(lower(5), 3)\n"
            "    def test_both(self):\n        self.assertEqual(Count().plus(size(2)), 5)\n"
        )
        (self.root / ".venv").mkdir()
        (self.root / ".venv/bad.py").write_text("bad !!!")
        with patch("faultwitness.generate.execute", wraps=execute) as probe:
            self.assertEqual(self.scan("--out", str(self.out)), 0, self.log)
        self.assertEqual(probe.call_count, 3)
        coverage = read(self.out / "coverage.json")
        mapping = {(r["file"], r["line"]): r["tests"] for r in coverage["lines"]}
        both = "tests.nested.test_more.More.test_both"
        self.assertEqual(set(mapping["units.py", 2]), {METHOD, both})
        self.assertEqual(mapping["pkg/count.py", 2], ["tests.nested.test_more.More.test_lower"])
        self.assertEqual(mapping["pkg/count.py", 6], [both])
        self.assertEqual(len(read(self.out / "plan.json")["cases"]), 3)
        self.assertEqual(verify(f"{self.out}/evidence")["caught"], 4)
        self.assertFalse(self.config.exists())
        self.assertEqual(self.scan("--out", str(self.out)), 3)

    def test_uncovered(self):
        (self.root / "other.py").write_text("def unused(n):\n    return n + 2\n")
        self.assertEqual(self.scan(), 2, self.log)
        self.assertEqual(read("scan-results/coverage.json")["uncovered"][0]["file"], "other.py")
        self.assertEqual(verify("scan-results/evidence")["eligible"], 1)

    def test_no_match(self):
        self.tests.write_text(self.tests.read_text().replace("size(3)", "4"))
        self.assertEqual(self.scan(), 3)
        self.assertIn("no covered mutations", self.log)
        self.assertTrue(read("scan-results/coverage.json")["uncovered"])

    def test_output_inside_project(self):
        with patch("faultwitness.generate.execute") as probe:
            self.assertEqual(self.scan("--out", f"{self.root}/out"), 3)
            probe.assert_not_called()
