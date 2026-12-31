import json
import shutil
from pathlib import Path
from unittest.mock import patch

from support import Workspace, read, sha

from faultwitness.evidence import verify
from faultwitness.storage import encode


class Integrity(Workspace):
    def rejected(self):
        with self.assertRaises((ValueError, OSError)):
            verify(str(self.out))

    def test_receipt_identity(self):
        self.expect("CAUGHT")
        self.change("trial-0002.json", ["receipt", "request", "run_id"], "f" * 32)
        self.rejected()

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
