# Reproducing the experiments

Run the [quickstart](../README.md#try-it) first. Predictions are encoded in `tests/test_protocol.py`. Use fresh output names on each run. Each row below has two baseline, mutant and restored triples per check.

| Fault | Independent expectation | Weak check | Strong check |
| --- | --- | --- | --- |
| Accept a report from a different run | Run 8 must reject run 7 even with the same title | Current title still matches | Stale report must be absent |
| Ignore receipt time | At time 10 only `open` is available, even after adding and revising delayed or embargoed bulletins | `open` is present | Three identical lists, each containing only `open` |
| Allow either sharing condition | Truth table for 00, 01, 10, 11 is false, false, false, true | Both true works | All four combinations agree |

On Windows with CPython 3.14.2 the weak checks survived 3/3, and the strong checks caught 3/3. There were 36 observed phases. This small, deliberately chosen sample cannot estimate defect detection in a different project.

## Separate implementation

`experiments/colors.py` uses the locally installed [CPython colorsys module at df79316](https://github.com/python/cpython/blob/df793163d5821791d4e7caf88885a2c11a107986/Lib/colorsys.py) under the [PSF license](https://github.com/python/cpython/blob/df793163d5821791d4e7caf88885a2c11a107986/LICENSE). The script checks the SHA-256 after LF normalization before making a temporary copy. It requires the exact source available in CPython 3.14.2. No CPython code is bundled with FaultWitness. Keep the resulting evidence local.

```sh
python experiments/colors.py evidence-colors
python -m faultwitness verify evidence-colors
```

Cyan at HSV (0.5, 1, 1) must have RGB (0, 1, 1). Swapping the outer channels preserves their sum and changes the pixel. A change in the unused fifth numbered sector (index 5) should have no line hit. Predictions and observations agreed in order, `SURVIVED`, `CAUGHT`, `NOT_REACHED`. The underlying run returned 2, with one detection among two eligible checks. The experiment script returns 0 when all three predictions match. This checks a single function with our own tests, without running the upstream test suite.

## Testing FaultWitness itself

From a clean source checkout with the wheel installed, run the following commands.

```sh
python -m unittest discover -s tests -v
python experiments/self_check.py
```

The suite includes failing and missing controls, skipped and empty tests, syntax errors, timeouts with descendants, misleading line numbers, nested assertions, altered bundles and repeated runs. One test injects an environment difference only on both restored phases. Another injects it just once. The former yields `RESTORE_FAIL` and the latter `INCONCLUSIVE`.

The second command starts with six passing control tests. It changes a disposable copy of FaultWitness for each trial, then requires a failure from the designated regression test. It refuses to count an import or syntax error as a successful rejection. The last step reruns all six tests on fresh originals.

| Deliberate change | Witness |
| --- | --- |
| Accept a stale receipt | `test_receipt_identity` |
| Accept exit 0 despite a recorded unittest error | `test_error_exit` |
| Misclassify timeouts | `test_timeout` |
| Run unchanged bytes as the mutant | `test_exact` |
| Give credit for hitting another line | `test_line_numbers_in_source` |
| Ignore the configured assertion site | `test_missing_assertion` |

The implementation and examples are original. No model or external data service is needed to reproduce these results.
