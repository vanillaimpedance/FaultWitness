# Does a pass expire on time?

A pass covers whole hours in `[10, 12)`. List the allowed hours before running a test. They are 10 and 11. At 12 the answer must be false. Changing `< stop` to `<= stop` grants an extra hour.

Use a clean working directory with FaultWitness installed. Create `passes/tests/`, add an empty `passes/tests/__init__.py` and save the following three files as UTF-8 without a BOM. Keep the indentation.

## `passes/hours.py`

```python
def active(hour, start, stop):
    return start <= hour < stop
```

## `passes/tests/test_pass.py`

```python
import unittest

from hours import active


class Pass(unittest.TestCase):
    def test_weak(self):
        self.assertTrue(active(11, 10, 12))

    def test_strong(self):
        self.assertTrue(active(11, 10, 12))
        self.assertFalse(active(12, 10, 12))
```

## `passes/plan.json`

```json
{
  "schema": 1,
  "timeout": 5,
  "files": ["hours.py", "tests/__init__.py", "tests/test_pass.py"],
  "cases": [{
    "id": "upper",
    "requirement": "A pass covers whole hours from start inclusive to stop exclusive.",
    "file": "hours.py",
    "before": "    return start <= hour < stop",
    "after": "    return start <= hour <= stop",
    "reach": "line",
    "checks": [{
      "label": "weak",
      "command": ["python", "-m", "unittest", "tests.test_pass.Pass.test_weak"],
      "test": "tests.test_pass.Pass.test_weak",
      "assertion": "        self.assertTrue(active(11, 10, 12))"
    }, {
      "label": "strong",
      "command": ["python", "-m", "unittest", "tests.test_pass.Pass.test_strong"],
      "test": "tests.test_pass.Pass.test_strong",
      "assertion": "        self.assertFalse(active(12, 10, 12))"
    }]
  }]
}
```

## Check the difference first

Inside `passes/`, run these commands. Both tests should pass. The second command compares the original and faulty rules to the list of allowed hours, independently of the tool. Only hour 12 should differ, with `(12, False, False, True)`.

```sh
python -m unittest -v tests.test_pass
python -c "print([(h, h in {10, 11}, 10 <= h < 12, 10 <= h <= 12) for h in range(9, 14)])"
```

Return to the parent of `passes/`. Run the commands separately. Expect exit codes 1, 0, 0 and 0.

```sh
python -m faultwitness run passes --config plan.json --out pair
python -m faultwitness verify pair
python -m faultwitness report pair
python -m faultwitness run passes --config plan.json --label strong --out fixed
```

`upper/weak` survives because 11 is valid under either rule. `upper/strong` keeps that check and adds just the assertion at 12. Look in `pair/trial-0008.json` and `pair/trial-0011.json`. Both mutant runs should show one `AssertionError` at `test_strong`, line 12, with `True is not false`. The baseline and restored runs on either side must pass. The last command gates just the stronger test. The production file stays unchanged.

For your own [trusted project](../SECURITY.md), pick a known bad edit and an input where the correct answer is clear. Replace the [file list, edit, test IDs and assertions](CONFIG.md) together. Use fresh output names. A surviving edit alone cannot show whether two implementations behave differently.
