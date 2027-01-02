import contextlib
import io
from pathlib import Path
from unittest.mock import patch

from support import Workspace

from faultwitness import bundle
from faultwitness.cli import main


class ScanV2(Workspace):
    def setUp(self):
        super().setUp()
        self.source.write_bytes(b"def size(age):\n    return age >= 18\n")

    def trial(self, body, *args, expected=None):
        self.tests.write_bytes(
            (
                "import unittest, time\nfrom units import size\n"
                "class Units(unittest.TestCase):\n" + body
            ).encode()
        )
        log = io.StringIO()
        with contextlib.redirect_stdout(log), contextlib.redirect_stderr(log):
            code = main(
                [
                    "--debug",
                    "scan",
                    str(self.root.absolute()),
                    "--operator",
                    "boundary",
                    "--jobs",
                    "2",
                    *args,
                ]
            )
        if expected is not None:
            self.assertEqual(code, expected, log.getvalue())
        path = Path(log.getvalue().split("Report | ")[1].splitlines()[0]).parent
        with patch("faultwitness.engine.execute", side_effect=AssertionError):
            data = bundle.verify(path)
        self.assertEqual(code, data["exit"])
        self.run_dir = path
        self.report = data
        return data["rows"][0] if data["rows"] else data["preflight"]

    def test_strict(self):
        r = self.trial(
            """    def test_a(self):
        self.assertTrue(size(19))
    def test_b(self):
        try:
            self.assertTrue(size(19))
            self.assertTrue(size(18))
        finally:
            pass
""",
            "--mode",
            "strict",
            expected=0,
        )
        self.assertEqual([p["verdict"] for p in r["pairs"]], ["PASS", "CAUGHT"])
        self.assertEqual(
            [o["phase"] for o in r["observations"]], ["baseline", "mutant", "restored"] * 2
        )
        self.assertEqual(r["observations"][1]["failures"][0]["site"]["span"][0], 9)

    def test_plain(self):
        r = self.trial(
            """    def test_a(self):
        try:
            assert size(18)
        finally:
            pass
""",
            expected=0,
        )
        self.assertEqual(r["verdict"], "CAUGHT")

    def test_journal(self):
        r = self.trial(
            """    def test_a(self):
        self.assertTrue(size(18), 'journal '+str(time.time_ns()))
""",
            expected=2,
        )
        self.assertEqual(r["verdict"], "FLAKY")
        self.assertIsNone(self.report["score"])

    def test_pass(self):
        body = "    def test_a(self): assert size(19)\n"
        self.assertEqual(self.trial(body, expected=1)["verdict"], "SURVIVED")
        self.assertEqual(self.trial(body, "--mode", "quick", expected=2)["verdict"], "INCONCLUSIVE")

    def test_uncovered(self):
        self.assertEqual(
            self.trial("    def test_a(self): pass\n", expected=2)["verdict"], "UNCOVERED"
        )

    def test_fixture(self):
        r = self.trial(
            """    def setUp(self): self.a = size(18)
    def test_a(self): self.assertTrue(self.a)
""",
            expected=0,
        )
        self.assertEqual(r["verdict"], "KILLED")

    def test_argument(self):
        r = self.trial(
            """    def test_a(self):
        self.assertTrue(int('1' if size(18) else 'bad'))
""",
            expected=2,
        )
        self.assertEqual(r["verdict"], "INCONCLUSIVE")

    def test_control_error_and_crash(self):
        for body, verdict in [
            ("assert False", "BASELINE_FAIL"),
            ("__import__('os')._exit(41)", "RUNNER_ERROR"),
        ]:
            r = self.trial("    def test_a(self): " + body + "\n", expected=3)
            self.assertEqual(r["verdict"], verdict)

    def test_full_catches_after_selected(self):
        # The strong test consumes a result prepared at import, outside the body map.
        r = self.trial(
            """    original = size(18)
    def test_a(self): assert size(19)
    def test_b(self): assert self.original
""",
            expected=0,
        )
        self.assertEqual(r["verdict"], "KILLED")
        self.assertEqual(len(r["selected"]), 1)
        self.assertTrue(
            any(f["test"].endswith("test_b") for o in r["observations"] for f in o["failures"])
        )

    def test_cache(self):
        body = "    def test_one(self): assert size(19)\n"
        self.trial(body, expected=1)
        first = self.run_dir
        with patch("faultwitness.engine.execute", side_effect=AssertionError):
            self.trial(body, expected=1)
        self.assertTrue(self.report["cached"])
        self.assertNotEqual(first, self.run_dir)
        self.assertEqual(self.report["origin"], first.name)
        self.trial(body, "--no-cache", expected=1)
        self.assertFalse(self.report["cached"])

    def test_damage(self):
        from faultwitness.storage import compact, digest, encode

        r = self.trial("    def test_one(self): assert size(18)\n", "--mode", "strict", expected=0)
        root = self.run_dir
        private = root / "private"
        sha = root / "SHA256.json"
        original = sha.read_bytes()

        def reject(path, data):
            saved = path.read_bytes()
            if data is None:
                path.unlink()
            else:
                path.write_bytes(data)
            if path != sha:
                sha.write_bytes(encode(bundle.checksums(root)))
            with self.assertRaises((ValueError, OSError)):
                bundle.verify(root)
            path.write_bytes(saved)
            sha.write_bytes(original)

        for file in ("index.html", "report.md", "report.json"):
            reject(root / file, b"edited")
        reject(sha, b"{}")
        phase = private / (r["phases"][1] + ".json")
        reject(phase, None)
        reject(phase, (private / (r["phases"][4] + ".json")).read_bytes())
        for path in (phase, private / "context.json"):
            obj = bundle.read(path)
            if path == phase:
                obj["receipt"]["result"]["tests"][0]["status"] = "pass"
            else:
                obj["sources"]["units.py"] += "\n# forged"
            reject(path, encode({"data": obj, "sha256": digest(compact(obj))}))
        (root / "unrelated").touch()
        with self.assertRaises(ValueError):
            bundle.verify(root)

    def test_pytest_boundary(self):
        import importlib.util

        if not importlib.util.find_spec("pytest"):
            self.skipTest("pytest optional")
        r = self.trial(
            """    def test_strong(self):
        try:
            assert size(18)
        finally:
            pass
""",
            "--adapter",
            "pytest",
            expected=0,
        )
        self.assertIn(r["verdict"], ("CAUGHT", "KILLED"))

    def test_missed_branch_and_after(self):
        self.source.write_bytes(b"def size(age):\n    return True or age >= 18\n")
        r = self.trial(
            """    def test_after(self):
        assert True
        size(18)
""",
            expected=1,
        )
        self.assertEqual(r["verdict"], "SURVIVED")
        self.assertFalse(any(o["failures"] for o in r["observations"]))

    def test_raises_and_other_site(self):
        r = self.trial(
            """    def test_a(self):
        with self.assertRaises(ValueError):
            if size(18):
                raise ValueError()
""",
            expected=0,
        )
        self.assertEqual(r["verdict"], "KILLED")

    def test_baseline_xpass(self):
        r = self.trial(
            """    @unittest.expectedFailure
    def test_a(self): assert size(18)
""",
            expected=3,
        )
        self.assertEqual(r["verdict"], "BASELINE_FAIL")

    def test_missing_import(self):
        r = self.trial("    import absent_name_for_faultwitness\n", expected=3)
        self.assertEqual(r["verdict"], "BASELINE_FAIL")
        self.assertIn("import", self.report["problem"])

    def test_selected_confirmation(self):
        r = self.trial(
            """    def test_a(self): assert size(18)
    def test_other(self): assert True
""",
            expected=0,
        )
        self.assertEqual(r["verdict"], "CAUGHT")
        self.assertEqual([o["scope"] for o in r["observations"]], ["selected", "full", "full"])
        witnesses = [o["failures"][0] for o in r["observations"] if o["failures"]]
        self.assertEqual(len(witnesses), 2)
        self.assertEqual(*witnesses)
        self.assertTrue(witnesses[0]["site"])
        r = self.trial(
            """    def test_a(self): assert size(18), str(time.time_ns())
    def test_other(self): assert True
""",
            expected=2,
        )
        self.assertEqual(r["verdict"], "FLAKY")
