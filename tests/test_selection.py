import contextlib
import io
from unittest.mock import patch

from support import METHOD, Workspace, read

from faultwitness.cli import main
from faultwitness.evidence import execute, run_project, verify
from faultwitness.generate import generate

SOURCE = """def size(n):
    if n > 0:
        return n + 1
    if n < 0:
        return n - 1
    return n + 9
"""
TESTS = """import unittest
from units import size

class Units(unittest.TestCase):
    def setUp(self):
        size(0)

    def test_count(self):
        self.assertEqual(size(3), 4)
        size(-1)

    def test_negative(self):
        self.assertEqual(size(-3), -4)

    def test_broken(self):
        self.assertEqual(size(0), 999)

    def test_unsupported(self):
        self.assertTrue(True)
        self.assertTrue(False)
"""


class Selection(Workspace):
    def setUp(self):
        super().setUp()
        self.source.write_text(SOURCE, encoding="utf-8")
        self.tests.write_text(TESTS, encoding="utf-8")

    def draft(self, names):
        return generate(str(self.root), "units.py", "size", names, "auto.json", auto_tests=True)

    def test_select_and_verify(self):
        output = io.StringIO()
        with (
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(output),
            patch("faultwitness.generate.execute", wraps=execute) as probe,
        ):
            code = main(
                [
                    "generate",
                    str(self.root),
                    "--file",
                    "units.py",
                    "--function",
                    "size",
                    "--auto-tests",
                    "--out",
                    "auto.json",
                ]
            )
        self.assertEqual(code, 0, output.getvalue())
        self.assertEqual(probe.call_count, 3)
        for text in ("test_broken", "test_unsupported", "line 6", "2 mutations, 2 checks"):
            self.assertIn(text, output.getvalue())
        cases = read(self.root / "auto.json")["cases"]
        self.assertEqual(
            [[c["test"] for c in case["checks"]] for case in cases],
            [[METHOD], ["tests.test_units.Units.test_negative"]],
        )
        data = run_project(str(self.root), "auto.json", str(self.out))
        self.assertEqual(data["caught"], 2)
        self.assertEqual(verify(str(self.out)), data)

    def test_explicit_pool(self):
        cases, _ = self.draft([METHOD])
        self.assertEqual([case["before"].strip() for case in cases], ["return n + 1"])

    def test_empty(self):
        with self.assertRaisesRegex(ValueError, "no covered mutations"):
            self.draft(["tests.test_units.Units.test_broken"])
        self.assertFalse((self.root / "auto.json").exists())

    def test_demo(self):
        with contextlib.redirect_stdout(io.StringIO()):
            main(["init", "demo"])
        cases, _ = generate("demo", "desk.py", "visible", [], "auto.json", auto_tests=True)
        self.assertEqual(len(cases), 3)
        for case in cases:
            self.assertEqual(
                [c["test"].split(".")[-1] for c in case["checks"]],
                ["test_cutoff_weak", "test_cutoff_strong"],
            )
