import json
import shutil
from pathlib import Path
from unittest.mock import patch

from support import Workspace, read, sha

from faultwitness.evidence import schedule, verify
from faultwitness.storage import encode


class Integrity(Workspace):
    def rejected(self):
        with self.assertRaises((ValueError, OSError)):
            verify(str(self.out))

    def test_compatible_bundle_versions(self):
        self.expect("CAUGHT")
        run = read(self.out / "run.json")
        from faultwitness import __version__
        self.assertEqual(run["meta"]["version"], __version__)
        run["meta"]["version"] = "0.1.1"
        self.assertEqual(len(list(schedule(run))), 1)
        run["meta"]["version"] = "0.1.0"
        self.assertEqual(len(list(schedule(run))), 1)
        for key, value in (("schema", True), ("python", "0.0.0")):
            with self.subTest(key=key):
                original = run["meta"][key]
                run["meta"][key] = value
                try:
                    with self.assertRaisesRegex(ValueError, "wrong schema"):
                        list(schedule(run))
                finally:
                    run["meta"][key] = original

    def test_unknown_bundle_version(self):
        self.expect("CAUGHT")
        run = read(self.out / "run.json")
        run["meta"]["version"] = "0.2.0"
        with self.assertRaisesRegex(ValueError, "wrong schema"):
            list(schedule(run))

    def test_receipt_identity(self):
        self.expect("CAUGHT")
        self.change("trial-0002.json", ["receipt", "request", "run_id"], "f" * 32)
        self.rejected()

    def test_error_exit(self):
        self.case["after"] = "    raise ImportError('missing backend')"
        self.expect("RUNNER_ERROR")
        name = "trial-0002.json"
        self.assertEqual(read(self.out / name)["receipt"]["result"]["errors"], [self.check["test"]])
        self.change(name, ["exit"], 0)
        with self.assertRaisesRegex(ValueError, "exit disagrees with unittest"):
            verify(str(self.out))

    def test_exit_with_skipped_neighbor(self):
        self.check["command"].append("tests.test_units.Units.test_neighbor")
        with self.tests.open("a", encoding="utf-8") as file:
            file.write("\n    def test_neighbor(self):\n        self.skipTest('not available')\n")
        self.expect("INCONCLUSIVE")
        for name, actual in (("trial-0001.json", 0), ("trial-0002.json", 1)):
            with self.subTest(name=name):
                self.assertEqual(read(self.out / name)["exit"], actual)
                self.change(name, ["exit"], 1 - actual)
                try:
                    with self.assertRaisesRegex(ValueError, "exit disagrees with unittest"):
                        verify(str(self.out))
                finally:
                    self.change(name, ["exit"], actual)

    def test_expected_failure_and_unexpected_success(self):
        code = self.tests.read_text(encoding="utf-8")
        self.tests.write_text(
            code.replace("    def test_count", "    @unittest.expectedFailure\n    def test_count"),
            encoding="utf-8",
        )
        self.expect("INCONCLUSIVE")
        self.assertEqual(read(self.out / "trial-0001.json")["exit"], 1)
        self.assertEqual(read(self.out / "trial-0002.json")["exit"], 0)

    def test_stale(self):
        first = self.run_plan()
        second = self.run_plan("second")
        self.assertNotEqual(first["run_id"], second["run_id"])
        name = "trial-0003.json"
        shutil.copyfile(Path("second") / name, self.out / name)
        self.rehash(name)
        self.rejected()

    def test_mixed_rounds(self):
        self.run_plan()
        name = "trial-0005.json"
        shutil.copyfile(self.out / "trial-0002.json", self.out / name)
        self.rehash(name)
        self.rejected()

    def test_report_and_trace(self):
        self.expect("CAUGHT")
        for file, key, value in (
            ("trial-0002.json", ["receipt", "result", "events"], []),
            ("trial-0002.json", ["receipt", "result", "events", 1, 1], 500),
            ("trial-0002.json", ["receipt", "result", "events", 1, 2], "0" * 64),
            ("trial-0002.json", ["receipt", "result", "failures", 0, "site"], None),
            ("trial-0002.json", ["receipt", "result", "ran"], True),
            ("trial-0002.json", ["exit"], 0),
            ("trial-0002.json", ["before", "units.py"], "0" * 64),
            ("trial-0002.json", ["timeout"], True),
            ("trial-0002.json", ["receipt"], None),
            ("original.json", ["hashes", "units.py"], "1" * 64),
            ("run.json", ["files", "units.py"], "raise SystemExit(43)"),
            ("report.json", ["rows", 0, "verdict"], "SURVIVED"),
            ("report.json", ["caught"], 0),
        ):
            with self.subTest(file=file, key=key):
                target = self.out / file
                saved = target.read_bytes()
                self.change(file, key, value)
                target.write_bytes(encode(read(target)))
                self.rehash(file)
                self.rejected()
                target.write_bytes(saved)
                self.rehash(file)
        with patch("faultwitness.evidence.run_process", side_effect=AssertionError):
            self.assertEqual(verify(str(self.out))["exit"], 0)

    def test_hash_and_artifacts(self):
        self.run_plan()
        target = self.out / "report.md"
        original = target.read_bytes()
        target.write_bytes(b"edited")
        self.rejected()
        self.rehash("report.md")
        self.rejected()
        target.write_bytes(original)
        self.rehash("report.md")
        extra = self.out / "unrelated"
        extra.touch()
        self.rejected()
        extra.unlink()
        for path in self.out.iterdir():
            with self.subTest(path=path):
                data = path.read_bytes()
                path.unlink()
                self.rejected()
                path.write_bytes(data)
        index = self.out / "SHA256.json"
        wrong = read(index)
        wrong["report.md"] = sha(index)
        index.write_text(json.dumps(wrong), encoding="utf-8")
        self.rejected()

    def test_edited_snapshot(self):
        from faultwitness import evidence

        execute = evidence.execute

        def change(out, request, inputs):
            record = execute(out, request, inputs)
            if request["phase"] == "mutant":
                self.source.write_bytes(b"# external edit\n")
            return record

        with (
            patch.object(evidence, "execute", change),
            self.assertRaisesRegex(ValueError, "original inputs"),
        ):
            self.run_plan()
        self.assertEqual(self.source.read_bytes(), b"# external edit\n")
        self.assertFalse((self.out / "SHA256.json").exists())
        self.rejected()
