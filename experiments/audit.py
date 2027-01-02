"""Independent replay for frozen neutral data only. Do not use on external inputs."""

import hashlib
import json
from pathlib import Path
import re
import subprocess
import sys
import tempfile

from workload import fixture


def run(root, command, expected=0):
    p = subprocess.run(command, cwd=root, capture_output=True, timeout=100, check=False)
    assert p.returncode == expected, (command, p.returncode, p.stderr[-250:])
    return (p.stdout + p.stderr).decode("utf-8", "replace")


def native(root, n=None):
    with tempfile.TemporaryDirectory(dir=root) as directory:
        project = Path(directory) / "control"
        fixture(project)
        if n is not None:
            path = project / "gate.py"
            raw = path.read_bytes()
            before = f"return age >= 18  # gate {n}\n".encode()
            assert raw.count(before) == 1
            path.write_bytes(raw.replace(before, before.replace(b">=", b">")))
        output = run(project, [sys.executable, "-B", "-m", "unittest", "discover", "-v"])
        ids = re.findall(r"\((tests.test_gate.Gate.test_\d+)\) \.\.\. ok", output)
        assert sorted(ids) == sorted(f"tests.test_gate.Gate.test_{i}" for i in range(12))
        return ids


def main():
    root = Path(sys.argv[1]).absolute()
    checked, survivors, ids = [], {}, native(root)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        fixture(Path(tmp) / "fixed")
        original = (Path(tmp) / "fixed/gate.py").read_bytes()
    reports = list(root.rglob("SHA256.json"))
    for manifest in reports:
        folder = manifest.parent
        if not (folder / "report.json").is_file():
            continue
        run(root, ["faultwitness", "verify", str(folder)])
        checked.append(str(folder.relative_to(root)))
        report = json.loads((folder / "report.json").read_bytes())
        if report["schema"] != 2 or len(report["rows"]) != 12:
            continue
        assert {t["id"] for t in report["tests"] if t["status"] == "pass" and t["trace"]} == set(
            ids
        )
        for row in report["rows"]:
            assert len(row["selected"]) == 1
            n = int(row["selected"][0].rsplit("_", 1)[1])
            assert row["source_hash"] == hashlib.sha256(original).hexdigest()
            assert row["before"] == ">=" and row["after"] == ">"
            assert original[row["start"] : row["end"]] == b">=" and row["line"] == 2 * n + 2
            assert row["verdict"] == ("SURVIVED" if n % 2 else "CAUGHT")
            if n % 2 and row["id"] not in survivors:
                assert native(root) == native(root, n) == ids
                survivors[row["id"]] = {"gate": n, "green": 12, "mutated_green": 12}
    assert len(survivors) == 6 and checked
    data = dict(verified=checked, native_ids=ids, survivors=survivors)
    (root / "audit.json").write_text(json.dumps(data, indent=2), encoding="utf-8")
    print(
        "verified",
        len(checked),
        "matched IDs",
        len(ids),
        "unique workload survivors",
        len(survivors),
    )


if __name__ == "__main__":
    main()
