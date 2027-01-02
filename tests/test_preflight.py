"""Failed discovery is evidence of only one failed control, not mutation trials."""

import contextlib
import io
from pathlib import Path
from unittest.mock import patch

from support import Workspace
from faultwitness import bundle, engine
from faultwitness.cli import main
from faultwitness.storage import compact, digest, encode


class Preflight(Workspace):
    def setUp(self):
        super().setUp()
        self.source.write_bytes(b"def size(age):\n    return age >= 18\n")
        self.tests.write_bytes(b"import unittest\nclass Broken(unittest.TestCase):\n    def test_bad(self): assert False\n")

    def invoke(self, *args, expected=3):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            code = main(["--debug", "scan", str(self.root), "--operator", "boundary", *args])
        self.assertEqual(code, expected, buf.getvalue())
        self.log = buf.getvalue()
        self.run_dir = Path(self.log.split("Run | ")[1].split(" | ")[0])
        return self.run_dir

    def blocked(self, *args, verdict):
        with patch.object(engine, "evaluate", side_effect=AssertionError("unexpected trial")), patch.object(
            engine, "execute", wraps=engine.execute
        ) as phase:
            path = self.invoke(*args)
        self.assertEqual(phase.call_count, 1)
        self.assertEqual(phase.call_args.args[1]["phase"], "map")
        with patch.object(engine, "execute", side_effect=AssertionError("offline replay")):
            report = bundle.verify(path)
        self.assertEqual(report["exit"], 3)
        self.assertTrue(report["partial"])
        self.assertIsNone(report["score"])
        self.assertEqual(report["preflight"]["verdict"], verdict)
        self.assertEqual(report["planned"], 1)
        self.assertEqual(report["attempted"], 0)
        self.assertEqual(report["unattempted"], 1)
        self.assertEqual(report["phase_count"], 0)
        self.assertEqual(report["rows"], [])
        self.assertEqual(report["counts"], {})
        self.assertEqual({p.name for p in (path / "private").iterdir()}, {
            "context.json", "run.json", "map.json", "original.json"
        })
        self.assertIn("no mutation trials were attempted", (path / "report.md").read_text(encoding="utf-8"))
        return report

    def test_no_attempts_when_original_failed(self):
        self.blocked(verdict="BASELINE_FAIL")

    def test_no_attempts_when_missing_import(self):
        self.tests.write_bytes(b"import missing_dependency_for_preflight_test\n")
        self.blocked(verdict="BASELINE_FAIL")

    def test_no_attempts_when_crashed(self):
        self.tests.write_bytes(b"import os\nos._exit(41)\n")
        self.blocked(verdict="RUNNER_ERROR")

    def test_no_attempts_when_timed_out(self):
        self.tests.write_bytes(b"import time\ntime.sleep(5)\n")
        self.blocked("--timeout", "0.5", verdict="TIMEOUT")

    def test_no_attempts_when_no_tests(self):
        self.tests.write_bytes(b"pass\n")
        self.blocked(verdict="INCONCLUSIVE")

    def test_forgery_and_missing_map_rejected(self):
        report = self.blocked(verdict="BASELINE_FAIL")
        root = self.run_dir
        private = root / "private"
        sha = root / "SHA256.json"
        original = sha.read_bytes()

        def reject(path, raw):
            saved = path.read_bytes() if path.exists() else None
            try:
                if raw is None:
                    path.unlink()
                else:
                    path.write_bytes(raw)
                sha.write_bytes(encode(bundle.checksums(root)))
                with self.assertRaises((ValueError, OSError)):
                    bundle.verify(root)
            finally:
                if saved is not None:
                    path.write_bytes(saved)
                elif path.exists():
                    path.unlink()
                sha.write_bytes(original)

        report["planned"] += 1000
        report["unattempted"] += 1000
        reject(root / "report.json", encode(report))
        record = bundle.read(private / "map.json")
        record["exit"] = 0
        reject(private / "map.json", compact({"data": record, "sha256": digest(compact(record))}))
        reject(private / "map.json", None)
        reject(private / "invented-00-mutant.json", (private / "map.json").read_bytes())
        # Restoring original bytes and checksums restores the verification.
        self.assertEqual(bundle.verify(root)["attempted"], 0)

    def test_cancel_before_map_then_resume(self):
        with patch.object(engine, "execute", side_effect=KeyboardInterrupt):
            path = self.invoke(expected=130)
        self.assertFalse((path / "private/map.json").exists())
        self.assertFalse((path / "SHA256.json").exists())
        with self.assertRaises((ValueError, OSError)):
            bundle.verify(path)
        self.blocked("--resume", str(path), verdict="BASELINE_FAIL")
        self.assertEqual(path, self.run_dir)

    def test_resume_reuses_failed_map_after_interrupted_publish(self):
        with patch.object(engine, "publish", side_effect=KeyboardInterrupt):
            path = self.invoke(expected=130)
        self.assertTrue((path / "private/map.json").exists())
        self.assertFalse((path / "SHA256.json").exists())
        with patch.object(engine, "execute", side_effect=AssertionError("should reuse map")):
            self.invoke("--resume", str(path))
        self.assertEqual(bundle.verify(path)["preflight"]["verdict"], "BASELINE_FAIL")

    def test_legacy_failure_remains_replayable(self):
        for version in ("1.0.0rc2", "1.0.0rc3", "1.0.0rc4"):
            with self.subTest(version=version):
                with patch.object(engine, "__version__", version):
                    path = self.invoke()
                report = bundle.verify(path)
                self.assertNotIn("preflight", report)
                self.assertEqual(report["counts"], {"BASELINE_FAIL": 1})
                self.assertEqual(len(report["rows"]), 1)
                self.assertEqual(report["rows"][0]["phases"], [])

    def test_current_bundle_cannot_drop_source_identity_protocol(self):
        path = self.invoke()
        control = path / "private/context.json"
        original = control.read_bytes()
        ctx = bundle.read(control)
        self.assertIn("native", ctx["spec"])
        del ctx["spec"]["native"]
        control.write_bytes(compact({"data": ctx, "sha256": digest(compact(ctx))}))
        with self.assertRaisesRegex(ValueError, "native identity protocol"):
            bundle.replay(path)
        control.write_bytes(original)
        self.assertEqual(bundle.verify(path)["exit"], 3)

    def test_uncovered_is_not_attempted(self):
        self.tests.write_bytes(b"import unittest\nclass Okay(unittest.TestCase):\n    def test_ok(self): pass\n")
        path = self.invoke(expected=2)
        report = bundle.verify(path)
        self.assertIsNone(report["preflight"])
        self.assertEqual(report["planned"], 1)
        self.assertEqual(report["attempted"], 0)
        self.assertEqual(report["unattempted"], 1)
        self.assertEqual(report["counts"], {"UNCOVERED": 1})

    def test_actual_attempt_counts_only_mutants(self):
        self.tests.write_bytes(b"import unittest\nfrom units import size\nclass Okay(unittest.TestCase):\n    def test_ok(self): assert size(18)\n")
        path = self.invoke(expected=0)
        report = bundle.verify(path)
        self.assertIsNone(report["preflight"])
        self.assertEqual(report["planned"], 1)
        self.assertEqual(report["attempted"], 1)
        self.assertEqual(report["unattempted"], 0)
        self.assertEqual(report["phase_count"], len(report["rows"][0]["phases"]))
        self.assertGreater(report["phase_count"], 1)
