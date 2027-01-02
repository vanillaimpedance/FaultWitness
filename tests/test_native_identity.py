"""Synthetic native/scanner identity controls; never use external project code here."""

import copy
import json
import os
import subprocess
import sys
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path

from faultwitness.native import canonical_id, native_spec, validate_native_paths, pathkey
from faultwitness.phase import execute, libraries
from faultwitness.project import inputs
from faultwitness.protocol import validate, problem

ROOT = Path(__file__).resolve().parents[1]
ROMAN = {
    "src/roman.py": "def f():\n    return 3\n",
    "src/tests.py": """import unittest, roman
class TestRoman(unittest.TestCase):
    def test_one(self): self.assertEqual(roman.f(), 3)
    def test_two(self): self.assertGreater(roman.f(), 0)
def test_suite(): return unittest.defaultTestLoader.loadTestsFromTestCase(TestRoman)
""",
}


def trace(files, adapter, argv, selected=()):
    raw = {k: v.encode() for k, v in files.items()}
    req = dict(paths=sorted(raw), hashes=inputs(raw), roots=["src"], libraries=libraries(),
               sources=sorted(p for p in raw if p.endswith(".py")), target=None, selected=list(selected),
               native=native_spec(adapter, argv), timeout=15, adapter=adapter,
               flags=["-I", "-B", "-S", "-X", "utf8"])
    with tempfile.TemporaryDirectory() as d:
        result = execute(Path(d), req, raw)
    return req, result, validate(result, req)


def reference(files, adapter, argv):
    with tempfile.TemporaryDirectory() as d:
        root = Path(d)
        for name, value in files.items():
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(value.encode())
        # Independent framework command through the matrix oracle, not worker discovery.
        code = "import json,sys; from native_identity import native_records; print('RESULT='+json.dumps(native_records(sys.argv[1],json.loads(sys.argv[2]))))"
        env = dict(os.environ, PYTHONPATH=os.pathsep.join(map(str, (ROOT / "experiments", ROOT / "src", root / "src"))))
        proc = subprocess.run([sys.executable, "-B", "-c", code, adapter, json.dumps(argv)], cwd=root, env=env,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, timeout=20)
        if proc.returncode:
            raise AssertionError(proc.stdout)
        return json.loads(proc.stdout.rsplit("RESULT=", 1)[1])


