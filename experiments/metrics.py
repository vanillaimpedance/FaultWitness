"""Offline accounting. Never count duplicates, lost IDs or missing projects as successes."""

import json
import hashlib
import sys
from collections import Counter
from pathlib import Path

from faultwitness.native import IDENTITY_FIELDS, canonical_id, identity_base


def identity_index(records):
    """Keep exact unique IDs only for intersection; explicitly fail ambiguous inventories."""
    found = {}
    counts = Counter()
    issues = []
    canonical = any("identity" in t for t in records)
    for test in records:
        name = test["id"]
        if name in found:
            issues.append("duplicate test ID: " + name)
            continue
        if canonical:
            ident = test.get("identity")
            try:
                valid = isinstance(ident, dict) and set(ident) == IDENTITY_FIELDS and canonical_id(ident) == name
            except (TypeError, ValueError, KeyError):
                valid = False
            if not valid:
                issues.append("invalid canonical identity: " + name)
                continue
            base = identity_base(ident)
            counts[base] += 1
            if type(ident["occurrence"]) is not int or ident["occurrence"] != counts[base]:
                issues.append("noncanonical occurrence: " + name)
            if counts[base] > 1:
                issues.append("ambiguous source identity occurrence: " + name)
        found[name] = test
    return found, issues


def collect(base):
    registry = json.loads(Path(__file__).with_name("corpus-v2.json").read_bytes())
    registry_hash = hashlib.sha256(json.dumps(registry, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()
    totals = Counter(projects=len(registry))
    results = []
    for project in registry:
        name = project["project"]
        d = base / name
        missing = [x for x in ("run", "native", "report") if not (d / (x + ".json")).is_file()]
        row = dict(project=name, version=project["version"], status="BLOCKED", missing=missing)
        results.append(row)
        if project.get("status") == "BLOCKED_NO_TESTS":
            row.update(status="BLOCKED_NO_TESTS")
            continue
        if "native" in missing:
            continue
        native = json.loads((d / "native.json").read_bytes())
        native_index, native_issues = identity_index(native)
        ref = {k: t["status"] for k, t in native_index.items()}
        good = {k for k, v in ref.items() if v == "pass"}
        report = {} if "report" in missing else json.loads((d / "report.json").read_bytes())
        scanned, scan_issues = identity_index(report.get("tests", []))
        found = set(scanned)
        identity_issues = native_issues + scan_issues
        if any("identity" not in t for t in native) or any("identity" not in t for t in report.get("tests", [])):
            identity_issues.append("legacy raw IDs do not satisfy v2 source identity evidence")
        matched = {k for k in found & set(ref) if scanned[k].get("identity") == native_index[k].get("identity")}
        if matched != found & set(ref):
            identity_issues.append("source descriptors disagree for equal IDs")
        if identity_issues:
            # Keep inventory size visible, but do not grant any matching/trace
            # acceptance credit to an ambiguous collection.
            matched = set()
        traced = {k for k in matched if scanned[k]["status"] == "pass" and scanned[k]["trace"]}
        edits = report.get("rows", [])
        counts = Counter(r["verdict"] for r in edits)
        started = {(r["id"], t) for r in edits if r["phases"] for t in r["selected"]}
        technical = {
            (r["id"], t)
            for r in edits
            if r["phases"]
            and r["verdict"] in ("RUNNER_ERROR", "TIMEOUT", "INVALID_MUTATION", "INCONCLUSIVE")
            for t in r["selected"]
        }
        numbers = dict(
            native=len(ref),
            matched=len(matched),
            passed=len(good),
            traced=len(good & traced),
            mutations=len(edits),
            pairs=len(started),
            technical=len(technical),
            planned_tests=len({t for _, t in started}),
            result_tests=len({p["test"] for r in edits for p in r["pairs"]}),
            rejected=len(report.get("skipped", [])),
        )
        row.update(
            numbers,
            missed_ids=sorted(set(ref) - matched),
            extra_ids=sorted(found - matched),
            raw_native_records=len(native),
            identity_issues=identity_issues,
            outcomes=dict(Counter(ref.values())),
            verdicts=dict(counts),
        )
        totals.update(numbers)
        totals.update(counts)
        if not missing:
            info = json.loads((d / "run.json").read_bytes())
            exits = {c["name"]: c["exit"] for c in info["commands"]}
            success = (
                info.get("registry") == "v2"
                and info.get("registry_semantic_sha256") == registry_hash
                and bool(ref)
                and not identity_issues
                and bool(started)
                and exits.get("verify") == exits.get("native") == 0
                and exits.get("scan") in (0, 1, 2)
                and not report.get("preflight")
                and "RUNNER_ERROR" not in counts
                and len(matched) == len(ref) == len(found)
                and len(good & traced) == len(good)
            )
            row.update(status="PASS" if success else "FAIL", commands=info["commands"])
            totals.update(complete=1, success=int(success))

    def ratio(a, b):
        return a / b if b else None

    detected = totals["KILLED"] + totals["CAUGHT"]
    return dict(
        projects=results,
        totals=dict(totals),
        partial=totals["complete"] < len(registry),
        discovery=ratio(totals["matched"], totals["native"]),
        tracing=ratio(totals["traced"], totals["passed"]),
        attribution=ratio(totals["CAUGHT"], detected),
        technical=ratio(totals["technical"], totals["pairs"]),
        score=ratio(100 * detected, detected + totals["SURVIVED"]),
    )


if __name__ == "__main__":
    print(json.dumps(collect(Path(sys.argv[1])), indent=2))
