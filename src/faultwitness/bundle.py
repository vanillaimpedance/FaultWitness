"""Version 2 run directory. Verification is a pure replay from a closed set of files."""

import os
import re
import uuid

from . import __version__
from .mutations import generate
from .native import checked_native_spec
from .plan import fields
from .project import local_path
from .protocol import LEGACY_REPORT_VERSIONS, evaluate, preflight_reason, request, summarize, validate
from .storage import (
    compact,
    decode,
    digest,
    encode,
    inside,
    inspect_path,
    require,
    write_new,
)


def persist(path, value):
    body = compact(value)
    # A partial write is never a completed observation. Do not overwrite another writer.
    tmp = path.with_suffix(".pending-" + uuid.uuid4().hex)
    write_new(tmp, compact({"sha256": digest(body), "data": value}))
    if os.name == "nt":
        tmp.rename(path)
    else:
        os.link(tmp, path)
        tmp.unlink()


def read(path):
    inspect_path(path, False)
    obj = decode(path.read_bytes())
    fields(obj, "data sha256")
    require(digest(compact(obj["data"])) == obj["sha256"], "damaged checkpoint " + path.name)
    return obj["data"]


def plan(ctx, baseline):
    spec = ctx["spec"]
    edits, skipped = generate(
        ctx["sources"], digest(encode(spec["hashes"])), baseline.get("test_paths", [])
    )
    require(len({m["id"] for m in edits}) == len(edits), "duplicate mutation")
    if spec["only"] or spec["operator"]:
        edits = [
            m
            for m in edits
            if (not spec["only"] or m["id"] == spec["only"])
            and (not spec["operator"] or m["operator"] == spec["operator"])
        ]
        require(edits, "unknown mutation or operator for this snapshot")
    return edits, skipped


def replay(root):
    private = inside(root, "private", directory=True)
    ctx = read(private / "context.json")
    fields(ctx, "origin spec sources")
    run_id = read(private / "run.json")
    require(
        all(re.fullmatch("[0-9a-f]{32}", value) for value in (run_id, ctx["origin"])),
        "invalid run identity",
    )
    spec = ctx["spec"]
    fields(
        spec,
        "version hashes mode timeout adapter roots libraries environment only operator exclude"
        + (" native" if "native" in spec else ""),
    )
    require(("native" in spec) == (spec["version"] not in LEGACY_REPORT_VERSIONS),
            "native identity protocol missing or incompatible with bundle version")
    if "native" in spec:
        checked_native_spec(spec["adapter"], spec["native"])
    require(
        spec["version"] in (__version__, *LEGACY_REPORT_VERSIONS)
        and spec["mode"] in ("strict", "standard", "quick")
        and spec["adapter"] in ("pytest", "unittest")
        and 0 < spec["timeout"] <= 3600,
        "unsupported scan protocol",
    )
    require(
        {p: digest(src.encode()) for p, src in ctx["sources"].items()}
        == {p: h for p, h in spec["hashes"].items() if p.endswith(".py")},
        "source drift",
    )
    require(read(private / "original.json") == spec["hashes"], "original input drift")
    expected = {"context.json", "run.json", "original.json"}

    def fetch(name, req, edit):
        expected.add(name + ".json")
        return read(private / (name + ".json"))

    base = validate(fetch("map", None, None), request(ctx))
    edits, skipped = plan(ctx, base)
    blocked = preflight_reason(ctx, base)
    rows = [] if blocked else [evaluate(ctx, base, m, fetch) for m in edits]
    # When blocked, only the map and original-input receipt may exist. Extra
    # mutation observations are as invalid as missing successful-phase records.
    require({p.name for p in private.iterdir()} == expected, "unexpected or missing observations")
    return summarize(ctx, base, rows, skipped, run_id, planned=len(edits))


def artifacts(report):
    from .presentation import html, markdown

    return {
        "report.json": encode(report),
        "report.md": markdown(report).encode(),
        "index.html": html(report).encode(),
    }


def checksums(root):
    return {
        p.relative_to(root).as_posix(): digest(p.read_bytes())
        for p in [
            *root.joinpath("private").iterdir(),
            *(root / name for name in ("report.json", "report.md", "index.html")),
        ]
    }


def verify(directory):
    root = local_path(directory)
    require(
        {p.name for p in root.iterdir()}
        == {"private", "index.html", "report.md", "report.json", "SHA256.json"},
        "unexpected run files",
    )
    report = replay(root)
    for name, data in artifacts(report).items():
        require(inside(root, name).read_bytes() == data, "report mismatch: " + name)
    require(
        inside(root, "SHA256.json").read_bytes() == encode(checksums(root)), "checksum mismatch"
    )
    return report


def publish(root, reused=None):
    report = replay(root) if reused is None else dict(reused, run_id=root.name, cached=True)
    for name, data in artifacts(report).items():
        path = root / name
        if path.exists():
            require(inside(root, name).read_bytes() == data, "partial report changed")
        else:
            write_new(path, data)
    write_new(root / "SHA256.json", encode(checksums(root)))
    return verify(root)
