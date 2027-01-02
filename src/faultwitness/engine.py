"""Coordinate immutable observations, snapshot reuse and bounded parallel work."""

import json
import os
import signal
import sys
import threading
import time
import uuid
from collections import Counter
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

from . import __version__
from .bundle import persist, plan, publish, read, verify
from .mutations import apply
from .native import native_spec, validate_native_paths
from .phase import execute, libraries
from .project import environment_key, inputs, local_path, settings, snapshot, source_map
from .protocol import LEGACY_REPORT_VERSIONS, evaluate, preflight_reason, request, validate
from .storage import encode, fresh, inside, require, write_new


def output_dir(path):
    out = local_path(path, create=True)
    marker = out / ".faultwitness-output"
    if marker.exists():
        require(inside(out, marker.name).read_bytes() == b"2\n", "invalid output directory")
    else:
        require(not any(out.iterdir()), "choose an empty directory for --out")
        write_new(marker, b"2\n")
    return out


def reusable(out, spec):
    for root in sorted(
        out.iterdir(), key=lambda x: x.stat(follow_symlinks=False).st_mtime, reverse=True
    ):
        if len(root.name) != 32:
            continue
        try:
            private = inside(out, root.name + "/private", directory=True)
            ctx = read(private / "context.json")
            if encode(ctx["spec"]) != encode(spec) or not (root / "SHA256.json").exists():
                continue
            result = verify(root)
            if result["exit"] != 3 and not set(result["counts"]) - {
                "CAUGHT",
                "KILLED",
                "SURVIVED",
                "UNCOVERED",
            }:
                return private, result
        except (OSError, ValueError, TypeError, KeyError, AttributeError):
            continue
    return None


def completed(futures):
    # A blocking Condition.wait on Windows can defer console signals until a
    # whole mutation (several worker timeouts) finishes.
    pending = set(futures)
    while pending:
        done, pending = wait(pending, timeout=0.1, return_when=FIRST_COMPLETED)
        yield from done


