# Explicit native test collection and source-bound identity

A normal scan still chooses its adapter automatically. For a known trusted project,
select the actual framework and the exact supported arguments used by its ordinary
test command. These are framework arguments, not an executable or a shell command.

```sh
# Native reference: python -m unittest src/tests.py
faultwitness scan . --adapter unittest --native-args '["src/tests.py"]'
# Native reference: python -m unittest discover -s tests
faultwitness scan . --adapter unittest --native-args '["discover","-s","tests"]'
# Native reference: python -m pytest (ordinary config and discovery)
faultwitness scan . --adapter pytest --native-args '[]'
```

When a shell makes nested quoting inconvenient, Python can pass the argv directly:

```python
import json, subprocess
subprocess.run(["faultwitness", "scan", ".", "--adapter", "unittest",
                "--native-args", json.dumps(["src/tests.py"])], check=False)
```

Supported explicit unittest arguments are relative Python paths or project module
names (with optional test class/method), or `discover` and `-s`, `-p`, `-t` options.
Explicit pytest accepts only frozen project-relative file/directory/node selectors;
`[]` uses regular pytest discovery and configuration. Extra plugin, config, shell,
external path and arbitrary switches are deliberately not accepted. The explicit
framework is authoritative: a missing dependency or ambiguous collection cannot
trigger a switch to an unrelated framework. Unittest auto-discovery still uses
FaultWitness's legacy discovery policy; provide explicit args for a native parity
experiment. Standard unittest.TestSuite and ordinary load_tests output are supported;
custom TestSuite subclasses or instance overrides of run/iteration are rejected,
rather than flattening them into a behaviorally different suite. Default source roots are `src` then the project root.

Each source-v1 ID is bound to the framework, observed frozen file containing the
class or collected item, class qualified name and method/function name, observed
callable's Python source file and code qualified name/first line, pytest's parameter
ID when present, and occurrence. The ID digest uses a canonical encoding of those
fields; the displayed suffix is a readable test name. Raw framework IDs remain in
`raw_id` and may differ between import spellings. IDs never include the absolute
scratch directory and do not replace module-name prefixes. The source path is
observed from actual imported objects, not guessed from a test name. For linked
Python decorator wrappers, the original callable is identified by its explicit
`__wrapped__` link. Inherited methods retain both class and callable source paths.

Distinct physical source descriptors with the same raw names remain distinct.
Repeated identical descriptors retain separate numbered occurrences and fail
closed as ambiguous, because duplicate instances can have different hidden state.
The offline verifier checks source paths against the frozen manifest, recomputes
ID digests and ordinals, checks collection/execution agreement, and rejects an
ambiguous inventory marked successful. This is consistency of observations, not
cryptographic attestation of arbitrary fabricated complete receipts. Tests without
a verifiable Python source callable (some custom collectors or doctests) remain
unsupported; they cannot be silently counted as covered. Scans execute trusted
project code; this option is not a sandbox for unknown packages.

The external matrix's native oracle uses independent framework-native collection
and result callbacks on the separate original tree, sharing only the documented
identity encoding. It does not derive IDs from a FaultWitness scan report or
invoke the scanner's discovery implementation. Its source-root precedence mirrors
the default scanner configuration. Keep the original raw IDs and full per-test
receipts alongside canonical IDs. Old RC2/RC3/RC4 evidence without an identity spec
keeps its original semantics; verifying it does not upgrade it to source-v1 or
satisfy new corpus metrics. Do not mix legacy and canonical IDs or use ad hoc
prefix substitutions to claim a coverage match.
