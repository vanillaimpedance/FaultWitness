import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from faultwitness.phase import execute, libraries
from faultwitness.project import inputs, settings


def collect(files, adapter="auto"):
    files = {k: v.encode() for k, v in files.items()}
    kind, roots = settings(files, adapter)
    req = dict(
        paths=list(files),
        hashes=inputs(files),
        roots=roots,
        libraries=libraries(),
        sources=["src/a.py", "b.py"],
        target=None,
        selected=[],
        timeout=20,
        adapter=kind,
        flags=["-I", "-B", "-S", "-X", "utf8"],
    )
    with tempfile.TemporaryDirectory() as d:
        result = execute(Path(d), req, files)
    assert result["receipt"], result
    return result["receipt"]["result"]


class Discovery(unittest.TestCase):
    def test_native(self):
        facts = collect(
            {
                "src/a.py": "def f():\n    return 3\n",
                "b.py": "def g():\n    return 4\n",
                "data.txt": "3",
                "pkg/tests/unit_test.py": """import unittest, a, b
from pathlib import Path
a.f()
class Parent:
    def test_inherited(self):
        for i in range(2):
            with self.subTest(i=i):
                self.assertEqual(self.value, int(Path("data.txt").read_text()))
                assert b.g() == 4
        with self.assertRaises(ValueError):
            int('x')
class Tests(Parent, unittest.TestCase):
    def setUp(self): self.value = a.f()
    def tearDown(self): a.f()
    @unittest.skip("demo")
    def test_skip(self): pass
    @unittest.expectedFailure
    def test_xfail(self): self.fail()
Tests.test_dynamic = lambda self: None
""",
            }
        )
        self.assertIsNone(facts["issue"])
        self.assertEqual(
            {r["id"]: r["status"] for r in facts["tests"]},
            {
                "unit_test.Tests.test_" + k: v
                for k, v in zip(
                    ("dynamic", "inherited", "skip", "xfail"), ("pass", "pass", "skip", "xfail")
                )
            },
        )
        r = facts["tests"][1]
        self.assertEqual(r["subtests"], 2)
        self.assertTrue(r["trace"])
        self.assertEqual(
            r["coverage"],
            {"body": {"b.py": [2]}, "setup": {"src/a.py": [2]}, "teardown": {"src/a.py": [2]}},
        )
        self.assertIn(2, facts["ambient"]["src/a.py"])

    @unittest.skipUnless(find_spec("pytest"), "requires pytest")
    def test_pytest(self):
        facts = collect(
            {
                "src/a.py": "def f():\n    return 3\n",
                "test/configured.py": """import pytest, a
@pytest.fixture
def value():
    yield a.f()
    a.f()
@pytest.mark.parametrize("i", [1,2])
def test_one(value,i):
    assert a.f() == value
    with pytest.raises(ValueError):
        int('x')
@pytest.mark.skip
def test_skip(): pass
@pytest.mark.xfail
def test_expected(): assert False
""",
                "pyproject.toml": '[tool.pytest.ini_options]\npython_files = ["configured.py"]\n',
            }
        )
        self.assertIsNone(facts["issue"], facts)
        self.assertEqual(
            facts["collected"],
            ["test/configured.py::test_" + x for x in ("one[1]", "one[2]", "skip", "expected")],
        )
        self.assertEqual([r["status"] for r in facts["tests"]], ["pass", "pass", "skip", "xfail"])
        self.assertEqual(set(facts["tests"][0]["coverage"]), {"setup", "body", "teardown"})
        self.assertIn("test/configured.py", facts["test_paths"])
