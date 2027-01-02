# FaultWitness

**Do your tests actually catch failures?** FaultWitness makes deliberate Python source changes, reruns selected tests and verifies the baseline → mutation → restored evidence. It is a local, dependency-free CLI with an offline HTML report.

**Public beta 0.2.0b1.** This preview expands the stable manual-plan tool into project-level scans for unittest and pytest. The [stable v0.1.1 release](https://github.com/vanillaimpedance/FaultWitness/releases/tag/v0.1.1) remains available. Full external acceptance is ongoing; this is not a security sandbox or a 1.0 release.

[По-русски](docs/QUICKSTART_RU.md) · [Scan protocol and limits](docs/SCAN.md) · [Schema 1 plans](docs/CONFIG.md) · [Old verdicts](docs/VERDICTS.md) · [Security](SECURITY.md) · [Acceptance](docs/ACCEPTANCE.md)

## What it checks

- **Baseline:** confirm the original tests execute, identify their source and record coverage.
- **Mutation:** introduce one controlled, syntactically valid source change and run the relevant tests.
- **Restoration:** run the original code again and record the result.
- **Evidence:** detected, surviving, untested and inconclusive changes remain distinguishable; verification checks the saved evidence for consistency.

See [validation and limitations](docs/VALIDATION.md) for the actual external Roman experiment and local regression results.

## Start with a trusted project

Use the project's virtual environment with its own test dependencies. The target is CPython 3.11 through 3.14 on Linux and Windows. Consult the local acceptance matrix for actual runs. The wheel has no runtime dependencies. Install pytest separately for pytest suites.

```sh
python -m pip install --no-index --no-deps /path/to/faultwitness-0.2.0b1-py3-none-any.whl
faultwitness scan .
```

Open the printed index.html directly. Every run gets a new directory below faultwitness-report. Expand a mutation, read the diff and run its command from the same project. Keep the entire directory for verification. It contains sensitive code. A scratch copy cannot isolate arbitrary code from your computer or network.

```sh
faultwitness scan ./project --mode quick
faultwitness scan . --mode strict --jobs 2 --timeout 90 --out results
faultwitness scan . --adapter unittest --native-args '["discover","-s","tests"]'
faultwitness scan . --no-cache --adapter pytest --exclude 'fixtures/generated/*'
faultwitness scan . --mode strict --timeout 90 --resume results/RUN_ID
faultwitness verify results/RUN_ID
faultwitness report results/RUN_ID --json
```

Exit 0 means every assessed change was detected with no outstanding gaps in the chosen scope. Exit 1 means at least one confirmed survivor. Exit 2 marks a partial result. Exit 3 means the analysis could not complete. An interrupted scan exits 130. Verification has separate semantics and returns 0 for consistent evidence, including evidence of surviving changes or a failed original control. A failed discovery now stops before mutation trials, and the report separates planned, attempted and unattempted mutations. See [native identity](docs/native-identity.md), [preflight](docs/PREFLIGHT.md) and [external corpus v2](experiments/README_CORPUS_V2.md).

## Reproduce the original experiment

```sh
faultwitness init demo
faultwitness run demo --config plan.json --out evidence
faultwitness verify evidence
faultwitness report evidence --json
faultwitness generate demo --file desk.py --function visible --auto-tests --out selected.json
faultwitness run demo --config selected.json --out subset
```

The example plan deliberately returns 1 with three caught and three surviving pairs. Check labels in the generated file before filtering. The manual schema 1 protocol retains its original pair-level meanings. The deprecated prototype is available via `scan --legacy`. Use the default scan for project-level conclusions. See [the boundary example](docs/BOUNDARY.md).

## Development

Build locally with setuptools 77+ or a PEP 517 frontend. Use a clean wheel install, then `python -m unittest discover -s tests -v` and `python experiments/self_check.py`. See [the MIT license](LICENSE).