def scan(args):
    if hasattr(signal, "SIGBREAK") and threading.current_thread() is threading.main_thread():
        signal.signal(signal.SIGBREAK, signal.default_int_handler)
    started = time.monotonic()
    root = local_path(args.project)
    require(
        0 < args.timeout <= 3600 and (args.jobs is None or args.jobs > 0),
        "use a positive --jobs and --timeout up to 3600 seconds",
    )
    jobs = args.jobs or min(4, max(1, (os.cpu_count() or 2) // 2))
    if args.resume:
        run = local_path(args.resume)
        out = run.parent
        require(not (run / "SHA256.json").exists(), "run already complete, use verify")
        private = inside(run, "private", directory=True)
        ctx = read(private / "context.json")
        require(
            run.name == ctx["origin"] == read(private / "run.json"), "cannot resume a copied run"
        )
        require(
            inside(out, ".faultwitness-output").read_bytes() == b"2\n", "unknown output directory"
        )
    else:
        out = output_dir(args.out or root / "faultwitness-report")
    require(not root.is_relative_to(out), "output cannot contain the project")
    print("Snapshot | trusted project |", root, flush=True)
    files = snapshot(root, args.exclude, out)
    adapter, roots = settings(files, args.adapter)
    raw_native = getattr(args, "native_args", None)
    if raw_native is not None:
        require(args.adapter != "auto", "explicit --native-args requires --adapter")
    argv = json.loads(raw_native) if raw_native is not None else None
    if raw_native is not None:
        require(isinstance(argv, list), "--native-args requires a JSON array")
    native = validate_native_paths(adapter, native_spec(adapter, argv), files)
    spec = dict(
        version=__version__,
        hashes=inputs(files),
        adapter=adapter,
        roots=roots,
        libraries=libraries(),
        mode=args.mode,
        timeout=args.timeout,
        only=args.only,
        operator=args.operator,
        exclude=args.exclude,
        environment=environment_key(),
    )
    if __version__ in LEGACY_REPORT_VERSIONS:
        require(raw_native is None, "legacy scan cannot specify native identity")
    else:
        spec["native"] = native
    cache = reused = None
    if args.resume:
        require(
            encode(ctx["spec"]) == encode(spec),
            "resume needs the identical project, environment and scan options",
        )
    else:
        if not args.no_cache and args.mode == "standard":
            cache, reused = reusable(out, spec) or (None, None)
        run = out / uuid.uuid4().hex
        fresh(run)
        private = run / "private"
        fresh(private)
        if cache:
            print("Cache | reusing verified observations from", cache.parent.name, flush=True)
            for item in cache.iterdir():
                if item.name != "run.json":
                    write_new(private / item.name, inside(cache, item.name).read_bytes())
        else:
            ctx = dict(origin=run.name, spec=spec, sources=source_map(files))
            persist(private / "context.json", ctx)
        persist(private / "run.json", run.name)
    print(f"Run | {run} | {adapter} | {args.mode} | jobs {jobs}", flush=True)
    stop = threading.Event()

    def fetch(key, req, edit):
        if stop.is_set():
            raise InterruptedError("cancelled")
        path = private / (key + ".json")
        if path.exists():
            return read(path)
        phase_files = files
        if req["phase"] == "mutant":
            name = edit["file"]
            phase_files = {**files, name: apply(files[name], edit)}
        value = execute(run, req, phase_files, stop)
        if stop.is_set() and value["error"]:
            raise InterruptedError("cancelled")
        validate(value, req)
        persist(path, value)
        return value

    if not cache:
        print("Discovery | one coverage pass", flush=True)
        base = validate(fetch("map", request(ctx), None), request(ctx))
        print(
            f"Collected {len(base.get('collected', []))} | {ascii(base.get('issue')) if base.get('issue') else 'controls recorded'}",
            flush=True,
        )
        blocker = preflight_reason(ctx, base)
        if blocker:
            print(f"Preflight blocked | {blocker} | no mutation trials attempted", flush=True)
            # Replay will count the deterministic planned edits and verify the
            # map. Avoid planning twice in the producer before a failed run.
            edits = []
        else:
            edits, _ = plan(ctx, base)
        counts = Counter()
        start = time.monotonic()
        executor = ThreadPoolExecutor(max_workers=jobs)
        try:
            pending = [executor.submit(evaluate, ctx, base, m, fetch) for m in edits]
            for i, future in enumerate(completed(pending), 1):
                row = future.result()
                counts[row["verdict"]] += 1
                left = len(edits) - i
                now = time.monotonic()
                eta = f"{(now - start) * left / i:.1f}s" if i >= 2 else "?"
                print(
                    f"Candidates | {i}/{len(edits)} | left {left} | {now - started:.1f}s | "
                    f"ETA {eta} | {dict(sorted(counts.items()))}",
                    flush=True,
                )
        finally:
            stop.set()
            executor.shutdown(wait=True, cancel_futures=True)
    final = inputs(snapshot(root, args.exclude, out))
    require(final == spec["hashes"], "project changed during scan, start a new run")
    if not (private / "original.json").exists():
        persist(private / "original.json", final)
    print("Verify | recomputing from saved observations", flush=True)
    report = publish(run, reused)
    print(f"Report | {run / 'index.html'}")
    print(
        f"Score | {report['score'] if report['eligible'] else 'n/a'} | "
        f"{report['eligible']}/{report.get('planned', len(report['rows']))} assessed | {report['counts']}"
    )
    if "planned" in report:
        print(
            f"Mutation attempts | {report['attempted']}/{report['planned']} | "
            f"{report['unattempted']} unattempted | {report['phase_count']} observation phases"
        )
    if report["partial"]:
        print("Partial assessment | see skipped, uncovered and inconclusive results")
    if report["exit"] == 3:
        print(
            "Cannot complete |",
            ascii(report["problem"]) if report["problem"] else "no applicable tests or mutations",
            "| check imports, test selection, installed packages and --adapter",
            file=sys.stderr,
        )
    return report["exit"]
