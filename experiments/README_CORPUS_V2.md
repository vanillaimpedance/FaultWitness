# External corpus v2 (static preparation, not acceptance)

The 16 archive identities and native commands in `corpus.json` are frozen RC3 evidence. Do not edit them or retrospectively reinterpret the RC3 receipts. `corpus-v2.json` preserves those identities and records a separate prepared environment; every project remains `PREPARED_NOT_EXECUTED` or `BLOCKED_NO_TESTS`. This is a dependency lock, not a passing mutation experiment.

## Target and evidence

The only environment locked here is Linux x86_64, CPython 3.12.3, Ubuntu 24.04/glibc 2.39. Other OS/Python targets require separate locks and real test runs. All 16 original sdist hashes were checked against the exact frozen archive and official PyPI release metadata. All 56 selected wheels (32,576,458 bytes) were downloaded from official `files.pythonhosted.org` and compared byte-for-byte, by SHA-256 and length, to the releases' official metadata; package names and versions were also checked using each wheel's root `.dist-info/METADATA`. An independent static check found 78 active wheel dependency edges, all satisfied by the corresponding exact target-version locks. The verifier is deliberately fail-closed and its eight controls pass. None of these static checks executes the third-party source, proves that runtime setup will succeed, or claims a native test/mutation result.

Each project entry has:

- `native_argv`: exact previous command as an argv vector, including `python -m <framework>`; use `native_spec.framework` and `native_spec.args` explicitly (no `auto`, inferred framework, shell, or broader discovery).
- `direct_test_requirements`, `build_requirements`, `dependency_evidence`: the input requirement rationale and source provenance, with historical-control vs upstream distinctions.
- `build_lock`, `test_runtime_lock`: mappings of normalized package names to exact versions, extras, dependency reasons and the chosen wheel filename. Each wheel filename resolves uniquely through `wheel-lock-v2.json` to an official URL, SHA-256, byte length and release metadata URL. Install only that project's locks, not the union of all wheels (multiple versions exist for pytest/packaging/attrs/setuptools-scm). Use explicit filenames; never allow a resolver to select arbitrary newest wheels.
- `status`, `test_files_audit`, `original_registry_sha256`: a non-passing preparation state; the source-file audit count is not a collected test count.

## Offline guest recipe

Use only an independently verified disposable isolated guest with no network, no host shares/credentials, read-only verified inputs, bounded resources, and clean baseline/candidate/installation source trees. Never invoke these package installations on a normal host or venv alone. The following are argument lists to the guest runner, not authorization to run arbitrary commands:

1. Verify the original archive SHA and every selected wheel SHA/length against the lock. Refuse missing or mismatched inputs and `BLOCKED_NO_TESTS` before any import. Use `verify_corpus_v2.py` for full archive/metadata audit from a prepared artifact bundle. It performs text/ZIP inspection only. Python wheel closure validation is separate, in `verify-wheel-dependencies.py`, which uses an already trusted `packaging` installation for marker evaluation.
2. In guest create a new venv with `python3 -m venv --without-pip <venv>`. Bootstrap from the exact pinned pip wheel via temporary `PYTHONPATH=<absolute wheel path>` and `<venv>/bin/python -m pip install --no-index --no-deps <pip wheel>`. Clear that temporary `PYTHONPATH` immediately. Set isolated pip settings (`PIP_NO_INDEX=1`, no pip config, no credentials).
3. Install the other exact absolute `build_lock` wheel paths and the `test_runtime_lock` wheel paths using `<venv>/bin/python -m pip install --no-index --no-deps <wheel1> ...`. Paths come from verified lock entries, not a shell. Duplicate identical build/runtime pins can be deduplicated; conflicting pins are rejected. Do not populate the environment with all 56 wheels.
4. Install the validated sdist's independently extracted installation tree with `<venv>/bin/python -m pip install --no-index --no-deps --no-build-isolation <install-tree>`. This executes package build code and is why a disposable offline VM is mandatory. A build requiring another dependency is blocked and recorded rather than downloading implicitly. Some native extensions may be skipped if no toolchain exists; this is a runtime limitation, not a pass.
5. Independently validate `pip freeze --all`, `pip check`, runtime test collection source path and import provenance. The native run and scanner must use the exact same configured framework/argv, cwd semantics, target source and test occurrences. Verify their actual collected identities and outcomes, no prefix rewriting or fallback. Do not grant acceptance on collection only, on environment setup or on a verification exit over a blocked scanner result.

Roman has no runtime/test dependency; exact build lock is pip 25.3, setuptools 80.9.0, wheel 0.45.1. The native argv stays `python -m unittest src/tests.py`. Its upstream tox convention uses `zope.testrunner`; this is intentionally a different native-control methodology, not a claim that upstream tox ran.

## Important per-project audit findings

