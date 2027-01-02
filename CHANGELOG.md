# Changelog

## 0.2.0b1 (public preview, based on the RC5 candidate)

* Normalize Windows short/long path aliases before binding source identities.
* Fix heuristic adapter selection using Python syntax; recognize legacy unittest suite factories instead of triggering on their names, while explicit pytest config remains authoritative.
* Add explicit supported native framework arguments and observed, source-bound test identities with duplicate/incomplete inventory rejection. Preserve old format semantics for RC2/RC3/RC4 verification; old evidence does not establish new identity coverage.
* Stop after a failed original control before mutation trials; report planned, attempted and unattempted counts separately.
* Freeze corpus v2 with pinned test/build dependency metadata and offline checks; preserve original frozen registry and mark the testless Tomli sdist blocked.
* Full 1.0 public-release acceptance remains independent and incomplete.

## Project-scan foundations (previous internal candidate)

* Add versioned project scans with native unittest and pytest workers, single-pass mapping, AST edits and full-suite confirmation.
* Add private evidence, offline HTML, fresh output directories, cache and resumable phases.
* Keep the original manual plan, verify 0.1.0 and 0.1.1 evidence, and retain the prototype under scan --legacy.
* Acceptance is incomplete. See docs/ACCEPTANCE.md and the local delivery matrix.

## 0.1.1

- Reject contradictory worker exit codes even when an error, skip or lost trace prevents a verdict. Valid inconclusive runs still verify.
- Show how to catch an inclusive upper bound with one additional assertion.
- Preserve verification of format 1 v0.1.0 evidence with the same CPython patch version, while rejecting contradictions and unknown versions. Link named installation artifact from both quickstarts.

## 0.1.0

- Explicit JSON plans for requirement-specific, single-line Python faults.
- A CPython unittest adapter with repeated controls, line tracing and assertion attribution.
- Versioned local evidence, offline verification, Markdown and JSON reports, and CI exit codes.
- Three synthetic example families, a pinned optional CPython experiment and fault injection tests for the tool itself.

Future work includes additional adapters and multi-line edits. These are outside this release.
