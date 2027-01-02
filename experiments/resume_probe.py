"""Synthetic-only cancellation probe. Targets only our own subprocess group."""

import hashlib
import json
import os
import signal
import subprocess
import sys
from pathlib import Path

from workload import fixture


def invoke(root, command):
    p = subprocess.run(command, cwd=root, capture_output=True, timeout=180)
    print(p.returncode, p.stdout.decode("utf-8")[-350:], p.stderr.decode("utf-8")[-160:])
    return p.returncode


def main():
    directory = Path(sys.argv[1]).absolute()
    directory.mkdir()
    project = directory / "Пример отмены"
    fixture(project)
    program = [sys.executable, "-m", "faultwitness"]
    command = [*program, "scan", ".", "--operator", "boundary", "--jobs", "2"]
    proc = subprocess.Popen(
        command,
        cwd=project,
        stdout=subprocess.PIPE,
        creationflags=getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0),
        start_new_session=os.name != "nt",
    )
    for line in proc.stdout:
        print(line.decode().strip(), flush=True)
        if line.startswith(b"Trials | "):
            if os.name == "nt":
                proc.send_signal(signal.CTRL_BREAK_EVENT)
            else:
                proc.send_signal(signal.SIGINT)
            break
    code = proc.wait(timeout=30)
    assert code == 130, code
    (run,) = (p for p in (project / "faultwitness-report").iterdir() if p.is_dir())
    assert not list(run.glob("scratch-*"))
    assert not (run / "SHA256.json").exists()

    def fingerprints():
        return {
            p.name: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
            for p in (run / "private").glob("*.json")
        }

    old = fingerprints()
    print("preserved", len(old))
    assert len(old) > 3
    assert invoke(project, command + ["--resume", str(run), "--timeout", "15"]) == 3
    assert invoke(project, command + ["--resume", str(run)]) == 1
    assert fingerprints().items() >= old.items()
    assert invoke(project, program + ["verify", str(run)]) == 0
    data = json.loads((run / "report.json").read_bytes())
    assert data["counts"] == {"CAUGHT": 6, "SURVIVED": 6}
    assert len({r["id"] for r in data["rows"]}) == 12
    print("resume verified", run)


if __name__ == "__main__":
    main()
