"""Matched diagnostic workload. Run on a quiet machine for acceptance timings."""

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

from workload import fixture


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("destination", type=Path)
    parser.add_argument("baseline", type=Path, help="frozen prototype src")
    parser.add_argument("--count", type=int, default=3)
    args = parser.parse_args()
    base = args.destination.absolute()
    base.mkdir()
    fixture(base / "fixed")
    facts = dict(
        python=sys.version,
        os=platform.platform(),
        cpu=platform.processor(),
        jobs=[1, 2],
        seconds="perf_counter wall time from process start to CLI exit including built-in verify",
        files={
            f.name: hashlib.sha256(f.read_bytes()).hexdigest()
            for f in (base / "fixed").rglob("*.py")
        },
        series=[],
    )
    for i in range(args.count):
        for kind in ("prototype", "cold", "warm"):
            old = kind == "prototype"
            out = "classic" + str(i) if old else "results" + str(i)
            commands = [sys.executable, "-m", "faultwitness"] if old else ["faultwitness"]
            env = os.environ.copy()
            env.pop("PYTHONPATH", None)
            if old:
                env["PYTHONPATH"] = str(args.baseline.resolve())
            command = commands + ["scan", "fixed", "--out", out]
            if not old:
                command += ["--operator", "boundary", "--jobs", "2"]
            start = time.perf_counter()
            r = subprocess.run(command, cwd=base, capture_output=True, env=env)
            elapsed = time.perf_counter() - start
            log = r.stdout.decode("utf8") + r.stderr.decode("utf8")
            (base / f"{kind}{i}.txt").write_text(log, encoding="utf-8")
            assert r.returncode == 1, log[-500:]
            root = (
                base / out / "evidence"
                if old
                else Path(log.split("Report | ")[1].splitlines()[0]).parent
            )
            report = json.loads((root / "report.json").read_bytes())
            assert bool(report.get("cached")) == (kind == "warm")
            check = subprocess.run(
                commands + ["verify", str(root.relative_to(base))],
                cwd=base,
                env=env,
                capture_output=True,
            )
            assert check.returncode == 0
            pairs = {}
            for row in report["rows"]:
                test = row["test"] if old else row["selected"][0]
                if not old:
                    assert (
                        len(row["selected"]) == 1 and row["before"] == ">=" and row["after"] == ">"
                    )
                pairs[test] = row["verdict"]
            assert pairs == {
                f"tests.test_gate.Gate.test_{n}": "SURVIVED" if n % 2 else "CAUGHT"
                for n in range(12)
            }
            facts["series"].append(
                dict(
                    kind=kind,
                    iteration=i,
                    command=command,
                    pairs=pairs,
                    phases=sum(len(x["trials" if old else "phases"]) for x in report["rows"]),
                    seconds=elapsed,
                    root=str(root),
                    verify=check.returncode,
                )
            )
            print(kind, i, round(elapsed, 3), flush=True)
            (base / "facts.json").write_text(json.dumps(facts, indent=2), encoding="utf8")
    print("Diagnostic only. Check competing work before computing acceptance medians.")


if __name__ == "__main__":
    main()
