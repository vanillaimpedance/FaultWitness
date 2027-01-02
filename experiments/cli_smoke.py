"""Check both adapters through the installed entry point without PYTHONPATH."""

import json
import os
import subprocess
import sys
from pathlib import Path

# Reports include paths and test data outside the host console code page.
# Keep the acceptance harness output UTF-8 rather than failing while logging.
if hasattr(sys.stdout, "reconfigure") and not sys.stdout.isatty():
    sys.stdout.reconfigure(encoding="utf-8", errors="backslashreplace")


def command(root, *args):
    p = subprocess.run(
        ["faultwitness", *args], cwd=root, capture_output=True, timeout=120, check=False
    )
    print(p.stdout.decode("utf8"), flush=True)
    assert p.returncode == 0, (p.returncode, p.stderr)
    return p.stdout.decode("utf8")


def main():
    assert "PYTHONPATH" not in os.environ
    for adapter in ("pytest", "unittest"):
        root = Path(sys.argv[1]).absolute() / adapter
        root.mkdir(parents=True)
        (root / "src").mkdir()
        (root / "src/gate.py").write_bytes(b"def f(x):\n    return x >= 18\n")
        if adapter == "pytest":
            test = """import pytest
from gate import f
@pytest.mark.parametrize('age', [18, 19])
def test_gate(age):
    try:
        assert f(age)
    finally:
        pass
"""
        else:
            test = """import unittest
from gate import f
class Gate(unittest.TestCase):
    def test_strong(self): self.assertTrue(f(18))
    def test_weak(self): self.assertTrue(f(19))
"""
        (root / "test_gate.py").write_bytes(test.encode())
        text = command(
            root, "scan", ".", "--operator", "boundary", "--mode", "strict", "--jobs", "2"
        )
        folder = Path(text.split("Report | ")[1].splitlines()[0]).parent
        command(root, "verify", str(folder))
        report = json.loads((folder / "report.json").read_bytes())
        assert report["adapter"] == adapter
        assert report["detected"] == 1 and len(report["tests"]) == 2
        print(adapter, [(t["id"], t["status"], t["trace"]) for t in report["tests"]])
        print(report["rows"][0]["pairs"])


if __name__ == "__main__":
    main()
