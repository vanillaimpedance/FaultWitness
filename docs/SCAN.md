# Scan protocol 2

Each run uses one adapter. Auto prefers pytest for a configured pytest project, conftest, pytest imports or standalone test functions. Otherwise it uses unittest. Use --adapter to resolve ambiguous cases. Existing native configuration takes priority for pytest file patterns. For unusual Python layouts set project-relative import roots in pyproject.toml.

```toml
[tool.faultwitness]
adapter = "unittest"
source-roots = ["lib"]
```

The project root and src are available by default. Importable files in test directories and files named test*.py or *_test.py use the unittest loader. pytest runs its native collection and hooks. Parameters remain part of the node ID. Subtests are counted under their parent. Skip and expected failure are recorded separately. Unexpected success breaks the baseline. Duplicate or incomplete observations cannot establish survival.

## Coverage and edits

A single original run maps test IDs to project paths and physical lines. Body, setup and teardown are distinct. Imports and work without an active test are ambient. The map includes helpers. Later trials observe the changed file for attribution. There is no per-function discovery. A shared physical line can include a short-circuited operand. Threads, subprocesses, custom runners, dynamically compiled functions and async scheduling can hide execution or phases. A line hit alone cannot prove causality. Validate surprising results with the native runner.

Each edit stores UTF-8 byte offsets [start,end), one-based lines, byte columns, a file digest and snapshot digest. The generator compiles variants and rejects repeated or unchanged ASTs, unsupported additions and comment-spanning edits. Unproven additions may be omitted. Equivalent edits remain possible. SUSPECTED_EQUIVALENT is an advisory annotation, retained in counts. Filtering is heuristic. No automatic repair is performed.

## Decisions

* quick records a relevant probe. A preliminary pass or failure remains INCONCLUSIVE.
* standard tries the mapped subset when smaller than the suite, then runs the full mutant and a clean restored suite. An identical direct failure in two independent invocations (selected and full) with clean controls confirms CAUGHT. Unattributed failures, a single red observation or disputed controls trigger a second full triple. The initial mapping run supplies the first clean control.
* strict performs two full fresh baseline, mutant and restored triples after mapping. Each pair in the full suite shares the actual invocation of that suite. No strict cache reuse across runs.
* A pair PASS never proves SURVIVED. Confirmation requires unchanged ordered outcomes, complete collection, applicable passing tests, observations on the changed site and green controls. CAUGHT requires a matching direct assertion site in the test body with evidence of a prior hit and two matching failures. KILLED records independently repeated native assertion failures without a proven direct site, including fixture-derived inputs. Message comparison uses a digest of the complete exception string. Times and log text are excluded. Dynamic strings can force FLAKY. Conflicting probes and missing evidence lead to INCONCLUSIVE.
* BASELINE_FAIL and RESTORE_FAIL refer to failing controls. RUNNER_ERROR covers broken receipts or infrastructure, TIMEOUT an exhausted per-suite deadline. A changed test TypeError is conservatively flagged INVALID_MUTATION and needs inspection. UNCOVERED is limited to observed source lines. A mutation observed only at import can still trigger a full experiment.
* Score is 100 × (CAUGHT + KILLED) / (CAUGHT + KILLED + SURVIVED) over unique mutation IDs. An empty denominator has no score. The chosen --operator or --only narrows the domain.

The verified standard cache uses the complete snapshot, interpreter, driver bytes, installed distribution metadata and file digests, protocol and options. Any known input change invalidates the run. Editable dependencies outside the snapshot, system libraries and remote state can escape detection. Use --no-cache for those projects. Results must remain under the same output parent for reuse. Concurrent writers and edits during the experiment are unsupported.

## Evidence and migration

The scan bundle is the run directory itself. index.html, report.md and report.json include path names, snippets and IDs. Review before sharing. Keep private/ and SHA256.json locally for verification. The verifier regenerates the edits, schedule, verdicts and reports against stored facts. Existing receipts retain their origin run ID on reuse. Hashes do not authenticate the producer. Keep the candidate build and Python version used for verification.

Schema 1 plans keep the original synchronous unittest adapter, per-pair comparison, direct assertion restrictions and verdicts documented in VERDICTS.md. No old evidence is rewritten. The automatic scan now defaults to protocol 2 and a fresh run directory. Migrate consumers of scan-results/evidence to the printed run path and use rows[].pairs for pair outcomes. For previous scan conventions use --legacy.
