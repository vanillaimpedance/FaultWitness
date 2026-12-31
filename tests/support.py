import contextlib
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from faultwitness.evidence import run_project, verify

METHOD = "tests.test_units.Units.test_count"
LINE = "        self.assertEqual(value, 4)"
BEFORE = "    return n + 1"
AFTER = "    return n + 2"
SOURCE = f"def size(n):\n{BEFORE}\n"
TESTS = f"""import unittest
from units import size


class Units(unittest.TestCase):
    def test_count(self):
        value = size(3)
{LINE}
"""


def read(path):
    return json.loads(Path(path).read_bytes())


def write(path, data):
    Path(path).write_text(json.dumps(data), encoding="utf-8")


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


class Workspace(unittest.TestCase):
    def setUp(self):
        stack = contextlib.ExitStack()
        self.addCleanup(stack.close)
        directory = stack.enter_context(tempfile.TemporaryDirectory(prefix="site λ "))
        stack.enter_context(contextlib.chdir(directory))
        self.root = Path("пример 1")
        self.out = Path("результат 1")
        (self.root / "tests").mkdir(parents=True)
        (self.root / "tests/__init__.py").touch()
        self.check = {
            "label": "exact",
            "command": ["python", "-m", "unittest", METHOD],
            "test": METHOD,
            "assertion": LINE,
        }
        self.case = {
            "id": "size",
            "requirement": "Count the cover.",
            "file": "units.py",
            "before": BEFORE,
            "after": AFTER,
            "reach": "line",
            "checks": [self.check],
        }
        self.plan = {
            "schema": 1,
            "timeout": 5,
            "cases": [self.case],
            "files": ["units.py", "tests/__init__.py", "tests/test_units.py"],
        }
        self.source = self.root / "units.py"
        self.tests = self.root / "tests/test_units.py"
        self.source.write_bytes(SOURCE.encode())
        self.tests.write_bytes(TESTS.encode())
        self.config = self.root / "plan.json"

    def run_plan(self, out=None):
        write(self.config, self.plan)
        paths = [self.root / x for x in self.plan["files"]] + [self.config]
        before = list(map(sha, paths))
        destination = str(out or self.out)
        report = run_project(str(self.root), self.config.name, destination)
        self.assertEqual(report, verify(destination))
        self.assertEqual(before, list(map(sha, paths)))
        self.assertFalse(list(Path(destination).glob("scratch-*")))
        return report

    def expect(self, verdict):
        result = self.run_plan()
        self.assertEqual([x["verdict"] for x in result["rows"]], [verdict])
        eligible = int(verdict in {"SURVIVED", "CAUGHT"})
        self.assertEqual(result["eligible"], eligible)
        self.assertEqual(result["exit"], {"CAUGHT": 0, "SURVIVED": 1}.get(verdict, 2))

    def inject(self, code):
        self.tests.write_text(TESTS.replace(LINE, f"        {code}\n{LINE}"), encoding="utf-8")

    def phases(self, phases):
        from unittest.mock import patch

        from faultwitness.process import environment

        # Inject a fault in the harness at known phase numbers, leaving the
        # exact same on-disk input, target and arguments throughout the run.
        calls = iter(range(6))

        def env(home):
            return dict(environment(home), INJECT=str(int(next(calls) in phases)))

        return patch("faultwitness.process.environment", side_effect=env)

    def change(self, file, key, value):
        path = self.out / file
        obj = read(path)
        node = obj
        for part in key[:-1]:
            node = node[part]
        node[key[-1]] = value
        write(path, obj)
        self.rehash(file)

    def rehash(self, file):
        path = self.out / "SHA256.json"
        index = read(path)
        index[file] = sha(self.out / file)
        write(path, index)
