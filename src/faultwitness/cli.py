"""Public interface. Only 'run' executes tests."""

import argparse
import sys
from pathlib import Path

from . import __version__
from .evidence import run_project, verify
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
    commands = cli.add_subparsers(dest="action", required=True)
    commands.add_parser("init", help="create a trusted demo in a new directory").add_argument(
        "directory"
    )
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
        elif args.action == "run":
            data = run_project(args.project, args.config, args.out, args.case, args.label)
            for row in data["rows"]:
                print(f"{row['case']}/{row['label']}: {row['verdict']}")
            ratio = f"{data['caught']}/{data['eligible']}" if data["eligible"] else "n/a"
            print(f"Caught among eligible checks: {ratio}")
            return data["exit"]
        else:
            data = verify(args.bundle)
            if args.action == "verify":
                print(f"Verified {len(data['rows'])} checks (run exit {data['exit']})")
            else:
                print(encode(data).decode() if args.json else markdown(data), end="")
    except (
        OSError,
        ValueError,
        TypeError,
        LookupError,
        AttributeError,
        RecursionError,
        OverflowError,
        SyntaxError,
    ) as exc:
        print(f"faultwitness: {exc}", file=sys.stderr)
        return 3
    return 0
