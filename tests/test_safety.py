import os
from pathlib import Path
from unittest.mock import patch

from support import LINE, SOURCE, TESTS, Workspace, write

from faultwitness.evidence import run_project
from faultwitness.plan import parse
from faultwitness.storage import encode, location, relative


class Safety(Workspace):
    def test_bad_paths(self):
        for name in (
            "",
            ".",
            "../src",
            "dir/../src",
            "/etc",
            "//server/vol",
            "C:/bad",
            "C:bad",
            "x:alt",
            "foo/",
            "a//b",
            "foo/./x",
            "NUL.py",
            "x. ",
            r"a\b",
            r"\\?\C:\file",
            "x\x00",
        ):
            with self.subTest(name=name), self.assertRaises(ValueError):
                relative(name)
        for directory in ("..", "/tmp", "C:/bad", r"\\server\share", "a/../b"):
            with self.subTest(directory=directory), self.assertRaises(ValueError):
                location(directory, new=True)

    def test_test_target(self):
        for name in (
            "tests/test_units.py",
            "tests/__init__.py",
            "teststuff.py",
            "my_test.py",
            "pkg/tests/n.py",
            "TESTS/test_a.py",
            "../src.py",
        ):
            with self.subTest(name=name):
                self.case["file"] = name
                if name not in self.plan["files"]:
                    self.plan["files"].append(name)
                with self.assertRaises(ValueError):
                    parse(encode(self.plan))

    def test_commands(self):
        for cmd in (
            ["sh", "-c", "dir"],
            ["python", "-m", "unittest", "-h"],
            ["python", "-m", "unittest", "tests.x;echo"],
            "echo",
        ):
            self.check["command"] = cmd
            with self.assertRaises(ValueError):
                parse(encode(self.plan))

    def test_duplicate_keys(self):
        with self.assertRaisesRegex(ValueError, "duplicate"):
            parse('{"schema": 1, "schema": 2}')

    def test_conflict(self):
        write(self.config, self.plan)
        self.out.mkdir()
        sentinel = self.out / "report.md"
        sentinel.write_bytes(b"keep")
        for target in (str(self.out), str(self.root / "output"), str(self.root)):
            with self.subTest(target=target), self.assertRaises((OSError, ValueError)):
                run_project(str(self.root), "plan.json", target)
        self.assertEqual(sentinel.read_bytes(), b"keep")

    def test_links(self):
        linked = Path("linked")
        if os.name == "nt":
            # Use a directory junction so this works without Developer Mode.
            import _winapi

            _winapi.CreateJunction(str(self.root.resolve()), str(linked.absolute()))
        else:
            linked.symlink_to(self.root, target_is_directory=True)
        with self.assertRaises(ValueError):
            location("linked")
        with self.assertRaises(ValueError):
            location("linked/fresh", new=True)
        Path("second.py").hardlink_to(self.source)
        with self.assertRaises(ValueError):
            self.run_plan()
        self.assertEqual(self.source.read_bytes(), SOURCE.encode())

    def test_scratch_drift(self):
        self.inject("from pathlib import Path\n        Path('units.py').write_bytes(b'changed')")
        with self.assertRaisesRegex(ValueError, "modified its inputs"):
            self.run_plan()
        self.assertFalse((self.out / "SHA256.json").exists())
        self.assertFalse(list(self.out.glob("scratch-*")))
        self.assertEqual(self.source.read_bytes(), SOURCE.encode())
        self.tests.write_bytes(TESTS.encode())
        self.out = Path("retry")
        self.expect("CAUGHT")

    def test_bad_patch_apply(self):
        from faultwitness import evidence

        original = evidence.write_new

        def wrong(path, raw):
            if path.name == "units.py":
                raw = b"def size(n): return 4\n"
            original(path, raw)

        with (
            patch.object(evidence, "write_new", wrong),
            self.assertRaisesRegex(ValueError, "scratch"),
        ):
            self.run_plan()
        self.assertFalse(list(self.out.glob("scratch-*")))

    def test_line_numbers_in_source(self):
        self.source.write_bytes(
            b"# notes\f\n"
            + SOURCE.replace("    return", "    if n < 0:\n        return -1\n    return").encode()
        )
        self.case.update(before="        return -1", after="        return -2")
        self.expect("NOT_REACHED")

    def test_line_numbers_in_test(self):
        self.check["assertion"] = "        self.assertEqual(value > 0, True)"
        data = "# page\f\n" + TESTS.replace(LINE, self.check["assertion"] + "\n" + LINE)
        self.tests.write_bytes(data.encode())
        self.expect("INCONCLUSIVE")

    def test_encoding_cookie(self):
        self.tests.write_bytes(b"# coding: unicode_escape\n# page\\n# end\n" + TESTS.encode())
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            self.run_plan()

    def test_encoding_cookie_after_cr(self):
        self.tests.write_bytes(b"\r# coding: unicode_escape\n# page\\n# end\n" + TESTS.encode())
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            self.run_plan()

    def test_nested_assertion(self):
        outer = "        self.assertEqual(value > 0, True, value > 4 and inner(value, 4))"
        self.check["assertion"] = outer
        self.tests.write_bytes(
            TESTS.replace(LINE, "        inner = self.assertEqual\n" + outer).encode()
        )
        self.expect("INCONCLUSIVE")
