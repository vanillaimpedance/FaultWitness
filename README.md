# FaultWitness

**Would this test catch a report from the wrong run?**

A title check can pass even when the report belongs to yesterday's job. Add `self.assertIsNone(stale)` to check that the wrong run is rejected. FaultWitness changes one line in a disposable copy and records whether the exact `unittest` assertion you chose catches that defect. It runs the original, the mutation and a fresh restored copy twice. You can check the evidence offline.

[По-русски](docs/QUICKSTART_RU.md) · [Write a plan](docs/CONFIG.md) · [Read a verdict](docs/VERDICTS.md) · [Experiments](docs/EXPERIMENTS.md) · [Security](SECURITY.md)

## Try it

Use CPython 3.11+ in a fresh virtual environment. Download the wheel named `faultwitness-0.1.1-py3-none-any.whl` from [GitHub Releases](https://github.com/vanillaimpedance/FaultWitness/releases) and verify it against the release checksum. From a directory containing that wheel, run each command separately. The demo deliberately exits **1** on the third command because three weak checks let faults through. Continue with `verify`.

```sh
python -m pip install --no-index --no-deps faultwitness-0.1.1-py3-none-any.whl
python -m faultwitness init demo
python -m faultwitness run demo --config plan.json --out evidence
python -m faultwitness verify evidence
python -m faultwitness report evidence
```

From a source checkout, use `python -m pip install .` for the first command. Building needs setuptools. Runtime uses only the standard library, with no service, API key, model or telemetry.

```text
receipt/weak: SURVIVED
receipt/strong: CAUGHT
cutoff/weak: SURVIVED
cutoff/strong: CAUGHT
sharing/weak: SURVIVED
sharing/strong: CAUGHT
Caught among eligible checks: 3/6
```

These are **three faults** tried with two checks each. The weak set catches 0/3 and the strong set catches 3/3 on the same cases. A useful red result looks like this in both rounds.

| Phase | Observed |
| --- | --- |
| Baseline | Code 0. A stale report is rejected. |
| Mutant | Code 1. The declared `assertIsNone(stale)` fails after the changed line runs. |
| Restored | Code 0. Fresh original bytes reject the stale report again. |

A red **baseline** is useful too. It exposes a problem before the edit and prevents a false detection. Use `python -m faultwitness run demo --config plan.json --label strong --out evidence-strong` to gate just the strong checks. Use a new output directory every time.

## Use it on your code

Try a [complete example with an exclusive upper bound](docs/BOUNDARY.md). Both rules accept hour 11. A single assertion at hour 12 catches an extra hour of access.

Start from [the example plan](src/faultwitness/example/plan.json). Choose a trusted, standard-library-only project and list its inputs. Define a requirement, a unique whole-line replacement, a test ID and the exact assertion. Inspect `report.md` or `report.json`. The JSON names the observation files and includes the diff. `verify` reconstructs the plan and verdicts from the bundle without running the project.

| `run` exit | Meaning |
| --- | --- |
| 0 | All selected checks caught the fault. |
| 1 | At least one survived. All checks were eligible. |
| 2 | Some checks lack decisive evidence, or command-line usage was invalid. |
| 3 | Invalid plan, unsafe path, incomplete or inconsistent evidence, or I/O error. |

A valid bundle can describe a failed experiment. `verify` and `report` return 0 for consistent evidence, regardless of quality. Preserve the exit code of `run` in CI.

## Where it fits

[falsegreen](https://github.com/vinicq/falsegreen) scans test structure and links to a separate semantic review tool. [mutmut](https://mutmut.readthedocs.io/en/latest/) generates Python mutants and selects relevant tests. [Stryker](https://stryker-mutator.io/docs/mutation-testing-elements/mutant-states-and-metrics/) distinguishes uncovered and invalid mutants and counts timeouts as detected. FaultWitness focuses on a hand-written requirement violation, a named assertion and two matched control runs per round. Timeouts never earn credit here.

The first adapter observes a physical line on the test thread and a direct assertion call in a synchronous method. Reaching a line does not establish which operands ran, whether a change is behaviorally distinct, or whether your expected answer is correct. Two matching rounds can still miss intermittent failures. Results cover only the selected scenarios.

**Run trusted code only.** Copies and private environment directories do not block access to the machine or network. Bundles contain source and may contain sensitive logs. Read [SECURITY.md](SECURITY.md) before sharing.

## Development

[Contributing](CONTRIBUTING.md) covers tests, building and deliberately breaking the tool. Future work includes richer patch formats and other test adapters. Only the documented `unittest` path is supported in 0.1.1. [MIT license](LICENSE).
