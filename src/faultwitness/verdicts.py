"""Interpret observations without executing a project or trusting cached scores."""

import math

from .plan import fields
from .storage import encode, require

VERDICTS = (
    "CAUGHT",
    "SURVIVED",
    "INVALID_MUTATION",
    "NOT_REACHED",
    "BASELINE_FAIL",
    "RESTORE_FAIL",
    "TIMEOUT",
    "RUNNER_ERROR",
    "INCONCLUSIVE",
)
PHASES = ("baseline", "mutant", "restored")
ROUNDS = (1, 2)


def same(a, b):
    # JSON booleans must never stand in for counts or exit codes.
    return encode(a) == encode(b)


def outcome(record, request):
    fields(record, "request before after timeout exit elapsed error log receipt")
    require(same(request, record["request"]), "trial identity mismatch")
    require(record["before"] == request["hashes"] == record["after"], "trial input drift")
    code = record["exit"]
    duration = record["elapsed"]
    require(
        type(duration) in (float, int)
        and math.isfinite(duration)
        and duration >= 0
        and type(record["log"]) is str
        and type(record["timeout"]) is bool
        and (code is None or type(code) is int),
        "bad process observation",
    )
    receipt = record["receipt"]
    if record["timeout"]:
        require(
            receipt is None and code is None and record["error"] is None, "inconsistent timeout"
        )
        return "TIMEOUT"
    if record["error"] is not None:
        require(
            receipt is None and type(record["error"]) is str and record["error"],
            "inconsistent runner error",
        )
        return "RUNNER_ERROR"
    fields(receipt, "request result")
    require(same(receipt["request"], request), "wrong worker receipt")
    facts = receipt["result"]
    fields(facts, "ran started passed skipped errors failures unsupported events trace_intact")
    for group in ("started", "passed", "skipped", "errors"):
        require(
            type(facts[group]) is list and all(type(x) is str for x in facts[group]),
            "invalid test list",
        )
    ids = facts["started"]
    failures = facts["failures"]
    require(
        type(facts["ran"]) is int
        and facts["ran"] == len(ids)
        and type(facts["unsupported"]) is int
        and facts["unsupported"] >= 0
        and type(facts["trace_intact"]) is bool
        and type(failures) is list,
        "invalid unittest counts",
    )
    for failure in failures:
        fields(failure, "test site type message")
        require(
            all(type(failure[k]) is str for k in ("test", "type", "message"))
            and (failure["site"] is None or same(failure["site"], request["site"])),
            "unexpected failure record",
        )
    target = request["test"]
    site = request["site"]
    events = facts["events"]
    body = ["body", target]
    hit = ["line", request["line"], request["hashes"][request["source"]]]
    assertion = ["assert", site]
    allowed = [body, hit] + ([assertion] if site else [])
    require(
        type(events) is list and all(any(same(e, a) for a in allowed) for e in events),
        "unrecognized trace event",
    )
    if code not in (0, 1):
        return "RUNNER_ERROR"
    # Unsupported outcomes include both expected failures and unexpected
    # successes. Their count alone cannot determine the process exit.
    failed = bool(failures or facts["errors"])
    if failed or not facts["unsupported"]:
        require(code == int(failed), "exit disagrees with unittest")
    if facts["errors"]:
        return "RUNNER_ERROR"
    if facts["unsupported"] or facts["skipped"] or not facts["trace_intact"]:
        return "INCONCLUSIVE"
    finished = facts["passed"] + [f["test"] for f in failures]
    if (
        sorted(finished) != sorted(ids)
        or ids.count(target) != 1
        or len(ids) != len(set(ids))
        or events.count(body) != 1
    ):
        return "INCONCLUSIVE"
    if failures and request["phase"] != "mutant":
        return "FAIL"
    if hit not in events:
        return "NOT_REACHED"
    if not site or events != [body, hit, assertion]:
        return "INCONCLUSIVE"
    if not failures:
        return "PASS"
    if (
        len(failures) == 1
        and failures[0]["test"] == target
        and failures[0]["type"] == "AssertionError"
        and failures[0]["site"] == site
    ):
        return "MATCH"
    return "INCONCLUSIVE"


