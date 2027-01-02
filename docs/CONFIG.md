# Writing a schema 1 plan

These restrictions cover manual run and generate. For automatic scan see [protocol 2](SCAN.md).

Start in the parent directory of the project. Set `--config` relative to the project. Select a new `--out` outside it, with an existing parent. All CLI paths are local and relative to the current directory except `--config`. The project itself must be a named subdirectory. Directory names can contain spaces and Unicode. Use `/` in JSON. Absolute paths, parent traversal, Windows device paths and links are refused.

The following complete `one.json` works inside the project created by `init demo`.

```json
{
  "schema": 1,
  "timeout": 5,
  "files": ["desk.py", "tests/__init__.py", "tests/test_desk.py"],
  "cases": [{
    "id": "sharing",
    "requirement": "Sharing requires both permission and consent.",
    "file": "desk.py",
    "before": "    return permitted and consent",
    "after": "    return permitted or consent",
    "reach": "line",
    "checks": [{
      "label": "strong",
      "command": ["python", "-m", "unittest", "tests.test_desk.Desk.test_sharing_strong"],
      "test": "tests.test_desk.Desk.test_sharing_strong",
      "assertion": "        self.assertEqual(table, [False, False, False, True])"
    }]
  }]
}
```

```sh
python -m faultwitness run demo --config one.json --out evidence-one
python -m faultwitness report evidence-one --json
```

### Inputs

- Use UTF-8 without a BOM. The object keys above are required and exhaustive. `timeout` is per process, in seconds, greater than zero and at most 600. Lists must be nonempty. IDs and labels start with an ASCII letter or digit, then use letters, digits, underscores or hyphens up to 48 characters total. They are unique ignoring case within their list.
- `files` lists all and only the Python modules needed by the tests, including package initializers. Use importable paths rooted at the project, with `tests/__init__.py`. Place tests in `tests/`. Native dependencies, installed packages, external data files and discovery flags are outside this adapter. Input files are frozen once before any check runs.
- `file` names a production module in `files`. Conventional test paths are refused. Each patch replaces exactly one physical line, including indentation, excluding the line ending. Keep the same indentation. Use one assignment, expression, return or raise statement. Avoid continued expressions, compound statements and changing comments alone. The result must compile and change the syntax tree. Check the effect independently.
- `reach` must be `line`. The adapter traces a CPython line event from the specified file during the named test method, before the assertion call. Module imports before the method, other tests, setup, teardown, worker threads and child processes cannot supply that evidence. Use a separate line for the operation of interest. Short-circuiting can skip part of a line.
- `command` describes the adapter invocation. Its fixed prefix is `["python", "-m", "unittest"]` followed by explicit `tests.*` dotted names. The driver invokes its own isolated CPython worker and passes the names to `unittest.defaultTestLoader`. There is no shell or arbitrary command mode. The test ID must identify a single synchronous method in a top-level class. Prefer just that method in the command.
- `assertion` is an exact, unique, single-line statement directly in that method. Supported calls are `self.assertEqual`, `assertTrue`, `assertFalse`, `assertIs`, `assertIsNone`, `assertIn` and `assertNotEqual` on `self`. Use an ordinary `unittest.TestCase` with no custom assertion machinery. The adapter checks the call's code and source span. Missing location information or an unsupported statement cannot earn a detection.
- Add cases for different faults. Add checks with distinct labels to compare tests on the same fault. `--case sharing` and `--label strong` select a subset. Keep all comparison inputs in a single plan and use a single unfiltered run to compare sets.

See [the full plan](../src/faultwitness/example/plan.json) and [verdict rules](VERDICTS.md).
