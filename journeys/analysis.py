"""Compare stable IDs and bind only the consumer's actual run to this revision."""
from __future__ import annotations

from collections import defaultdict, deque

from .model import by_id, digest


def components(doc):
    """Return stable, typed keys. Order matters for steps and branch precedence."""
    parts = {}
    for actor in doc["actors"]:
        parts["actor", actor["id"]] = True
        parts["wording", "actor", actor["id"]] = actor["label"]
    for rule in doc["rules"]:
        parts["rule", rule["id"]] = rule["statement"]
    for flow in doc["journeys"]:
        j = flow["id"]
        parts["entry", j] = flow["entry"]
        parts["wording", j] = flow["label"]
        for field in ("steps", "transitions"):
            parts["order", j, field] = [item["id"] for item in flow[field]]
        for step in flow["steps"]:
            key = j, step["id"]
            parts["step", *key] = [step["actor"], step["required"]]
            parts["permissions", *key] = sorted(step["permissions"])
            parts["wording", "step", *key] = step["label"]
        for edge in flow["transitions"]:
            key = j, edge["id"]
            parts["transition", *key] = [edge["source"], edge.get("target"), edge.get("outcome")]
            parts["dependencies", *key] = sorted(edge["rules"])
            for field in ("condition", "exception", "handoff", "expected"):
                if field in edge:
                    parts[field, *key] = edge[field]
        for link in flow.get("links", []):
            parts["link", j, link["id"]] = link
        for end in flow["outcomes"]:
            parts["outcome", j, end["id"]] = end["expected"]
    for test in doc["tests"]:
        parts["binding", test["id"]] = test
    parts["layout", "skin"] = doc.get("skin", "paper")
    parts["mapping", "paths"] = doc["paths"]
    parts["metadata", "version"] = doc["version"]
    return parts


def compare(before, after):
    if before is None:
        return []
    old, new = components(before), components(after)
    changes = []
    for key in sorted(old.keys() | new.keys()):
        if old.get(key) != new.get(key):
            kind, *ids = key
            changes.append({"kind": kind, "ids": ids, "before": old.get(key), "after": new.get(key),
                            "behavior": kind not in {"wording", "layout", "binding", "mapping", "metadata"}})
    return changes


def impact(before, after, changes, files):
    reasons = defaultdict(set)
    links = defaultdict(set)
    consumers = defaultdict(set)
    actors = defaultdict(set)
    unmapped = set(files)
    for version, doc in (("before", before), ("after", after)):
        if doc is None:
            continue
        for flow in doc["journeys"]:
            jid = flow["id"]
            for link in flow.get("links", []):
                links[jid].add((link["journey"], f"{version} {jid}/{link['source']} · {link['reason']}"))
            for step in flow["steps"]:
                actors[step["actor"]].add(jid)
            for edge in flow["transitions"]:
                for rule in edge["rules"]:
                    consumers[rule].add(jid)
                if "handoff" in edge:
                    links[jid].add((edge["handoff"], f"{version} handoff {jid}/{edge['id']}"))
        for hint in doc["paths"]:
            for file in files:
                if file.startswith(hint["prefix"]):
                    reasons[hint["journey"]].add("path " + file)
                    unmapped.discard(file)
    for change in changes:
        kind, ids = change["kind"], change["ids"]
        if kind == "binding":
            for binding in (change["before"], change["after"]):
                if binding:
                    reasons[binding["journey"]].add("test binding " + ids[0])
        if not change["behavior"]:
            continue
        affected = {ids[0]}
        if kind == "actor":
            affected = actors[ids[0]]
        elif kind == "rule":
            affected = consumers[ids[0]]
        for jid in affected:
            reasons[jid].add(kind + " " + "/".join(ids))

    # Traverse both graphs, including edges that disappeared in the proposal.
    shared = defaultdict(set)
    for rule, users in consumers.items():
        for jid in users:
            shared[jid].add(rule)
    queue = deque(sorted(reasons))
    seen = set()
    visited_rules = set()
    while queue:
        jid = queue.popleft()
        if jid in seen:
            continue
        seen.add(jid)
        for target, why in sorted(links[jid]):
            reasons[target].add(why)
            queue.append(target)
        for rule in sorted(shared[jid] - visited_rules):
            visited_rules.add(rule)
            for target in sorted(consumers[rule] - {jid}):
                reasons[target].add(f"shares {rule} with {jid}")
                queue.append(target)
    return {"suspected": {jid: sorted(reasons[jid]) for jid in sorted(reasons)}, "unmapped": sorted(unmapped)}


def coverage(doc, results, revision):
    bindings = defaultdict(list)
    for test in doc["tests"]:
        bindings[test["journey"], test["transition"]].append(test)
    observed = {(r["test"], r["rule"]): r for r in results}
    rows = []
    for journey in doc["journeys"]:
        for edge in journey["transitions"]:
            key = journey["id"], edge["id"]
            for rule in edge["rules"]:
                for test in bindings[key] or [None]:
                    tid = test["id"] if test else None
                    result = observed.get((tid, rule))
                    if not test:
                        status = "missing-test"
                    elif not result:
                        status = "missing-result"
                    elif not revision or result["revision"] != revision:
                        status = "stale"
                    elif result["provenance"] in ("fixture", "simulated"):
                        status = result["provenance"]
                    else:
                        status = result["status"]
                    rows.append({"journey": key[0], "transition": key[1], "rule": rule,
                                 "test": tid, "status": status, "evidence": result})
    return rows


def analyze(doc, *, baseline=None, trusted_digest=None, results=(), revision=None, files=()):
    before = digest(baseline) if baseline else None
    trusted = bool(before and trusted_digest == before)
    changes = compare(baseline, doc)
    rows = coverage(doc, results, revision)
    effects = impact(baseline, doc, changes, files)
    removed = []
    if baseline:
        old = by_id(baseline["tests"])
        new = by_id(doc["tests"])
        removed = sorted(tid for tid in old if new.get(tid) != old[tid])
    needed = any(c["behavior"] or c["kind"] == "metadata" for c in changes)
    failed = [r for r in rows if r["status"] == "failed"]
    gaps = [r for r in rows if r["status"] not in ("passed", "failed")]
    unverified = bool(gaps or removed or not trusted or effects["unmapped"])
    return {
        "digest": digest(doc), "version": doc["version"], "revision": revision,
        "baseline": {"digest": before, "trusted": trusted}, "changes": changes,
        "reviewRequired": needed or not trusted, "unverified": unverified,
        "affected": effects, "coverage": rows, "removedOrChangedTests": removed,
        "failed": bool(failed),
        "status": "failed" if failed else "review-required" if needed else "unverified" if unverified else "passed",
    }
