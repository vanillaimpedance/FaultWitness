import contextlib
import io
import unittest

from support import METHOD, Workspace, read

from faultwitness.cli import main
from faultwitness.evidence import run_project, verify
from faultwitness.generate import generate


class Generator(Workspace):
    def draft(self):
        return generate(str(self.root), "units.py", "size", [METHOD], "draft.json")

    def test_roundtrip(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(main(["init", "demo"]), 0)
            self.assertEqual(
                main(
                    [
                        "generate",
                        "demo",
                        "--file",
                        "desk.py",
                        "--function",
                        "may_share",
                        "--test",
                        "tests.test_desk.Desk.test_sharing_weak",
                        "--test",
                        "tests.test_desk.Desk.test_sharing_strong",
                    ]
                ),
                0,
            )
        data = run_project("demo", "generated.json", "bundle")
        self.assertEqual([r["verdict"] for r in data["rows"]], ["SURVIVED", "CAUGHT"])
        self.assertEqual(verify("bundle"), data)

    def test_positions(self):
        source = (
            'raise RuntimeError("never import")\r\ndef size(я):\r\n'
            "    return (я + 1) <= 4 and True  # + False\r\n"
            "def other(): return False\r\n"
        )
        self.source.write_bytes(source.encode())
        cases, skipped = self.draft()
        self.assertFalse(skipped)
        before = source.splitlines()[2]
        self.assertEqual(
            [c["after"] for c in cases],
            [
                before.replace(x, y, 1)
                for x, y in [("+", "-"), ("<=", "<"), ("and", "or"), ("True", "False")]
            ],
        )
        self.assertEqual(self.source.read_bytes(), source.encode())

    def test_duplicate(self):
        self.source.write_text("def size(n):\n    return n + 1\ndef other(n):\n    return n + 1\n")
        with self.assertRaisesRegex(ValueError, "matched 2"):
            self.draft()
        self.assertFalse((self.root / "draft.json").exists())

    def test_ambiguous_assertion(self):
        self.inject("self.assertTrue(value)")
        with self.assertRaisesRegex(ValueError, "found 2"):
            self.draft()

    def test_exclusive(self):
        self.draft()
        path = self.root / "draft.json"
        original = read(path)
        with self.assertRaises(FileExistsError):
            self.draft()
        self.assertEqual(read(path), original)


if __name__ == "__main__":
    unittest.main()
