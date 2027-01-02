"""Deterministic scan protocol used by both producer and offline verifier."""

import re
from collections import Counter

from .mutations import apply
from .native import IDENTITY_FIELDS, canonical_id, identity_base, validate_native_paths
from .plan import fields
from .storage import compact, digest, encode, require


def same(a, b):
    return compact(a) == compact(b)


DECISIVE = ("CAUGHT", "KILLED", "SURVIVED")
PASS = ("pass", "skip", "xfail")


def request(context, edit=None, phase="map", number=0, selected=()):
    spec = context["spec"]
    hashes = spec["hashes"].copy()
    target = None
    if edit:
        path = edit["file"]
        target = dict(file=path, lines=edit["lines"])
        if phase == "mutant":
            hashes[path] = digest(apply(context["sources"][path].encode(), edit))
    result = dict(
        run=context["origin"],
        binding=digest(encode(spec)),
        hashes=hashes,
        paths=sorted(hashes),
        roots=spec["roots"],
        adapter=spec["adapter"],
        libraries=spec["libraries"],
        sources=sorted(context["sources"]) if not edit else [path],
        target=target,
        selected=list(selected),
        mutation=edit["id"] if edit else None,
        phase=phase,
        round=number,
        timeout=spec["timeout"],
        flags=["-I", "-B", "-S", "-X", "utf8"],
    )
    if "native" in spec:
        result["native"] = validate_native_paths(spec["adapter"], spec["native"], result["paths"])
    return result


def validate_identities(data, req):
    """Recompute every source-bound ID, reject noncanonical ordinals and ambiguous successes."""
    records = data["identities"]
    require(
        isinstance(records, list) and isinstance(data["tests"], list)
        and isinstance(data["test_paths"], list)
        and all(isinstance(p, str) and p in req["paths"] for p in data["test_paths"])
        and len(data["test_paths"]) == len(set(data["test_paths"]))
        and (data["issue"] is None or isinstance(data["issue"], str)),
        "invalid source identity collection",
    )
    counts = Counter()
    known = {}
    for record in records:
        fields(record, "id raw_id identity")
        ident = record["identity"]
        require(
            isinstance(ident, dict) and set(ident) == IDENTITY_FIELDS
            and ident["framework"] == req["adapter"]
            and isinstance(ident["path"], str) and ident["path"].endswith(".py") and ident["path"] in req["paths"]
            and isinstance(ident["callable_path"], str) and ident["callable_path"].endswith(".py") and ident["callable_path"] in req["paths"]
            and ident["path"] in data["test_paths"] and ident["callable_path"] in data["test_paths"]
            and all(isinstance(ident[k], str) for k in ("owner", "name", "callable"))
            and bool(ident["name"] and ident["callable"])
            and (ident["parameter"] is None or (req["adapter"] == "pytest" and isinstance(ident["parameter"], str)))
            and type(ident["line"]) is int and ident["line"] > 0
            and type(ident["occurrence"]) is int and ident["occurrence"] > 0
            and isinstance(record["raw_id"], str)
            and record["id"] == canonical_id(ident),
            "unbound or malformed source identity",
        )
        base = identity_base(ident)
        counts[base] += 1
        require(ident["occurrence"] == counts[base], "noncanonical test occurrence")
        require(record["id"] not in known, "duplicate canonical test ID")
        known[record["id"]] = record
    require(list(known) == data["collected"], "collection differs from source identities")
    if any(n > 1 for n in counts.values()):
        require(bool(data["issue"]), "ambiguous duplicate identities reported as successful")
    return known


