"""Independent black-box acceptance, only the neutral projects created here."""

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path

# Reports include paths and test data outside the host console code page.
# Keep the acceptance harness output UTF-8 rather than failing while logging.
if hasattr(sys.stdout, "reconfigure") and not sys.stdout.isatty():
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")

assert "PYTHONPATH" not in os.environ
dest = Path(sys.argv[1]).absolute()
dest.mkdir()
root = dest / "Пример 18"
root.mkdir()
(root / "tests").mkdir()
(root / "tests/__init__.py").touch()
(root / "gate.py").write_bytes(
    b"def adult(age):\r\n    return age >= 18  # </script><img src=x onerror=alert(1)>\r\n"
)
(root / "tests/test_gate.py").write_bytes(b"""import os, unittest
from gate import adult
class Age(unittest.TestCase):
    def test_age(self):
        assert 'SYNTHETIC_TOKEN' not in os.environ
        try:
            self.assertTrue(adult(19))
        finally:
            pass
""")
(root / ".gitignore").write_bytes(b"faultwitness-report/\n__pycache__/\n")
(root / "untouched.txt").write_bytes(b"keep")
(root / ".env").write_bytes(b"DO_NOT_COPY=synthetic-secret-z47")
os.environ["SYNTHETIC_TOKEN"] = "synthetic-secret-z47"
log = []


def run(cwd, command, expected=(0,)):
    start = time.perf_counter()
    env = os.environ.copy()
    if command[0] == sys.executable:
        env.pop("SYNTHETIC_TOKEN", None)
    p = subprocess.run(command, cwd=cwd, capture_output=True, timeout=240, env=env)
    out = p.stdout.decode("utf8", "replace")
    seconds = time.perf_counter() - start
    print(command, p.returncode, round(seconds, 3), flush=True)
    log.append(
        dict(
            command=command,
            exit=p.returncode,
            seconds=seconds,
            stdout=out,
            stderr=p.stderr.decode("utf8", "replace"),
        )
    )
    (dest / "commands.json").write_text(json.dumps(log, indent=2), encoding="utf-8")
    assert p.returncode in expected, (out[-450:], p.stderr[-450:])
    return out


def hashes():
    return {
        f.relative_to(root).as_posix(): hashlib.sha256(f.read_bytes()).hexdigest()
        for f in root.rglob("*")
        if f.is_file() and "faultwitness-report" not in f.parts
    }


def scan(command):
    text = run(root, command, (1,))
    folder = Path(text.split("Report | ")[1].splitlines()[0]).parent
    run(root, ["faultwitness", "verify", str(folder)])
    report = json.loads(run(root, ["faultwitness", "report", str(folder), "--json"]))
    assert all(
        b"synthetic-secret-z47" not in f.read_bytes() for f in folder.rglob("*") if f.is_file()
    )
    assert b"<img src=x" not in (folder / "index.html").read_bytes()
    return folder, report


def native(pair, edit):
    project = dest / pair
    shutil.copytree(
        root, project, ignore=shutil.ignore_patterns("faultwitness-report", ".git", ".env")
    )
    if edit:
        path = project / edit["file"]
        raw = path.read_bytes()
        assert hashlib.sha256(raw).hexdigest() == edit["source_hash"]
        a, b = edit["start"], edit["end"]
        assert raw[a:b] == edit["before"].encode()
        path.write_bytes(raw[:a] + edit["after"].encode() + raw[b:])
    run(project, [sys.executable, "-B", "-m", "unittest", "discover", "-v"])
    assert "test_age (tests.test_gate.Age.test_age)" in log[-1]["stderr"]
    assert "Ran 1 test" in log[-1]["stderr"]


print("entry", shutil.which("faultwitness"))
run(root, ["git", "init", "-q"])
git = ["git", "--no-optional-locks", "status", "--short", "--untracked-files=all"]
state = run(root, git)
before = hashes()
folder, result = scan(["faultwitness", "scan", "."])
assert not result["cached"]
second, again = scan(["faultwitness", "scan", "."])
assert second != folder and again["cached"] and again["origin"] == folder.name
commands = re.findall(
    r'<code class="cmd">([^<]+)</code>', (folder / "index.html").read_text(encoding="utf8")
)
target = next(r for r in result["rows"] if r["operator"] == "boundary")
cmd = next(s for s in commands if target["id"] in s)
assert re.fullmatch(
    r"faultwitness scan \. --only [0-9a-f]{20} --mode standard --adapter unittest --no-cache", cmd
)
one, repeated = scan(cmd.split())
assert [r["id"] for r in repeated["rows"]] == [target["id"]]
assert repeated["rows"][0]["verdict"] == target["verdict"] == "SURVIVED"
checks = []
for r in result["rows"]:
    if r["verdict"] == "SURVIVED":
        native(r["id"] + "-original", None)
        native(r["id"] + "-changed", r)
        checks.append(r["id"])
assert before == hashes() and state == run(root, git)
summary = dict(
    originals=before,
    report=str(folder),
    repeated=str(one),
    cached=str(second),
    score=result["score"],
    counts=result["counts"],
    survived_checked=checks,
)
print("Counts", result["counts"], "survivors checked", len(checks))
(dest / "summary.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
