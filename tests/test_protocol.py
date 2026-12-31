import json
import os
import subprocess
import sys
import time
from pathlib import Path
from unittest.mock import patch

from support import BEFORE, LINE, SOURCE, TESTS, Workspace, read

from faultwitness.evidence import verify


class Protocol(Workspace):
    def test_utf8_report(self):
        self.case["requirement"] = "Четыре единицы • 四"
        self.source.write_bytes(SOURCE.rstrip().encode())
        result = self.run_plan()
        self.assertIn("\\ No newline at end of file\n+", result["rows"][0]["patch"]["diff"])
        for args, file in [([], "report.md"), (["--json"], "report.json")]:
            output = subprocess.check_output(
                [sys.executable, "-B", "-m", "faultwitness", "report", str(self.out), *args],
                env=dict(os.environ, PYTHONIOENCODING="ascii"),
                timeout=15,
            )
            self.assertEqual(output, (self.out / file).read_bytes())

    def test_comparison(self):
        from faultwitness.verdicts import comparison

        matrix = [
            {"case": "pair", "label": "a", "verdict": "SURVIVED"},
            {"case": "pair", "label": "b", "verdict": "CAUGHT"},
            {"case": "new", "label": "b", "verdict": "CAUGHT"},
            {"case": "lost", "label": "a", "verdict": "CAUGHT"},
            {"case": "lost", "label": "b", "verdict": "TIMEOUT"},
        ]
        self.assertEqual(
            comparison(matrix),
            {"common": ["pair"], "other_cases": ["lost", "new"], "caught": {"a": 0, "b": 1}},
        )

    def test_exact(self):
        self.source.write_bytes(SOURCE.replace("\n", "\r\n").encode())
        self.expect("CAUGHT")
        trials = [read(self.out / f"trial-{i:04d}.json") for i in range(1, 7)]
        self.assertEqual([x["exit"] for x in trials], [0, 1, 0] * 2)
        original = trials[0]["before"]
        for trial in trials:
            actual = trial["before"]
            delta = [name for name in actual if actual[name] != original[name]]
            self.assertEqual(delta, ["units.py"] if trial["exit"] else [])
            self.assertEqual(trial["receipt"]["result"]["ran"], 1)
        self.assertEqual(trials[1]["receipt"]["result"]["failures"][0]["test"], self.check["test"])

    def test_baseline(self):
        self.inject("value += 1")
        self.expect("BASELINE_FAIL")

    def test_restored(self):
        self.inject("import os\n        value += int(os.getenv('INJECT'))")
        with self.phases({2, 5}):
            self.expect("RESTORE_FAIL")

    def test_flaky(self):
        self.inject("import os\n        value += int(os.getenv('INJECT'))")
        with self.phases({5}):
            self.expect("INCONCLUSIVE")

    def test_weak(self):
        self.check["assertion"] = "        self.assertTrue(value > 0)"
        self.tests.write_text(TESTS.replace(LINE, self.check["assertion"]), encoding="utf-8")
        self.expect("SURVIVED")

    def test_empty(self):
        self.tests.write_text(
            TESTS + "\ndef load_tests(loader, tests, pattern):\n    return unittest.TestSuite()\n",
            encoding="utf-8",
        )
        self.check["command"][-1] = "tests.test_units"
        self.expect("INCONCLUSIVE")
        self.assertEqual(read(self.out / "trial-0001.json")["receipt"]["result"]["ran"], 0)

    def test_skip(self):
        self.inject("self.skipTest('not available')")
        self.expect("INCONCLUSIVE")
        self.assertEqual(len(read(self.out / "trial-0001.json")["receipt"]["result"]["skipped"]), 1)

    def test_other_test_fails(self):
        self.check["command"].append("tests.test_units.Units.test_neighbor")
        self.tests.write_text(
            TESTS + "\n    def test_neighbor(self):\n        self.assertEqual(size(3), 4)\n",
            encoding="utf-8",
        )
        self.expect("INCONCLUSIVE")

    def test_other_assertion(self):
        self.inject("self.assertTrue(value < 5)")
        self.expect("INCONCLUSIVE")

    def test_missing_assertion(self):
        self.check["assertion"] = "        self.assertEqual(value, 23)"
        self.expect("INCONCLUSIVE")

    def test_wrong_test_reaches(self):
        self.check["command"].append("tests.test_units.Units.test_neighbor")
        self.tests.write_text(
            TESTS.replace("value = size(3)", "value = 4")
            + "\n    def test_neighbor(self):\n        size(3)\n",
            encoding="utf-8",
        )
        self.expect("NOT_REACHED")

    def test_fixture_only(self):
        self.tests.write_text(
            TESTS.replace("value = size(3)", "value = self.n")
            + "\n    def setUp(self):\n        self.n = size(3)\n",
            encoding="utf-8",
        )
        self.expect("NOT_REACHED")

    def test_trace_removed(self):
        self.inject("import sys\n        sys.settrace(None)")
        self.expect("INCONCLUSIVE")

    def test_invalid(self):
        for i, (src, after) in enumerate(
            (
                (SOURCE + SOURCE, "    return 0"),
                (SOURCE.replace("n + 1", "n - 1"), "    return n"),
                (SOURCE, "    return ("),
                (SOURCE, BEFORE),
                (SOURCE, BEFORE + " # cosmetic"),
            )
        ):
            with self.subTest(i=i):
                self.source.write_bytes(src.encode())
                self.case["after"] = after
                self.out = Path(f"out-{i}")
                self.expect("INVALID_MUTATION")
                self.assertFalse(list(self.out.glob("trial-*")))

    def test_exit_unknown(self):
        self.case["after"] = "    return __import__('os')._exit(17)"
        self.expect("RUNNER_ERROR")
        self.assertEqual(read(self.out / "trial-0002.json")["exit"], 17)

    def test_exception(self):
        self.case["after"] = "    raise RuntimeError('oops')"
        self.expect("RUNNER_ERROR")

    def test_product_assertion(self):
        self.case["after"] = "    raise AssertionError('not the check')"
        self.expect("INCONCLUSIVE")

    def test_timeout(self):
        self.plan["timeout"] = 1.5
        self.case["after"] = "    return __import__('time').sleep(30)"
        self.expect("TIMEOUT")
        self.assertIsNone(read(self.out / "trial-0002.json")["receipt"])
        self.assertEqual(read(self.out / "trial-0003.json")["exit"], 0)

    def test_descendants(self):
        marker = Path("unexpected").resolve()
        program = f"import time, pathlib; time.sleep(2); pathlib.Path({str(marker)!r}).touch()"
        self.inject(
            "import subprocess, sys, time\n        if value == 5:\n"
            f"            subprocess.Popen([sys.executable, '-I', '-c', {program!r}])\n"
            "            time.sleep(30)"
        )
        self.plan["timeout"] = 1.5
        self.expect("TIMEOUT")
        time.sleep(2.2)
        self.assertFalse(marker.exists())

    def test_profile(self):
        self.inject(
            "import os, pathlib\n        self.assertNotIn('FAKE_CREDENTIAL', os.environ)\n"
            "        home = pathlib.Path(os.environ['HOME'])\n"
            "        self.assertEqual(home.parent, pathlib.Path.cwd().parent)\n"
            "        self.assertEqual(os.environ['TMP'], str(home))\n"
            "        (home / 'db').touch(exist_ok=False)"
        )
        with patch.dict(os.environ, {"FAKE_CREDENTIAL": "no inheritance"}):
            self.expect("CAUGHT")

    def test_demo_cli(self):
        def command(*args, expected=0):
            p = subprocess.run(
                [sys.executable, "-B", "-m", "faultwitness", *args],
                capture_output=True,
                timeout=100,
            )
            self.assertEqual(p.returncode, expected, p.stdout + p.stderr)
            return p.stdout

        command("init", "demo")
        command("init", "demo", expected=3)
        command("run", "demo", "--config", "plan.json", "--out", "bundle", expected=1)
        command("verify", "bundle")
        data = json.loads(command("report", "bundle", "--json"))
        self.assertEqual(data, verify("bundle"))
        self.assertEqual((data["caught"], data["eligible"]), (3, 6))
        self.assertEqual([row["verdict"] for row in data["rows"]], ["SURVIVED", "CAUGHT"] * 3)
        command("run", "demo", "--config", "plan.json", "--out", "bundle", expected=3)
        command("run", "demo", "--config", "plan.json", "--label", "strong", "--out", "strong")
        self.assertEqual(verify("strong")["caught"], 3)
