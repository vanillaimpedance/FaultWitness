"""Change FaultWitness itself, on disposable copies. Expect specific test failures."""

import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
# Each tuple names an exact one-site edit and its independent regression test.
FAULTS = [
    (
        "accept incompatible evidence metadata",
        "evidence.py",
        'any(encode(run["meta"]) == encode(meta) for meta in compatible)',
        "True",
        "test_integrity.Integrity.test_unknown_bundle_version",
    ),
    (
        "accept a stale receipt",
        "verdicts.py",
        'same(receipt["request"], request)',
        "True",
        "test_integrity.Integrity.test_receipt_identity",
    ),
    (
        "accept a successful exit on a unittest error",
        "verdicts.py",
        'require(code == int(failed), "exit disagrees with unittest")',
        "pass",
        "test_integrity.Integrity.test_error_exit",
    ),
    (
        "lose timeout",
        "verdicts.py",
        'return "TIMEOUT"',
        'return "RUNNER_ERROR"',
        "test_protocol.Protocol.test_timeout",
    ),
    (
        "omit the patch",
        "evidence.py",
        'inputs = changed if phase == "mutant" else files',
        "inputs = files",
        "test_protocol.Protocol.test_exact",
    ),
    (
        "credit any executed line",
        "worker.py",
        "(self.line is None or frame.f_lineno == self.line)",
        "True",
        "test_safety.Safety.test_line_numbers_in_source",
    ),
    (
        "ignore the assertion site",
        "verdicts.py",
        "if not site or events != [body, hit, assertion]:",
        "if False:",
        "test_protocol.Protocol.test_missing_assertion",
    ),
]


def run(names, edit=None):
    with tempfile.TemporaryDirectory() as name:
        work = Path(name)
        package = work / "faultwitness"
        package.mkdir()
        for folder, target in ((ROOT / "src/faultwitness", package), (ROOT / "tests", work)):
            for source in folder.glob("*.py"):
                (target / source.name).write_bytes(source.read_bytes())
        if edit is not None:
            _, module, before, after, _ = edit
            path = package / module
            code = path.read_text(encoding="utf-8")
            if code.count(before) != 1:
                raise RuntimeError(f"Check self-test anchor in {module}")
            path.write_text(code.replace(before, after), encoding="utf-8")
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        result = subprocess.run(
            [sys.executable, "-B", "-S", "-m", "unittest", *names],
            cwd=work,
            env=env,
            capture_output=True,
            timeout=120,
        )
        output = result.stderr.decode("utf-8", "replace")
        if edit is None:
            valid = result.returncode == 0 and f"Ran {len(names)} tests" in output
        else:
            test = names[0].split(".")[-1]
            valid = (
                result.returncode == 1
                and f"FAIL: {test} " in output
                and "AssertionError" in output
                and "FAILED (failures=1)" in output
            )
        if not valid:
            raise RuntimeError(output)


def main():
    names = [entry[-1] for entry in FAULTS]
    run(names)
    print(f"Original: {len(names)} passed", flush=True)
    for entry in FAULTS:
        run([entry[-1]], entry)
        print(f"Rejected: {entry[0]} ({entry[-1]})", flush=True)
    run(names)
    print(f"Restored: {len(names)} passed", flush=True)


if __name__ == "__main__":
    main()
