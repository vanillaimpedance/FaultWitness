# Changelog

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
