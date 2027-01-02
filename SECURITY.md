# Security and evidence boundaries

Use FaultWitness only for local projects you own or are authorized to test. Review the plan, source, imports, and tests before running them. A replacement line can run arbitrary Python. Use a disposable machine or properly isolated runner without credentials or network permissions for code you do not trust.

## What happens during a run

Protocol 2 scan copies the project, including test data, into fresh scratch directories. It excludes version control, recognized output folders, local environments, common caches and build products, .env files and common private key extensions. Hidden files in general can be included. Review the full tree before scanning. Use --exclude for confidential or unnecessary inputs. It changes the snapshot used for execution. Vendor libraries may be copied for import but recognized vendor paths are excluded from mutation. Installed packages and pytest plugins can execute during tests. Neither dependencies nor projects are automatically installed.

The driver uses an isolated base CPython with an environment allowlist. Scan adds the current interpreter's installed site-package directories to the worker after process-group assignment. Startup code from editable installs is not guaranteed to run. The separate schema 1 manual adapter follows the more restrictive rules below. A verified cache is trusted only as much as the local account and stored observations. Disable reuse for tests with external inputs.

The same execution precautions apply to `generate --auto-tests`. It runs original tests before writing a plan. Without explicit `--test` arguments, it searches `tests/test*.py` directly under the project and may execute code from every matching module. Review these modules and their dependencies first. Plain `generate` with explicit tests and no `--auto-tests` performs static analysis only.

- The run command reads explicitly named files. The program writes to new directories and refuses to reuse an output. It rejects traversal, symbolic links, junctions, reparse points and hard-linked inputs. Keep the working directory under your exclusive control throughout a run.
- Each phase gets a fresh scratch project and separate profile and temporary directory. Only the configured Python files are copied. Use a relative path or the temporary directory for a test database. The worker starts with `-I -B -S -X utf8` and an allowlist of environment variables. Windows also needs `SystemRoot`.
- On Windows, the parent assigns the worker to a kill-on-close job before releasing the request. On POSIX, the worker starts a separate session and the parent terminates its process group. A timeout invalidates the observation. Process cleanup cannot contain deliberately detached tasks or guarantee recovery after the parent is forcibly killed.
- The driver checks the bytes of declared inputs before and after execution. It does not roll back external writes. It cannot detect every transient edit or defeat races with other writers.

**A working copy is not a security sandbox.** Project code can use absolute paths, read other files, access the network, start processes or consume resources. There are no system-wide CPU, disk, memory or network restrictions. Use isolation appropriate to your project.

## Handling evidence

Keep the entire output private by default. In scan bundles, private/ contains Python source and worker receipts. The public-facing HTML, Markdown and JSON contain source fragments, file names, test IDs, locations and exception fingerprints, which can reveal data. Always review before sharing. Scan suppresses raw test logs and compares full message digests. The schema 1 bundle retains logs. It contains source files, test assertions, patches, filenames and logs. A test may print personal data, credentials or absolute paths. Do not upload a bundle to an issue. For a public example, use `init` in a clean location, rerun the synthetic plan, inspect the output and share only the reviewed summary. Never replace private strings in an existing bundle and claim it still verifies.

Verification reads JSON, parses Python syntax and compiles source for validation without importing or executing it. Use a trusted installation from a clean working directory. Reject untrusted archives and oversized inputs before processing. The verifier checks consistency against the stored facts. A malicious producer can fabricate all of them and recompute every hash. Hashes provide no identity or signature.

Report sensitive issues privately to the maintainer using a private channel on the hosting service when available. For a public issue, include only a minimal synthetic reproduction safe to disclose.
