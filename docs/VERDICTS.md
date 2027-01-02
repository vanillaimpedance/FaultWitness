# Reading a schema 1 verdict

For project-level scan results and migration see [protocol 2](SCAN.md).

A unit of measurement is one case and one check label. Two complete rounds must agree. Each round uses three fresh projects and interpreters, in order.

1. **Baseline** loads the frozen files and runs the selected names.
2. **Mutant** starts from the same files and applies just the planned edit.
3. **Restored** starts from the original frozen bytes again.

The adapter records the test IDs, counts, the method body, first matching source line and its file hash, then the exact assertion call. It checks CPython instruction positions and the traceback before assigning a failure to that assertion. A result from a different test, fixture, argument evaluation or production assertion cannot stand in for it. No result is inferred from printed text. The parent records process status independently.

| Verdict | Example or rule |
| --- | --- |
| `CAUGHT` | Both rounds have `PASS / MATCH / PASS`. The only mutant failure is an `AssertionError` at the declared call. |
| `SURVIVED` | Both rounds pass all three phases, with line and assertion evidence. Check for an equivalent change or a weak test. |
| `INVALID_MUTATION` | Preflight finds a missing or ambiguous site, invalid statement, syntax error or unchanged syntax tree. No phase is run. |
| `NOT_REACHED` | The test method ran but the target line was never observed in at least one phase. |
| `BASELINE_FAIL` | A reproducible test failure already exists on the original. |
| `RESTORE_FAIL` | The clean rerun fails reproducibly. Investigate external state and order dependence. |
| `TIMEOUT` | A process exceeded its deadline. Its test result is unknown. |
| `RUNNER_ERROR` | An unexpected exit, missing worker response or unittest error prevents attribution. |
| `INCONCLUSIVE` | Examples include zero tests, skips, expected failures, unsupported assertions, a lost trace, unrelated mutant failures or disagreement across repeats. |

For executed checks, timeout and runner errors take precedence. Disagreeing repetitions are inconclusive. Then come failing controls, inconclusive observations and missing line hits. Eligible results require matching control observations and the same ordered set of tests throughout. Repeat comparison uses the structured facts, including captured failure messages, and ignores elapsed times and log text. The first 2,000 characters of each failure message and up to 16 KiB of combined output are retained.

### Process exit and evidence consistency

For worker exits 0 and 1, a recorded failure or error requires exit 1. With neither, exit 0 is required unless the receipt includes unsupported outcomes. That count combines expected failures and unexpected successes, so either exit may be possible. A skip or lost trace can prevent attribution without hiding a contradictory exit. Such a contradiction makes the bundle invalid (CLI exit 3). A consistent bundle with an inconclusive verdict still verifies.

### Counts

`caught / (caught + survived)` uses only eligible checks. An empty denominator displays `n/a`. For one caught, one survived and one timeout the result is 1/2, exit 2. Every verdict has its own count. The comparison across labels takes the intersection of eligible case IDs. New, missing and ineligible cases appear separately in `comparison.other_cases`. A three-case weak/strong experiment thus has six checks and three paired cases.

### Bundle format 1

| Artifact | Contents |
| --- | --- |
| `run.json` | Run ID, tool, adapter, CPython version, selection, raw plan, frozen source and SHA-256 manifest. |
| `trial-NNNN.json` | Expected request, round and phase, file hashes before and after the test, command, interpreter flags, timeout, duration in seconds, exit, diagnostics and the worker receipt when available. |
| `original.json` | Final hashes read from the selected original files and configuration. |
| `report.json` | Schema, run ID, counts, paired comparison, run exit and rows with patches, assertion sites and references to individual trials. |
| `report.md` | Readable summary generated from the same rows. |
| `SHA256.json` | Exact list and digests of all other artifacts, written last. |

FaultWitness 0.1.1 verifies format 1 bundles produced by 0.1.0 or 0.1.1, with the same CPython patch version and adapter. The strengthened checks also reject contradictory old bundles that 0.1.0 accepted. Unknown versions are not supported. Use 0.1.1 to verify new bundles. It regenerates patches and expected requests, checks trial identities, hashes and structured outcomes, recalculates both reports and requires exact matches. Missing or extra artifacts, a partial run and input drift are errors. `verify` cannot reobserve execution, the current working tree or the original state of a completely rewritten bundle. See [trust boundaries](../SECURITY.md).