def validate(record, req):
    fields(record, "request after timeout exit elapsed error receipt")
    require(
        same(record["request"], req) and record["after"] == req["hashes"],
        "phase identity or input mismatch",
    )
    code = record["exit"]
    require(
        type(record["timeout"]) is bool
        and type(record["elapsed"]) in (int, float)
        and record["elapsed"] >= 0
        and (code is None or type(code) is int),
        "invalid process data",
    )
    if record["timeout"]:
        require(record["receipt"] is None and code is None and not record["error"], "bad timeout")
        return {"problem": "TIMEOUT", "tests": []}
    if record["error"]:
        require(record["receipt"] is None and isinstance(record["error"], str), "bad process error")
        return {"problem": "RUNNER_ERROR", "tests": []}
    receipt = record["receipt"]
    fields(receipt, "request result")
    require(same(receipt["request"], req), "wrong receipt")
    data = receipt["result"]
    canonical = "native" in req
    if canonical:
        validate_native_paths(req["adapter"], req["native"], req["paths"])
    fields(data, "tests collected ambient intact issue test_paths" + (" identities" if canonical else ""))
    require(
        type(data["intact"]) is bool
        and type(data["collected"]) is list
        and all(isinstance(s, str) for s in data["collected"]),
        "invalid collection",
    )
    known = validate_identities(data, req) if canonical else None
    for test in data["tests"]:
        fields(test, "id status failures subtests seconds trace coverage" + (" identity raw_id" if canonical else ""))
        if canonical:
            require(test["id"] in known and same({k: test[k] for k in ("id", "raw_id", "identity")}, known[test["id"]]),
                    "executed test identity differs from collection")
        require(
            test["status"] in (*PASS, "fail", "xpass", "incomplete")
            and type(test["trace"]) is bool
            and type(test["seconds"]) in (int, float)
            and test["seconds"] >= 0
            and type(test["subtests"]) is int
            and test["subtests"] >= 0
            and test["id"] in data["collected"]
            and (not test["failures"] or test["status"] == "fail"),
            "invalid native test outcome",
        )
        for failure in test["failures"]:
            fields(failure, "type phase location hit message_sha256 site")
            require(
                re.fullmatch("[0-9a-f]{64}", failure["message_sha256"])
                and failure["phase"] in ("body", "setup", "teardown")
                and type(failure["hit"]) is bool,
                "invalid failure",
            )
            if failure["site"]:
                fields(failure["site"], "file span method")
                require(
                    failure["hit"]
                    and failure["phase"] == "body"
                    and failure["type"] == "builtins.AssertionError"
                    and failure["site"]["file"] in data["test_paths"]
                    and reached(test, req["target"], body=True),
                    "unsupported attribution",
                )
        for phase, group in test["coverage"].items():
            require(phase in ("setup", "body", "teardown"), "unknown phase")
            for path, lines in group.items():
                require(
                    path in req["sources"]
                    and all(type(n) is int and n > 0 for n in lines)
                    and lines == sorted(set(lines)),
                    "invalid coverage",
                )
    red = bool(data["issue"] or any(t["status"] in ("fail", "xpass") for t in data["tests"]))
    require(code == int(red), "worker exit disagrees with tests")
    return data


def reached(test, edit, body=False):
    return any(
        (not body or phase == "body")
        and set(edit["lines"]).intersection(group.get(edit["file"], []))
        for phase, group in test["coverage"].items()
    )


def signature(facts):
    return [(t["id"], t["status"], t["failures"], t["subtests"]) for t in facts["tests"]]


def problem(facts, control=None, expected=None):
    if facts.get("problem"):
        return facts["problem"]
    if facts["issue"]:
        return "RUNNER_ERROR" if facts["issue"].startswith("runner:") or not control else control
    if control and any(t["status"] in ("fail", "xpass") for t in facts["tests"]):
        return control
    ids = [t["id"] for t in facts["tests"]]
    if (
        not ids
        or not facts["intact"]
        or len(ids) != len(set(ids))
        or ids != (facts["collected"] if expected is None else expected)
        or any(not t["trace"] for t in facts["tests"])
    ):
        return "INCONCLUSIVE"
    return None


def detection(test, original, edit, ambient):
    failures = test["failures"]
    if test["status"] == "pass":
        return "PASS"
    if not failures or original["status"] != "pass" or any(f["phase"] != "body" for f in failures):
        return "INCONCLUSIVE"
    if any(f["type"] == "builtins.TypeError" for f in failures):
        return "INVALID_MUTATION"
    if any(
        f["type"] not in ("builtins.AssertionError", "Failed", "_pytest.outcomes.Failed")
        for f in failures
    ):
        return "INCONCLUSIVE"
    if not ambient and not (reached(original, edit) and reached(test, edit)):
        return "INCONCLUSIVE"
    if (
        len(failures) == 1
        and failures[0]["site"]
        and reached(original, edit, True)
        and reached(test, edit, True)
    ):
        return "CAUGHT"
    return "KILLED"


