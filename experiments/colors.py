"""Optional offline holdout against an installed, pinned CPython colorsys."""

import hashlib
import json
import sys
import sysconfig
import tempfile
from pathlib import Path

from faultwitness.evidence import run_project, verify

# CPython df793163d5821791d4e7caf88885a2c11a107986, after LF normalization.
EXPECTED = "65e3dfbf7bad61d4d7d7731a69dd7e75a347fd350d91327a51010a94e6fd2f1d"
TESTS = """import unittest
from sample import hsv_to_rgb


class Paint(unittest.TestCase):
    def test_energy(self):
        pixel = hsv_to_rgb(0.5, 1, 1)
        self.assertEqual(sum(pixel), 2)

    def test_pixel(self):
        pixel = hsv_to_rgb(0.5, 1, 1)
        self.assertEqual(pixel, (0, 1, 1))
"""


def case(lines, sector, methods):
    start = lines.index(f"    if i == {sector}:")
    before = lines[start + 1]
    a, b, c = before.split("return ")[1].split(", ")
    checks = []
    for method in methods:
        name = f"tests.test_paint.Paint.test_{method}"
        assertion = TESTS.split(f"def test_{method}", 1)[1].splitlines()[2]
        checks.append(
            {
                "label": method,
                "command": ["python", "-m", "unittest", name],
                "test": name,
                "assertion": assertion,
            }
        )
    return {
        "id": f"sector-{sector}",
        "requirement": "Cyan keeps its channel order.",
        "file": "sample.py",
        "before": before,
        "after": f"        return {c}, {b}, {a}",
        "reach": "line",
        "checks": checks,
    }


def main():
    source = (
        (Path(sysconfig.get_path("stdlib")) / "colorsys.py").read_bytes().replace(b"\r\n", b"\n")
    )
    if hashlib.sha256(source).hexdigest() != EXPECTED:
        raise SystemExit("Use a CPython installation with the pinned colorsys.py (e.g. 3.14.2).")
    lines = source.decode().splitlines()
    plan = {
        "schema": 1,
        "timeout": 5,
        "files": ["sample.py", "tests/__init__.py", "tests/test_paint.py"],
        "cases": [case(lines, 3, ("energy", "pixel")), case(lines, 5, ("pixel",))],
    }
    expected = ["SURVIVED", "CAUGHT", "NOT_REACHED"]
    print("Predicted:", expected, flush=True)
    with tempfile.TemporaryDirectory(dir=".") as name:
        project = Path(name)
        (project / "tests").mkdir()
        (project / "sample.py").write_bytes(source)
        (project / "tests/__init__.py").touch()
        (project / "tests/test_paint.py").write_text(TESTS, encoding="utf-8")
        (project / "plan.json").write_text(json.dumps(plan), encoding="utf-8")
        run_project(project.name, "plan.json", sys.argv[1])
    report = verify(sys.argv[1])
    actual = [row["verdict"] for row in report["rows"]]
    print("Observed:", actual)
    if actual != expected or report["exit"] != 2 or report["eligible"] != 2:
        raise SystemExit("Unexpected holdout outcome")


if __name__ == "__main__":
    main()
