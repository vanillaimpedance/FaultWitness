"""Public interface. Scan, run and opt-in test selection execute project code."""

import argparse
import sys
from pathlib import Path

from . import __version__, bundle, engine
from .evidence import run_project, verify
from .generate import generate
from .scan import scan as legacy_scan
from .storage import encode, fresh, inside, location, write_new
from .verdicts import markdown


def init(name):
    target = location(name, new=True)
    fresh(target)
    example = Path(__file__).with_name("example")
    for path in ("plan.json", "desk.py", "tests/__init__.py", "tests/test_desk.py"):
        write_new(inside(target, path, create=True), (example / path).read_bytes())
    print(f"Created {name}/plan.json")


def main(argv=None):
    # Windows pipes may default to a legacy code page. Keep redirected
    # reports byte-compatible with the UTF-8 files in the evidence directory.
    if argv is None:
        for stream in (sys.stdout, sys.stderr):
            if hasattr(stream, "reconfigure") and not stream.isatty():
                stream.reconfigure(encoding="utf-8", errors="backslashreplace", newline="\n")
    cli = argparse.ArgumentParser(
        prog="faultwitness", description="Test an assertion against a named fault."
    )
    cli.add_argument("--version", action="version", version=__version__)
    cli.add_argument("--debug", action="store_true", help="show internal traceback")
    commands = cli.add_subparsers(dest="action", required=True)
    commands.add_parser("init", help="create a trusted demo in a new directory").add_argument(
        "directory"
    )
    gen = commands.add_parser("generate", help="draft a mutation plan")
    gen.add_argument("project")
    gen.add_argument("--file", required=True, help="source module path relative to project")
    gen.add_argument("--function", required=True, help="top-level function name")
    gen.add_argument("--test", action="append", default=[], help="repeat for each unittest method")
    gen.add_argument(
        "--auto-tests",
        action="store_true",
        help="run trusted tests to select checks by line (default pool: tests/test*.py)",
    )
    gen.add_argument("--include", action="append", default=[], help="extra Python file, repeatable")
    gen.add_argument("--out", default="generated.json", help="new filename in the project root")
    scanner = commands.add_parser("scan", help="trace and mutation-test a trusted Python project")
    scanner.add_argument("project")
    scanner.add_argument(
        "--mode",
        choices=("quick", "standard", "strict"),
        default="standard",
        help="preview without confirmation, full validation (default), or two triples",
    )
    scanner.add_argument("--out", help="report parent (default PROJECT/faultwitness-report)")
    scanner.add_argument(
        "--jobs", type=int, help="maximum concurrent workers (automatic by default)"
    )
    scanner.add_argument("--timeout", type=float, default=60, help="seconds per suite, default 60")
    scanner.add_argument("--no-cache", action="store_true", help="force new observations")
    scanner.add_argument(
        "--resume", metavar="RUN_DIR", help="continue interrupted run with same options"
    )
    scanner.add_argument("--adapter", choices=("auto", "unittest", "pytest"), default="auto")
    scanner.add_argument(
        "--native-args", metavar="JSON_ARRAY",
        help="explicit framework selectors, e.g. ['src/tests.py'] as JSON; requires --adapter, no shell",
    )
    scanner.add_argument(
        "--exclude",
        action="append",
        default=[],
        metavar="GLOB",
        help="exclude project-relative path or glob from inputs, repeatable",
    )
    scanner.add_argument("--only", metavar="ID", help="repeat a single mutation by ID")
    scanner.add_argument("--operator", help="select one operator family, e.g. boundary")
    scanner.add_argument("--legacy", action="store_true", help="use prototype schema 1 scan")
    run = commands.add_parser("run", help="execute a trusted unittest project in fresh copies")
    run.add_argument("project", help="relative project directory")
    run.add_argument("--config", required=True, help="JSON file relative to the project")
    run.add_argument("--out", required=True, help="new directory outside the project")
    run.add_argument("--case", help="select one case id")
    run.add_argument("--label", help="select one check label")
    commands.add_parser("verify", help="recompute verdicts offline").add_argument("bundle")
    report = commands.add_parser("report", help="validate and print a saved report")
    report.add_argument("bundle")
    report.add_argument("--json", action="store_true")
    args = cli.parse_args(argv)
    try:
        if args.action == "init":
            init(args.directory)
        elif args.action == "generate":
            cases, skipped = generate(
                args.project,
                args.file,
                args.function,
                args.test,
                args.out,
                args.include,
                auto_tests=args.auto_tests,
            )
            for reason in skipped:
                print(f"Skipped {reason}", file=sys.stderr)
            count = sum(len(case["checks"]) for case in cases)
            print(f"Created {args.project}/{args.out}: {len(cases)} mutations, {count} checks")
        elif args.action in ("scan", "run"):
            if args.action == "scan":
                if not args.legacy:
                    return engine.scan(args)
                data = legacy_scan(args.project, args.out or "scan-results")
            else:
                data = run_project(args.project, args.config, args.out, args.case, args.label)
            for row in data["rows"]:
                label = row["test"] if args.action == "scan" else row["label"]
                print(f"{row['case']}/{label}: {row['verdict']}")
            ratio = f"{data['caught']}/{data['eligible']}" if data["eligible"] else "n/a"
            print(f"Caught among eligible checks: {ratio}")
            return data["exit"]
        else:
            root = engine.local_path(args.bundle)
            if (root / "private").is_dir():
                data = bundle.verify(root)
                if args.action == "verify":
                    if "planned" in data:
                        print(
                            f"Verified evidence: {data['attempted']}/{data['planned']} mutation attempts "
                            f"(scan exit {data['exit']})"
                        )
                    else:
                        attempted = sum(
                            any(o["phase"] == "mutant" for o in r["observations"])
                            for r in data["rows"]
                        )
                        print(
                            f"Verified legacy evidence: {attempted}/{len(data['rows'])} mutation attempts "
                            f"(scan exit {data['exit']})"
                        )
                else:
                    print(
                        encode(data).decode()
                        if args.json
                        else (root / "report.md").read_bytes().decode(),
                        end="",
                    )
                return 0
            data = verify(args.bundle)
            if args.action == "verify":
                print(f"Verified {len(data['rows'])} checks (run exit {data['exit']})")
            else:
                print(encode(data).decode() if args.json else markdown(data), end="")
    except KeyboardInterrupt:
        print("Interrupted. Use scan --resume RUN_DIR with the same options.", file=sys.stderr)
        return 130
    except Exception as exc:
        if args.debug:
            raise
        message = "".join(c if c.isprintable() else " " for c in str(exc))
        print(
            f"faultwitness {args.action}: {message}. Check the path, options and input files.",
            file=sys.stderr,
        )
        return 3
    return 0
