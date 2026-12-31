# Security and evidence boundaries

Use FaultWitness only for local projects you own or are authorized to test. Review the plan, source, imports, and tests before running them. A replacement line can run arbitrary Python. Use a disposable machine or properly isolated runner without credentials or network permissions for code you do not trust.

## What happens during a run

- The CLI reads explicitly named files. The program writes to new directories and refuses to reuse an output. It rejects traversal, symbolic links, junctions, reparse points and hard-linked inputs. Keep the working directory under your exclusive control throughout a run.
- Each phase gets a fresh scratch project and separate profile and temporary directory. Only the configured Python files are copied. Use a relative path or the temporary directory for a test database. The worker starts with `-I -B -S -X utf8` and an allowlist of environment variables. Windows also needs `SystemRoot`.
- On Windows, the parent assigns the worker to a kill-on-close job before releasing the request. On POSIX, the worker starts a separate session and the parent terminates its process group. A timeout invalidates the observation. Process cleanup cannot contain deliberately detached tasks or guarantee recovery after the parent is forcibly killed.
- The driver checks the bytes of declared inputs before and after execution. It does not roll back external writes. It cannot detect every transient edit or defeat races with other writers.

**A working copy is not a security sandbox.** Project code can use absolute paths, read other files, access the network, start processes or consume resources. There are no system-wide CPU, disk, memory or network restrictions. Use isolation appropriate to your project.

## Handling evidence

Keep the entire output private by default. It contains source files, test assertions, patches, filenames and logs. A test may print personal data, credentials or absolute paths. Do not upload a bundle to an issue. For a public example, use `init` in a clean location, rerun the synthetic plan, inspect the output and share only the reviewed summary. Never replace private strings in an existing bundle and claim it still verifies.

Verification reads JSON, parses Python syntax and compiles source for validation without importing or executing it. Use a trusted installation from a clean working directory. Reject untrusted archives and oversized inputs before processing. The verifier checks consistency against the stored facts. A malicious producer can fabricate all of them and recompute every hash. Hashes provide no identity or signature.

Report sensitive issues privately to the maintainer using a private channel on the hosting service when available. For a public issue, include only a minimal synthetic reproduction safe to disclose.