class SourceIdentity(unittest.TestCase):
    def test_existing_paths_are_not_equated_by_basename(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            one = root / "one" / "test_example.py"
            two = root / "two" / "test_example.py"
            for path in (one, two):
                path.parent.mkdir()
                path.write_bytes(b"pass\n")
            self.assertNotEqual(pathkey(one), pathkey(two))
            self.assertEqual(pathkey(one), pathkey(one.resolve()))

    @unittest.skipUnless(os.name == "nt", "Windows short path aliases")
    def test_short_windows_path_has_same_source_identity(self):
        import ctypes
        with tempfile.TemporaryDirectory(prefix="faultwitness long source ") as d:
            one = Path(d) / "test_example.py"
            one.write_bytes(b"pass\n")
            buffer = ctypes.create_unicode_buffer(32768)
            length = ctypes.windll.kernel32.GetShortPathNameW(str(one), buffer, len(buffer))
            if not length or length >= len(buffer) or os.path.normcase(buffer.value) == os.path.normcase(str(one)):
                self.skipTest("8.3 aliases not enabled on this volume")
            self.assertEqual(pathkey(one), pathkey(buffer.value))
            self.assertEqual(pathkey(one), pathkey(one.resolve()))

    def test_roman_explicit_and_auto_same_physical_paths(self):
        req, _, facts = trace(ROMAN, "unittest", ["src/tests.py"])
        _, _, auto = trace(ROMAN, "unittest", None)
        native, ok, issues = reference(ROMAN, "unittest", ["src/tests.py"])
        self.assertTrue(ok, issues)
        self.assertIsNone(problem(facts, "BASELINE_FAIL"), facts)
        self.assertIsNone(problem(auto, "BASELINE_FAIL"), auto)
        self.assertEqual([x["id"] for x in native], facts["collected"])
        self.assertEqual(facts["collected"], auto["collected"])
        self.assertNotEqual([x["raw_id"] for x in facts["tests"]], [x["raw_id"] for x in auto["tests"]])
        self.assertEqual({x["identity"]["path"] for x in facts["tests"]}, {"src/tests.py"})
        self.assertEqual({x["identity"]["callable_path"] for x in facts["tests"]}, {"src/tests.py"})
        self.assertEqual({x["identity"]["owner"] for x in facts["tests"]}, {"TestRoman"})
        _, _, subset = trace(ROMAN, "unittest", ["src/tests.py"], [facts["collected"][1]])
        self.assertEqual(subset["collected"], facts["collected"])
        self.assertEqual([t["id"] for t in subset["tests"]], [facts["collected"][1]])
        self.assertIsNone(problem(subset, expected=[facts["collected"][1]]))

    def test_duplicate_occurrences_are_not_collapsed_or_accepted(self):
        files = dict(ROMAN)
        files["src/tests.py"] += "\ndef load_tests(loader, tests, pattern):\n    return unittest.TestSuite([TestRoman('test_one'),TestRoman('test_one')])\n"
        req, value, facts = trace(files, "unittest", ["src/tests.py"])
        self.assertEqual(len(facts["collected"]), 2)
        self.assertEqual(len(set(facts["collected"])), 2)
        self.assertEqual([r["identity"]["occurrence"] for r in facts["identities"]], [1, 2])
        self.assertIn("duplicate", facts["issue"])
        self.assertFalse(facts["tests"])
        self.assertTrue(problem(facts, "BASELINE_FAIL"))
        native, ok, _ = reference(files, "unittest", ["src/tests.py"])
        self.assertFalse(ok)
        self.assertEqual([r["id"] for r in native], facts["collected"])
        forged=copy.deepcopy(value)
        forged["receipt"]["result"]["issue"]=None
        forged["exit"]=0
        with self.assertRaises(ValueError):
            validate(forged, req)

    def test_same_names_in_different_paths_are_distinct(self):
        body = "import unittest\nclass C(unittest.TestCase):\n    def id(self): return 'same-raw-id'\n    def test_same(self): pass\n"
        files = {"a/__init__.py":"", "b/__init__.py":"", "a/test_c.py":body, "b/test_c.py":body}
        _, _, facts = trace(files, "unittest", ["discover"])
        self.assertIsNone(facts["issue"], facts)
        self.assertEqual(len(set(facts["collected"])), 2)
        self.assertEqual([r["raw_id"] for r in facts["tests"]], ["same-raw-id", "same-raw-id"])
        self.assertEqual({r["identity"]["path"] for r in facts["tests"]}, {"a/test_c.py", "b/test_c.py"})
        native, ok, issues = reference(files,"unittest",["discover"])
        self.assertTrue(ok, issues)
        self.assertEqual([r["id"] for r in native], facts["collected"])

    def test_no_path_prefix_guess_and_no_forged_identity(self):
        req, value, facts = trace(ROMAN,"unittest",["src/tests.py"])
        for field, altered in (("path","src/unknown.py"),("occurrence",2),("framework","pytest")):
            forged=copy.deepcopy(value)
            rec=forged["receipt"]["result"]["identities"][0]
            rec["identity"][field]=altered
            rec["id"]=canonical_id(rec["identity"])
            forged["receipt"]["result"]["collected"][0]=rec["id"]
            forged["receipt"]["result"]["tests"][0].update(rec)
            with self.assertRaises(ValueError):
                validate(forged,req)
        forged=copy.deepcopy(value)
        forged["receipt"]["result"]["tests"][0]["raw_id"]="rewritten"
        with self.assertRaises(ValueError):
            validate(forged,req)

    def test_wrapped_skip_and_inherited_source(self):
        files = {"test_a.py":"""import unittest
from helper import Base
class C(Base, unittest.TestCase):
    @unittest.skip('demo')
    def test_skip(self): pass
""", "helper.py":"class Base:\n    def test_base(self): pass\n"}
        _, _, facts=trace(files,"unittest",["test_a.py"])
        self.assertIsNone(facts["issue"],facts)
        self.assertEqual([(t["identity"]["name"],t["status"],t["identity"]["callable_path"]) for t in facts["tests"]],
                         [("test_base","pass","helper.py"),("test_skip","skip","test_a.py")])
        native,ok,issues=reference(files,"unittest",["test_a.py"])
        self.assertTrue(ok,issues)
        self.assertEqual([r["id"] for r in native],facts["collected"])

    def test_custom_suite_semantics_fail_closed(self):
        files=dict(ROMAN)
        files['src/tests.py'] += """
class Custom(unittest.TestSuite):
    def run(self, result, debug=False):
        raise AssertionError('custom suite would alter execution')
def load_tests(loader, tests, pattern):
    return Custom([TestRoman('test_one')])
"""
        _,_,facts=trace(files,'unittest',['src/tests.py'])
        self.assertIn('custom unittest suite',facts['issue'])
        self.assertEqual(facts['tests'],[])
        native,ok,issues=reference(files,'unittest',['src/tests.py'])
        self.assertFalse(ok)
        self.assertEqual(native,[])
        self.assertTrue(any('custom unittest suite' in issue for issue in issues))

    def test_metrics_does_not_count_duplicate_inventories(self):
        # Import offline accounting helper, not a third-party test package.
        import importlib.util
        spec=importlib.util.spec_from_file_location('fw_metrics',ROOT/'experiments'/'metrics.py')
        metrics=importlib.util.module_from_spec(spec); spec.loader.exec_module(metrics)
        idx,issues=metrics.identity_index([{"id":"same","status":"pass"},{"id":"same","status":"pass"}])
        self.assertEqual(len(idx),1)
        self.assertTrue(issues)
        _,_,facts=trace(ROMAN,"unittest",["src/tests.py"])
        one=copy.deepcopy(facts["tests"][0]); two=copy.deepcopy(one)
        two["identity"]["occurrence"]=2; two["id"]=canonical_id(two["identity"])
        idx,issues=metrics.identity_index([one,two])
        self.assertEqual(len(idx),2)
        self.assertTrue(issues)

    def test_native_args_reject_unsafe_and_wrong_framework(self):
        for adapter,args in (("unittest",["../evil.py"]),("unittest",["discover","-s","../else"]),
                             ("unittest",["discover","-p","../*.py"]),("unittest",["-c","x"]),
                             ("pytest",["-p","evil"]),("pytest",["-c","outside.ini"]),("pytest",["C:/evil"]),
                             ("pytest",["../evil.py"]),("pytest",["--collect-only"])):
            with self.subTest(adapter=adapter,args=args), self.assertRaises(ValueError):
                native_spec(adapter,args)
        for adapter,args in (("unittest",["json"]),("unittest",["discover","-s","json"]),("pytest",["absent.py"])):
            with self.assertRaises(ValueError):
                validate_native_paths(adapter,native_spec(adapter,args),{"test_a.py"})
        req, _, facts=trace({"test_bad.py":"import no_such_dependency_for_fw_test\n"},"unittest",["test_bad.py"])
        self.assertTrue(facts["issue"])
        self.assertTrue(problem(facts,"BASELINE_FAIL"))

    @unittest.skipUnless(find_spec("pytest"),"pytest optional")
    def test_pytest_parameters_and_explicit_collection(self):
        files={"test_py.py":"""import pytest
class TestC:
    @pytest.mark.parametrize('i',[1,2],ids=['alpha','beta'])
    def test_p(self,i): assert i > 0
""", "test_other.py":"def test_other(): assert False\n"}
        _, _, facts=trace(files,"pytest",["test_py.py"])
        self.assertIsNone(facts["issue"],facts)
        self.assertEqual({r["identity"]["parameter"] for r in facts["tests"]},{"alpha","beta"})
        self.assertEqual(len(set(facts["collected"])),2)
        native,ok,issues=reference(files,"pytest",["test_py.py"])
        self.assertTrue(ok,issues)
        self.assertEqual([r["id"] for r in native],facts["collected"])
