"""One private working copy per invocation of the native adapter."""

import sys
from pathlib import Path

from .evidence import scratch
from .process import run_process
from .project import inputs
from .storage import fresh, inside, inspect_path, require, write_new


def libraries():
    return [
        str(Path(p).resolve())
        for p in sys.path
        if Path(p).name in ("site-packages", "dist-packages")
    ]


def execute(out, request, files, stop=None):
    with scratch(out) as directory:
        work = directory / "project"
        fresh(work)
        for path, content in files.items():
            write_new(inside(work, path, create=True), content)
        require(inputs(files) == request["hashes"], "phase input fingerprint mismatch")
        for path, content in files.items():
            require(inside(work, path).read_bytes() == content, "incorrect scratch content")
        process = run_process(work, request, stop)
        process.pop("log")
        if process["error"]:
            process["error"] = "missing or invalid worker receipt"
        inspect_path(work, True)
        for path, content in files.items():
            if inside(work, path).read_bytes() != content:
                raise ValueError(f"{path}: worker modified a frozen input")
        return dict(process, request=request, after=request["hashes"])
