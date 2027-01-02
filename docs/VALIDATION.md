# Validation and limitations

The beta is based on the independently reviewed internal RC5 candidate. The packaging version has been changed to 0.2.0b1; the Roman experiment below was carried out using the RC5 wheel, not retroactively labelled as a beta run.

## Results before the public beta

| Check | Result |
| --- | --- |
| Local regression suite, Windows CPython 3.12.16 | 119/119 passed |
| Local regression suite, Windows CPython 3.14.2 | 119/119 passed |
| Clean wheel and source-distribution install | Passed |
| External Roman 4.2, isolated Ubuntu/CPython 3.12.3 | 8/8 native tests; 8/8 exact scanner identities and traces |
| Independent replay of surviving Roman mutations | 5/5 confirmed |

## A concrete external experiment

Roman 4.2 is an open-source Python package published on [PyPI](https://pypi.org/project/roman/4.2/). Its native command was `python -m unittest src/tests.py`. Earlier internal candidates either selected the wrong runner or silently mismatched the observed test identities. RC5 uses explicit native arguments and source-bound identities. All eight test identifiers (including original framework names) matched independently observed native collection, with no prefix renaming. The 71 mutation IDs, source hashes and verdicts matched the preceding internal candidate one-for-one.

| Verdict | Count |
| --- | ---: |
| CAUGHT | 32 |
| KILLED | 2 |
| SURVIVED | 5 |
| UNCOVERED | 24 |
| INCONCLUSIVE | 5 |
| RUNNER_ERROR | 2 |
| TIMEOUT | 1 |

71 planned, 47 attempted, 24 unattempted. Five survivors were checked independently against original and changed source. The scan exited 2 (partial); offline verification exited 0 (internally consistent evidence). Verification success is not a passing mutation score. Original files remained unchanged. This was an isolated, network-disabled disposable virtual machine, and not execution of an unreviewed external project on the host.

## Limitations and road to 1.0

The frozen external registry has 16 projects, but the latest candidate completed only one external project and did not pass the full matrix. Technical failures, timeouts, test identity, historical replay and performance on other projects/platforms remain open. No 3,000-test corpus result or universal performance improvement is claimed. See [Acceptance](ACCEPTANCE.md) and [Corpus v2](../experiments/README_CORPUS_V2.md). Local reports can contain source and private data; do not share unreviewed bundles. See [Security](../SECURITY.md).

The beta version does not assert compatibility with private RC5-generated bundles. For reproducible beta evidence, run the beta against the provided synthetic demonstration or your own authorized project.
