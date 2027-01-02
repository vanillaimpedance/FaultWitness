"""A bundle is a closed set of files. Only the producer can start a worker."""

import os
import platform
import re
import shutil
import sys
import tempfile
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from . import ADAPTER, __version__
from .plan import assertion_site, check_encoding, fields, parse, prepare, test_path
from .process import run_process
from .storage import (
    decode,
    digest,
    encode,
    fresh,
    inside,
    inspect_path,
    location,
    manifest,
    read_text,
    relative,
    require,
    write_new,
)
from .verdicts import PHASES, ROUNDS, classify, markdown, outcome, summarize


def metadata():
    require(sys.implementation.name == "cpython", "CPython is required")
    return {
        "schema": 1,
        "version": __version__,
        "adapter": ADAPTER,
        "python": platform.python_version(),
    }


def capture(root, names):
    return {path: read_text(root, path) for path in names}


def selected(plan, case_id, label):
    rows = [
        (c, k)
        for c in plan["cases"]
        if case_id is None or c["id"] == case_id
        for k in c["checks"]
        if label is None or label == k["label"]
    ]
    require(rows, "no matching checks")
    return rows


def schedule(run):
    """Regenerate every expected request from the frozen source, in plan order."""
    fields(run, "meta run_id config raw files hashes case label")
    current = metadata()
    compatible = (current, *(dict(current, version=v) for v in ("0.1.0", "0.1.1", "1.0.0rc2")))
    require(
        any(encode(run["meta"]) == encode(meta) for meta in compatible)
        and re.fullmatch("[0-9a-f]{32}", run["run_id"]),
        "wrong schema, tool, CPython version or run id",
    )
    plan = parse(run["raw"])
    files = run["files"]
    for source in files.values():
        check_encoding(source)
    require(
        relative(run["config"]).endswith(".json")
        and set(plan["files"]) == set(files)
        and run["hashes"] == manifest({**files, run["config"]: run["raw"]}),
        "frozen inputs do not match manifest",
    )
    binding = digest(encode(run))
    for case, check in selected(plan, run["case"], run["label"]):
        changed, patch = prepare(files, case)
        site = assertion_site(files, check)
        row = {
            "case": case["id"],
            "label": check["label"],
            "requirement": case["requirement"],
            "patch": patch,
            "test": check["test"],
            "site": site,
            "trials": [],
        }
        requests = []
        if changed is not None:
            for number in ROUNDS:
                for phase in PHASES:
                    inputs = changed if phase == "mutant" else files
                    request = {
                        "run_id": run["run_id"],
                        "snapshot": binding,
                        "case": case["id"],
                        "label": check["label"],
                        "round": number,
                        "phase": phase,
                        "source": case["file"],
                        "line": patch["line"],
                        "test": check["test"],
                        "test_file": test_path(check),
                        "site": site,
                        "hashes": manifest(inputs),
                        "command": check["command"],
                        "timeout": plan["timeout"],
                        "flags": ["-I", "-B", "-S", "-X", "utf8"],
                    }
                    requests.append((request, inputs))
        yield row, requests


@contextmanager
def scratch(out):
    inspect_path(out, True)
    owner = out.stat()
    directory = Path(tempfile.mkdtemp(prefix="scratch-", dir=out))
    identity = directory.lstat()
    try:
        yield directory
    finally:
        # Never clean up a directory substituted by a test, even under the
        # same name. An interrupted or unsafe run has no completion index.
        # Windows can keep a directory handle briefly after process termination.
        # Retry only sharing violations, revalidating ownership before each attempt.
        deadline = time.monotonic() + 5
        delay = 0.02
        while True:
            inspect_path(out, True)
            inspect_path(directory, True)
            require(
                os.path.samestat(owner, out.stat())
                and os.path.samestat(identity, directory.lstat())
                and directory.resolve().parent == out.resolve(),
                "scratch root changed",
            )
            try:
                shutil.rmtree(directory)
                break
            except OSError as exc:
                if getattr(exc, "winerror", None) != 32 or time.monotonic() >= deadline:
                    raise
                time.sleep(delay)
                delay = min(delay * 2, 0.25)


def execute(out, request, inputs):
    with scratch(out) as directory:
        work = directory / "project"
        fresh(work)
        for path, content in inputs.items():
            write_new(inside(work, path, create=True), content.encode())
        before = manifest(capture(work, inputs))
        require(before == request["hashes"], "scratch does not match request")
        process = run_process(work, request)
        inspect_path(work, True)
        after = manifest(capture(work, inputs))
        require(before == after, "a test modified its inputs")
        return dict(process, request=request, before=before, after=after)


def replay(run, fetch):
    rows = []
    counter = 0
    for row, requests in schedule(run):
        trials = []
        for request, inputs in requests:
            counter += 1
            name = f"trial-{counter:04d}.json"
            record = fetch(name, request, inputs)
            state = outcome(record, request)
            trials.append((state, record))
            row["trials"].append({"file": name, "outcome": state})
        row["verdict"] = classify(trials) if requests else "INVALID_MUTATION"
        rows.append(row)
    return summarize(run["run_id"], rows)


def run_project(project, config, output, case_id=None, label=None, *, scan_inputs=None):
    root, out = location(project), location(output, new=True)
    require(
        not out.parent.resolve().is_relative_to(root.resolve()) and out != root,
        "output must be outside project",
    )
    require(relative(config).endswith(".json"), "choose a relative .json plan")
    config_root = root if scan_inputs is None else out.parent
    raw = read_text(config_root, config)
    plan = parse(raw)
    selected(plan, case_id, label)
    files = capture(root, plan["files"])
    if scan_inputs is not None:
        require((files, raw) == scan_inputs, "scan inputs changed before execution")
    hashes = manifest({**files, config: raw})
    run = {
        "meta": metadata(),
        "run_id": uuid.uuid4().hex,
        "config": config,
        "raw": raw,
        "files": files,
        "hashes": hashes,
        "case": case_id,
        "label": label,
    }
    fresh(out)
    index = {}

    def save(name, raw):
        write_new(out / name, raw)
        index[name] = digest(raw)

    def collect(name, request, inputs):
        record = execute(out, request, inputs)
        save(name, encode(record))
        return record

    save("run.json", encode(run))
    report = replay(run, collect)
    final = manifest({**capture(root, files), config: read_text(config_root, config)})
    require(final == hashes, "original inputs changed during run")
    save("original.json", encode({"run_id": run["run_id"], "hashes": final}))
    save("report.json", encode(report))
    save("report.md", markdown(report).encode())
    write_new(out / "SHA256.json", encode(index))
    return verify(output)


def verify(output):
    from .project import local_path
    root = local_path(output)
    names = {path.name for path in root.iterdir()}
    index = decode(inside(root, "SHA256.json").read_bytes())
    require(
        type(index) is dict and names == set(index) | {"SHA256.json"},
        "missing or extra bundle files",
    )
    seen = set()

    def load(name):
        data = inside(root, name).read_bytes()
        require(index.get(name) == digest(data), f"checksum mismatch: {name}")
        seen.add(name)
        return data

    run = decode(load("run.json"))
    report = replay(run, lambda name, *_: decode(load(name)))
    require(
        load("original.json") == encode({"run_id": run["run_id"], "hashes": run["hashes"]}),
        "missing restoration evidence",
    )
    require(
        load("report.json") == encode(report) and load("report.md") == markdown(report).encode(),
        "report disagrees with observations",
    )
    require(set(index) == seen, "unexpected artifact")
    return report