def classify(trials):
    """Two complete triples are required even when one observation is bad."""
    require(len(trials) == len(PHASES) * len(ROUNDS), "incomplete trial sequence")
    states = [state for state, _ in trials]
    for problem in ("TIMEOUT", "RUNNER_ERROR"):
        if problem in states:
            return problem
    signatures = [encode([state, record["receipt"]["result"]]) for state, record in trials]
    if signatures[:3] != signatures[3:]:
        return "INCONCLUSIVE"
    if states[0] == "FAIL":
        return "BASELINE_FAIL"
    if states[2] == "FAIL":
        return "RESTORE_FAIL"
    if "INCONCLUSIVE" in states:
        return "INCONCLUSIVE"
    if "NOT_REACHED" in states:
        return "NOT_REACHED"
    if signatures[0] != signatures[2]:
        return "INCONCLUSIVE"
    if trials[0][1]["receipt"]["result"]["started"] != trials[1][1]["receipt"]["result"]["started"]:
        return "INCONCLUSIVE"
    if states[:3] == ["PASS", "MATCH", "PASS"]:
        return "CAUGHT"
    if states[:3] == ["PASS", "PASS", "PASS"]:
        return "SURVIVED"
    return "INCONCLUSIVE"


def comparison(rows):
    labels = sorted({row["label"] for row in rows})
    eligible = {
        label: {
            r["case"]: r["verdict"]
            for r in rows
            if r["label"] == label and r["verdict"] in ("CAUGHT", "SURVIVED")
        }
        for label in labels
    }
    common = set.intersection(*(set(group) for group in eligible.values()))
    return {
        "common": sorted(common),
        "other_cases": sorted({r["case"] for r in rows} - common),
        "caught": {
            label: sum(group[c] == "CAUGHT" for c in common) for label, group in eligible.items()
        },
    }


def summarize(run_id, rows):
    counts = {key: sum(row["verdict"] == key for row in rows) for key in VERDICTS}
    valid = counts["CAUGHT"] + counts["SURVIVED"]
    code = 2 if valid != len(rows) else int(counts["SURVIVED"] > 0)
    return {
        "schema": 1,
        "run_id": run_id,
        "rows": rows,
        "counts": counts,
        "caught": counts["CAUGHT"],
        "eligible": valid,
        "comparison": comparison(rows),
        "exit": code,
    }


def markdown(report):
    lines = [
        "# FaultWitness",
        "",
        f"Run {report['run_id']}",
        "",
        "| Case | Check | Verdict | Baseline / mutant / restored (twice) |",
        "| --- | --- | --- | --- |",
    ]
    for row in report["rows"]:
        phases = [t["outcome"] for t in row["trials"]]
        summary = " / ".join(phases[:3]) + " · " + " / ".join(phases[3:]) if phases else "No trial"
        lines.append(f"| {row['case']} | {row['label']} | {row['verdict']} | {summary} |")
    ratio = f"{report['caught']}/{report['eligible']}" if report["eligible"] else "n/a"
    lines.extend(
        [
            "",
            f"Caught among eligible checks: {ratio}",
            "",
            " | ".join(f"{key} {n}" for key, n in report["counts"].items()),
            "",
        ]
    )
    paired = report["comparison"]
    total = len(paired["common"])
    if len(paired["caught"]) > 1:
        lines += ["## Same eligible cases across labels", ""]
        for label, caught in paired["caught"].items():
            lines.append(f"- {label} {caught}/{total}" if total else f"- {label} n/a")
        if paired["other_cases"]:
            lines += ["", "Outside this comparison: " + ", ".join(paired["other_cases"])]
        lines.append("")
    lines += ["## Evidence", ""]
    for row in report["rows"]:
        site = row["site"]
        details = f"{site['path']}:{site['line']}" if site else "unresolved assertion"
        files = row["trials"]
        span = f"{files[0]['file']} to {files[-1]['file']}" if files else row["patch"]["error"]
        lines += [
            f"### {row['case']} / {row['label']}",
            "",
            "    " + row["requirement"],
            "",
            f"Check `{row['test']}` at `{details}`. See {span}.",
            "",
        ]
    return "\n".join(lines)