def evaluate(context, baseline, edit, fetch):
    mode = context["spec"]["mode"]
    before = {t["id"]: t for t in baseline["tests"]}
    selected = [k for k, t in before.items() if t["status"] == "pass" and reached(t, edit)]
    row = dict(
        edit,
        selected=selected,
        pairs=[],
        phases=[],
        seconds=0,
        mode=mode,
        scope="none",
        observations=[],
    )
    observed = []

    def finish(verdict, reason):
        row.update(verdict=verdict, reason=reason)
        return row

    def phase(name, n, subset=()):
        req = request(context, edit, name, n, subset)
        key = f"{edit['id']}-{len(row['phases']):02d}-{name}"
        record = fetch(key, req, edit)
        facts = validate(record, req)
        row["seconds"] += record["elapsed"]
        row["phases"].append(key)
        row["observations"].append(
            dict(
                phase=name,
                round=n,
                scope="selected" if subset else "full",
                seconds=record["elapsed"],
                exit=record["exit"],
                failures=[dict(test=t["id"], **f) for t in facts["tests"] for f in t["failures"]],
            )
        )
        observed.append(facts)
        return facts

    issue = problem(baseline, "BASELINE_FAIL")
    if issue:
        return finish(issue, baseline.get("issue") or "invalid original control")
    ambient = set(edit["lines"]).intersection(baseline["ambient"].get(edit["file"], []))
    if not any(t["status"] == "pass" for t in before.values()):
        return finish("INCONCLUSIVE", "no applicable passing tests")
    if not selected and not ambient:
        return finish("UNCOVERED", "no passing test visited the source lines")
    row["scope"] = "full"
    if mode == "quick":
        mutant = phase("mutant", 1, selected)
        row["scope"] = "selected" if selected else "full"
        for t in mutant["tests"]:
            if t["id"] in selected:
                row["pairs"].append(
                    dict(test=t["id"], verdict="INCONCLUSIVE", observed=t["status"])
                )
        return finish(
            problem(mutant, expected=selected or None) or "INCONCLUSIVE",
            "quick preview, no restored control or repeat",
        )

    rounds = []
    probe = None
    direct_repeat = False
    if mode == "strict":
        for n in (1, 2):
            rounds.append([phase(label, n) for label in ("baseline", "mutant", "restored")])
    else:
        if selected and len(selected) < len(before):
            probe = phase("mutant", 0, selected)
        # A selected pass cannot establish survival. Always corroborate with the full suite.
        mutant = phase("mutant", 1)
        restored = phase("restored", 1)
        rounds.append([baseline, mutant, restored])
        # A selected failure and a fresh full run can independently witness the
        # same direct assertion. Never shorten ambiguous or unattributed cases.
        if probe and not problem(probe, expected=selected) and not problem(mutant):
            failures = [t for t in mutant["tests"] if t["status"] == "fail"]
            direct_repeat = bool(
                failures
                and probe["collected"] == baseline["collected"]
                and signature(probe) == [s for s in signature(mutant) if s[0] in selected]
                and all(
                    t["id"] in selected and detection(t, before[t["id"]], edit, False) == "CAUGHT"
                    for t in failures
                )
                and all(
                    t["status"] == before[t["id"]]["status"]
                    for t in mutant["tests"]
                    if t["id"] not in selected and t["id"] in before
                )
            )
        if (
            problem(mutant)
            or problem(restored, "RESTORE_FAIL")
            or (not direct_repeat and signature(mutant) != signature(baseline))
            or signature(restored) != signature(baseline)
            or (
                probe
                and (
                    problem(probe, expected=selected)
                    or (not direct_repeat and any(t["status"] != "pass" for t in probe["tests"]))
                )
            )
        ):
            rounds.append([phase(label, 2) for label in ("baseline", "mutant", "restored")])
    for facts in observed:
        if facts.get("problem"):
            return finish(facts["problem"], "worker did not return usable evidence")
    if len(rounds) == 2:
        for a, b in zip(*rounds):
            if (signature(a), a["issue"]) != (signature(b), b["issue"]):
                return finish("FLAKY", "outcomes, failure sites or complete message hashes differ")
    for original, mutant, restored in rounds:
        for facts, control in (
            (original, "BASELINE_FAIL"),
            (restored, "RESTORE_FAIL"),
            (mutant, None),
        ):
            bad = problem(facts, control)
            if bad:
                return finish(
                    bad, facts["issue"] or "incomplete or failing " + str(control or "mutation")
                )
            if facts["collected"] != baseline["collected"]:
                return finish("INCONCLUSIVE", "collection changed")
        if signature(original) != signature(baseline) or signature(restored) != signature(baseline):
            return finish("FLAKY", "control differs from initial suite")
    mutant = rounds[0][1]
    if probe:
        subset = [s for s in signature(mutant) if s[0] in selected]
        if problem(probe, expected=selected) or subset != signature(probe):
            return finish("INCONCLUSIVE", "selected and full suite disagree")
    for t in mutant["tests"]:
        name = t["id"]
        previous = before[name]
        if previous["status"] != "pass":
            if t["status"] != previous["status"]:
                return finish("INCONCLUSIVE", "skip or expected-failure status changed")
            continue
        if name in selected or t["status"] != "pass":
            common_ambient = ambient.intersection(mutant["ambient"].get(edit["file"], []))
            verdict = detection(t, previous, edit, common_ambient)
            row["pairs"].append(dict(test=name, verdict=verdict, observed=t["status"]))
    results = {p["verdict"] for p in row["pairs"]}
    if "INVALID_MUTATION" in results:
        return finish("INVALID_MUTATION", "TypeError during changed behavior, review operand types")
    if direct_repeat and len(rounds) == 1 and results <= {"CAUGHT", "PASS"} and "CAUGHT" in results:
        return finish("CAUGHT", "identical direct assertion in selected and full runs")
    for verdict in ("CAUGHT", "KILLED"):
        if verdict in results and len(rounds) == 2:
            return finish(verdict, "matching full-suite failures with passing controls")
    if results - {"PASS"} or signature(mutant) != signature(baseline):
        return finish(
            "INCONCLUSIVE", "failure without reproducible test evidence or changed subtests"
        )
    if not (
        any(reached(t, edit) and t["status"] == "pass" for t in mutant["tests"])
        or ambient.intersection(mutant["ambient"].get(edit["file"], []))
    ):
        return finish("INCONCLUSIVE", "changed site was not observed on the mutant")
    if edit["operator"] == "arithmetic" and edit["before"] in ("+", "-"):
        row["hint"] = "If the offset is always zero in this domain, check for equivalence."
    return finish("SURVIVED", "complete suite passed with unchanged test outcomes and controls")