| Package | Selected native-control context |
| --- | --- |
| simplejson 3.19.3 | stdlib unittest, package's tests folder. `test.support` import has fallback; no external test requirement declared. |
| mistune 3.0.2 | stdlib unittest exact RC3 command, despite upstream pytest config. Explicit choice avoids false auto-adapter; repeated test IDs must remain separate occurrences. |
| jsonpointer 2.4 | single stdlib unittest `tests.py`; no test dependency declared. |
| roman 4.2 | stdlib unittest `src/tests.py`, not upstream zope.testrunner. |
| webcolors 1.11.1 | stdlib test discovery intentionally separate from upstream tox pytest/coverage. `tests/definitions.py` attempts to fetch standards online and is not included by selected `test*.py` discovery. Do not broaden collection to it or enable its network calls. |
| Unidecode 1.3.8 | stdlib unittest control, not upstream pytest-mypy/coverage. |
| packaging 24.2 | upstream tests/requirements.txt requires pretend, coverage[toml], pip, pytest; previously missing pretend. |
| click 8.1.8 | upstream exact pytest 8.3.4, pluggy 1.5.0, packaging 24.2, iniconfig 2.0.0 preserved; tests/typing helpers outside default pytest test filename pattern. |
| more-itertools 10.5.0 | upstream tox unittest; lint/build/docs requirements are not native test deps. |
| Jinja2 3.1.6 | upstream pinned tests lock including trio 0.27.0, attrs 24.3.0 and complete transitive pins; runtime MarkupSafe 3.0.2 and RC3 Babel i18n 2.17.0. |
| MarkupSafe 3.0.2 | upstream exact pytest 8.3.3, packaging 24.1; optional C speedups require guest toolchain. |
| attrs 25.3.0 | active upstream tests/tests-mypy dependency extras (hypothesis, pympler, cloudpickle, pytest, pytest-xdist[psutil], mypy, pytest-mypy-plugins), plus RC3 zope.interface. Original serial native command preserved. |
| idna 3.10 | native stdlib unittest; optional lint/typing/pytest extra not used. |
| tomli 2.2.1 | actual frozen sdist has zero tests, hard blocked. A newly preregistered source archive would be a different corpus, not a fix to a missing dependency. |
| python-dateutil 2.9.0.post0 | active requirements-dev.txt entries for Python 3.12, plus build backend exact setuptools-scm 7.1.0; original no-argument pytest command retained, not tox's coverage command. |
| Babel 2.17.0 | active upstream dev extra, including Jinja2 and pytest-cov; sdist has 1,068 `.dat` files including `global.dat`. Upstream Makefile test refreshes CLDR over network; cannot execute that refresh in an offline test VM; existing fixtures/runtime setup must be validated independently. |

## Reproduction / audit

The private corpus-work artifact contains `corpus-v2.json`, `wheel-lock-v2.json`, `wheelhouse/`, `pypi/` (exact official release metadata), `sdist-metadata-receipts.json`, `dependency-edge-receipt.json`, `verify-receipt.json`, `verify-tests.log`, and scripts. Run the stdlib-only verifier with explicit input paths:

```
python verify_corpus_v2.py --original-registry corpus.json --frozen-zip FW_RC3_Corpus_Frozen.zip --registry corpus-v2.json --lock wheel-lock-v2.json --wheelhouse wheelhouse --metadata-dir pypi
```

Expected: `projects: 16`, `wheel_count: 56`, `bytes: 32576458`, `native_control_status: NOT_EXECUTED`, `blocked_no_tests: [tomli]`. The verifier cannot authenticate local metadata by itself against a network service; the captured metadata hashes, official HTTPS origin and prior independent fetch are the provenance. It detects later byte/identity inconsistencies. Do not publish the copied metadata/source audit or binary wheelhouse as product code; keep them as private experiment evidence or share digest manifests.

Remaining acceptance: actual native/scan/verify comparison on fresh verified guest, 16-project >=3000 exact IDs, Windows/Linux CPython matrix, runtime/performance and historical 140 pairs. The missing tomli tests alone block the complete frozen corpus criterion; an alternative must be preregistered explicitly. No change to prior RC3/RC4 receipts or public release.

## Historical control results (unchanged)

RC3 began four standard scans of the original frozen archive registry. Roman native 8/8 pass; wrong automatically selected pytest, scanner 0 tests/71 RUNNER_ERROR (scan 3, verify 0). JSONPointer native 27/27 pass; scan exceeded 300s. SimpleJSON native 143 IDs (136 pass, 7 skip); instrumented discovery timed out and 1,039 TIMEOUT rows were observed without a completed verified report. Mistune native 941 executions/902 unique (duplicate IDs), all passed; scanner selected unavailable pytest and emitted 1,506 RUNNER_ERROR before overall timeout. Additional native-only controls: Jinja2 collected 784 incomplete IDs because trio was absent; Packaging collected 7,839 incomplete IDs because pretend was absent; attrs collected 1,347 then timed out before final per-ID artifact; Babel collected 7,348 items with 2 collection skips, had errors in test_support_format and timed out near 56%. The successful four native controls total 1,119 executions / 1,080 unique IDs, not scanner coverage. RC4's independently repaired Roman with longer cap produced 8 actually traced tests but 0 exact native/scanner ID intersection, 71 rows (32 CAUGHT, 2 KILLED, 5 SURVIVED, 24 UNCOVERED, 5 INCONCLUSIVE, 2 RUNNER_ERROR, 1 TIMEOUT), scan 2/verify 0; all five surviving mutations independently replayed. A lock prepared later cannot change these old facts.

The build lock only covers Python build packages. It does not install compilers, system headers, libc dependencies, `make`, CLDR download tools or any system package. Minimal guest C-extension fallback can differ from a full upstream build. Treat toolchain absence and native skips/blocked setup as observed limitations; never change guest OS packages or interpret a fallback as complete target coverage without separately authorized evidence.
