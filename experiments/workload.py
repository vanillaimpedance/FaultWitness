"""Fixed synthetic workload for both versions, no project imports."""

from pathlib import Path


def fixture(root):
    root = Path(root)
    (root / "tests").mkdir(parents=True)
    (root / "tests/__init__.py").write_bytes(b"")
    src = ""
    tests = "import unittest, gate\nclass Gate(unittest.TestCase):\n"
    for i in range(12):
        src += f"def f{i}(age):\n    return age >= 18  # gate {i}\n"
        tests += (
            f"    def test_{i}(self):\n        value = gate.f{i}({18 + i % 2})\n"
            f"        self.assertTrue(value)  # gate {i}\n"
        )
    (root / "gate.py").write_bytes(src.encode())
    (root / "tests/test_gate.py").write_bytes(tests.encode())
