# Discovery preflight (RC5)

Before a mutation is attempted, FaultWitness validates its native test collection and control run. A missing dependency, worker failure, timeout, invalid collection, failed original test, or absence of passing tests stops the experiment. No mutation test has happened in that case. The report is still useful for diagnosing the control failure, but `scan` exits 3 and the mutation score is unavailable.

The RC5 evidence report distinguishes:

- `planned`: the candidate count determined from the frozen source snapshot and selected scan options;
- `attempted`: candidates with at least one recorded mutant phase (a timeout or runner error during that phase still counts as an attempt, not a result);
- `unattempted`: `planned - attempted`, including uncovered candidates;
- `phase_count`: observations for actual mutation trials, excluding the initial map;
- `eligible`: candidates with decisive outcomes, not a count of the whole candidate pool;
- `preflight`: the blocking control verdict, or null when no preflight block occurs.

Verification replays the original map, regenerates the candidate count, and independently derives the blocked/unblocked result. A blocked run must contain no mutation observations. An interrupted scan without completed evidence is not a successful verification. `--resume` requires the same source, environment and options; after remedying a dependency or control failure, start a new run instead.

RC2/RC3/RC4 evidence is replayed with its original report shape and byte-for-byte comparison, including the former per-candidate failure rows. A successful `verify` only certifies internal agreement of the recorded evidence with the replayed report; it does not change `scan exit 3` into a successful test result. CLI verification distinguishes legacy candidate records from actual mutation attempts.

This preflight does not create an execution sandbox, nor does it authenticate evidence against an attacker able to replace every record. Only scan trusted projects in a suitable isolated environment.
