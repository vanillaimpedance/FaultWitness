import contextlib
import io
import json
import os
import threading
import time
from pathlib import Path
from unittest.mock import patch

from support import Workspace

from faultwitness import engine
from faultwitness.cli import main


class SafetyV2(Workspace):
    def invoke(self, *args):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf), contextlib.redirect_stderr(buf):
            self.code = main(["--debug", "scan", str(self.root), "--jobs", "2", *args])
        self.log = buf.getvalue()
        self.run_dir = Path(self.log.split("Report | ")[1].splitlines()[0]).parent
        return json.loads((self.run_dir / "report.json").read_bytes())

    def test_limit_timeout_marker(self):
        path = Path("escaped").resolve()
        cmd = f"import pathlib,time; time.sleep(2); pathlib.Path({str(path)!r}).touch()"
        self.inject(
            "import os\n        assert 'FW_SECRET' not in os.environ\n"
            "        if value!=4:\n            import subprocess,sys,time\n"
            f"            subprocess.Popen([sys.executable,'-I','-c',{cmd!r}])\n"
            "            time.sleep(10)"
        )
        active = peak = 0
        lock = threading.Lock()
        execute = engine.execute

        def count(*args):
            nonlocal active, peak
            with lock:
                active += 1
                peak = max(active, peak)
            try:
                return execute(*args)
            finally:
                with lock:
                    active -= 1

        with (
            patch.dict(os.environ, FW_SECRET="synthetic-secret-38294"),
            patch.object(engine, "execute", count),
        ):
            result = self.invoke("--timeout", "1.3")
        self.assertEqual(peak, 2)
        self.assertEqual(set(result["counts"]), {"TIMEOUT"})
        time.sleep(2.2)
        self.assertFalse(path.exists())
        for p in self.run_dir.rglob("*"):
            if p.is_file():
                self.assertNotIn(b"synthetic-secret-38294", p.read_bytes())

    def test_cache_invalidation(self):
        def run(*args):
            result = self.invoke("--operator", "arithmetic", *args)
            self.assertFalse(result["cached"])
            return [(r["id"], r["verdict"], r["selected"]) for r in result["rows"]]

        run()
        for path, raw in (
            (self.tests, self.tests.read_bytes() + b"\n"),
            (self.root / "common.py", b""),
            (self.root / "tests/fixture.py", b""),
            (self.root / "data.txt", b"data"),
            (self.root / "pyproject.toml", b"[tool.faultwitness]\n"),
        ):
            path.write_bytes(raw)
            self.assertEqual(run(), run("--no-cache"))
        changed = engine.environment_key()
        changed["dependencies"].append(["local-fixture", "2", "different"])
        with patch.object(engine, "environment_key", return_value=changed):
            self.assertEqual(run(), run("--no-cache"))

    def test_restore_failure(self):
        from faultwitness.process import environment

        def controlled(home):
            return dict(environment(home), INJECT="1" if next(phases) in (2, 5) else "0")

        phases = iter(range(6))
        self.inject("import os\n        value += int(os.getenv('INJECT'))")
        with patch("faultwitness.process.environment", side_effect=controlled):
            result = self.invoke("--operator", "arithmetic")
        self.assertEqual(result["counts"], {"RESTORE_FAIL": 1})

    def test_scratch_share_retry(self):
        from faultwitness.evidence import scratch
        import shutil

        original = shutil.rmtree
        violation = PermissionError("temporary sharing violation")
        violation.winerror = 32

        def second_attempt(path):
            if attempt.call_count == 1:
                raise violation
            original(path)

        with patch("faultwitness.evidence.shutil.rmtree", side_effect=second_attempt) as attempt:
            with scratch(Path.cwd()) as temp:
                self.assertTrue(temp.exists())
            self.assertEqual(attempt.call_count, 2)
            self.assertFalse(temp.exists())