LEGACY_REPORT_VERSIONS = ("1.0.0rc2", "1.0.0rc3", "1.0.0rc4")


def supports_preflight(ctx):
    # Deliberately preserve older report semantics. Replay separately rejects
    # unknown protocol versions; future supported versions inherit RC5 behavior.
    return ctx["spec"]["version"] not in LEGACY_REPORT_VERSIONS


def preflight_reason(ctx, baseline):
    if not supports_preflight(ctx):
        return None
    return problem(baseline, "BASELINE_FAIL") or (
        "NO_PASSING_TESTS" if not any(t["status"] == "pass" for t in baseline["tests"]) else None
    )


def summarize(ctx, baseline, rows, skipped, run_id, *, planned=None):
    counts = dict(Counter(r["verdict"] for r in rows))
    total = sum(counts.get(k, 0) for k in DECISIVE)
    detected = total - counts.get("SURVIVED", 0)
    issue = problem(baseline, "BASELINE_FAIL")
    applicable = [t for t in baseline["tests"] if t["status"] == "pass"]
    partial = (
        total < len(rows)
        or any(x["reason"].startswith("source:") for x in skipped)
        or ctx["spec"]["mode"] == "quick"
    )
    code = (
        3
        if issue or not rows or not applicable
        else 2
        if partial
        else int(bool(counts.get("SURVIVED")))
    )
    report = dict(
        schema=2,
        run_id=run_id,
        origin=ctx["origin"],
        mode=ctx["spec"]["mode"],
        adapter=ctx["spec"]["adapter"],
        cached=run_id != ctx["origin"],
        counts=counts,
        exit=code,
        eligible=total,
        partial=partial or code == 3,
        score=100 * detected / total if total else None,
        detected=detected,
        rows=rows,
        skipped=skipped,
        tests=baseline["tests"],
        problem=baseline.get("issue") or issue,
        uncovered=sorted({(r["file"], r["line"]) for r in rows if r["verdict"] == "UNCOVERED"}),
    )
    if supports_preflight(ctx):
        blocker = preflight_reason(ctx, baseline)
        planned = len(rows) if planned is None else planned
        require(type(planned) is int and planned >= 0, "invalid planned count")
        require(
            (not rows if blocker else planned == len(rows)),
            "preflight does not agree with candidate observations",
        )
        # A real mutation attempt is evidenced by a mutant-phase observation.
        # Uncovered candidates and rejected baselines are never actual trials.
        attempted = sum(any(o["phase"] == "mutant" for o in r["observations"]) for r in rows)
        report.update(
            planned=planned,
            attempted=attempted,
            unattempted=planned - attempted,
            phase_count=sum(len(r["observations"]) for r in rows),
            preflight=(dict(verdict=blocker, reason=baseline.get("issue") or blocker) if blocker else None),
        )
        if blocker:
            report["problem"] = report["problem"] or blocker
    return report
