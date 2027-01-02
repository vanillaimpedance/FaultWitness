"""Inside an externally isolated Linux VM only. No fetching, installation or extraction."""

import argparse
import hashlib
import json
import os
import platform
import subprocess
import sys
import time
from pathlib import Path

from native_identity import native_records

REGISTRIES = {"v1": "corpus.json", "v2": "corpus-v2.json"}


def save(path, data):
    path.write_text(json.dumps(data, indent=2, allow_nan=False), encoding="utf-8")


def native_argv(entry):
    import shlex
    argv = entry.get("native_argv") or shlex.split(entry["native"])
    if argv[:3] != ["python", "-m", entry["adapter"]]:
        raise ValueError("unsupported native command: framework mismatch")
    return argv[3:]


def native(entry, out):
    records, ok, issues = native_records(entry["adapter"], native_argv(entry))
    save(out / "native.json", records)
    for issue in issues:
        print("Native identity issue:", issue, file=sys.stderr)
    return 0 if ok else 1


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("project")
    parser.add_argument("archive", type=Path)
    parser.add_argument("original", type=Path, help="clean original for native control")
    parser.add_argument("candidate", type=Path, help="independent unchanged tree for scan")
    parser.add_argument("output", type=Path)
    parser.add_argument("--native-only", action="store_true")
    parser.add_argument("--registry", choices=tuple(REGISTRIES), default="v2")
    args = parser.parse_args()
    if not sys.platform.startswith("linux") or os.getenv("FW_ISOLATED_VM") != "disposable":
        parser.error(
            "requires a separately provisioned disposable Linux VM, see docs/ACCEPTANCE.md"
        )
    registry_path = Path(__file__).with_name(REGISTRIES[args.registry])
    registry = json.loads(registry_path.read_bytes())
    entry = next((p for p in registry if p["project"] == args.project), None)
    if entry is None:
        parser.error("unknown frozen project")
    if entry.get("status") == "BLOCKED_NO_TESTS":
        parser.error("frozen sdist has no test files; it is blocked, not replaced")
    if hashlib.sha256(args.archive.read_bytes()).hexdigest() != entry["sha256"]:
        parser.error("unexpected sdist")
    out = args.output.resolve()
    if args.native_only:
        return native(entry, out)
    out.mkdir()
    info = dict(project=entry["project"], python=sys.version, os=platform.platform(),
                registry=args.registry, registry_sha256=hashlib.sha256(registry_path.read_bytes()).hexdigest(),
                registry_semantic_sha256=hashlib.sha256(json.dumps(registry, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest(),
                commands=[])
    save(out / "run.json", info)

    def call(name, cmd, cwd):
        start = time.perf_counter()
        with (out / (name + ".log")).open("xb") as log:
            proc = subprocess.run(cmd, cwd=cwd, stdout=log, stderr=subprocess.STDOUT, check=False)
        info["commands"].append(
            dict(name=name, command=cmd, exit=proc.returncode, seconds=time.perf_counter() - start)
        )
        save(out / "run.json", info)
        return proc.returncode

    call("packages", [sys.executable, "-m", "pip", "freeze", "--all"], out)
    native_cmd = [
        sys.executable,
        str(Path(__file__).resolve()),
        args.project,
        str(args.archive.resolve()),
        str(args.original.resolve()),
        str(args.candidate.resolve()),
        str(out),
        "--native-only", "--registry", args.registry,
    ]
    if call("native", native_cmd, args.original) != 0:
        info["blocked"] = "NATIVE_CONTROL_FAILED"
        save(out / "run.json", info)
        return 3
    call("scan", ["faultwitness", "scan", ".", "--adapter", entry["adapter"], "--native-args", json.dumps(native_argv(entry))], args.candidate)
    reports = list((args.candidate / "faultwitness-report").glob("*/report.json"))
    if len(reports) != 1:
        return 3
    folder = reports[0].parent.resolve()
    code = call("verify", ["faultwitness", "verify", str(folder)], out)
    info["bundle"] = str(folder)
    save(out / "run.json", info)
    if code == 0:
        save(out / "report.json", json.loads(reports[0].read_bytes()))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
