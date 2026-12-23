"""Version 1 of the journey and run formats. Only local, declarative data."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path


class Invalid(ValueError):
    def __init__(self, code, path="$"):
        self.error = {"code": code, "path": path}
        super().__init__(f"{code} at {path}")


def canonical(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value):
    return hashlib.sha256(canonical(value).encode()).hexdigest()


def read(path):
    def unique(items):
        obj = {}
        for key, value in items:
            if key in obj:
                raise Invalid("duplicate_key")
            obj[key] = value
        return obj

    if not Path(path).is_file():
        raise Invalid("missing_file")
    with Path(path).open("rb") as stream:
        data = stream.read(1_048_577)
    if len(data) > 1_048_576:
        raise Invalid("file_too_large")
    try:
        return json.loads(data.decode("utf-8"), object_pairs_hook=unique)
    except Invalid:
        raise
    except (RecursionError, ValueError):
        raise Invalid("invalid_json") from None


# The same small vocabulary drives authoring schemas and offline runtime checks.
def obj(**fields):
    return {"type": "object", "additionalProperties": False,
            "properties": {k.rstrip("?"): v for k, v in fields.items()},
            "required": [k for k in fields if not k.endswith("?")]}


def array(items, minimum=0, maximum=256):
    return {"type": "array", "minItems": minimum, "maxItems": maximum, "items": items}


def enum(*values):
    return {"type": "string", "enum": list(values)}


ID = {"type": "string", "pattern": "^[a-z][a-z0-9-]{0,62}$"}
TEXT = {"type": "string", "maxLength": 512, "pattern": r"\S"}
VERSION = {"type": "integer", "minimum": 1}
STEP = obj(id=ID, actor=ID, label=TEXT, required={"type": "boolean"}, permissions=array(ID))
EDGE = obj(id=ID, source=ID, condition=TEXT, rules=array(ID, 1, 16), exception={"type": "boolean"},
           **{"target?": ID, "outcome?": ID, "handoff?": ID, "expected?": TEXT})
FLOW = obj(id=ID, label=TEXT, entry=ID, steps=array(STEP, 1), transitions=array(EDGE, 1),
           outcomes=array(obj(id=ID, expected=TEXT), 1),
           **{"links?": array(obj(id=ID, source=ID, journey=ID, reason=TEXT))})
BINDING = obj(id=ID, journey=ID, transition=ID, location=TEXT)
DEFINITION = obj(schemaVersion={"type": "integer", "const": 1}, version=VERSION,
                 actors=array(obj(id=ID, label=TEXT), 1, 16), rules=array(obj(id=ID, statement=TEXT), 1),
                 journeys=array(FLOW, 1, 64), tests=array(BINDING, maximum=2048),
                 paths=array(obj(prefix=TEXT, journey=ID)), **{"skin?": enum("paper", "dark")})
RESULT = obj(rule=ID, test=ID, revision=TEXT, status=enum("passed", "failed", "skipped"),
             provenance=enum("application", "sandbox", "fixture", "simulated"), reference=TEXT)
EVIDENCE = obj(schemaVersion={"type": "integer", "const": 1}, results=array(RESULT, maximum=8192))


def schema(shape):
    return {"$schema": "https://json-schema.org/draft/2020-12/schema", **shape}


def check(value, shape, path="$"):
    kind = shape["type"]
    if type(value) is not {"object": dict, "array": list, "string": str, "integer": int, "boolean": bool}[kind]:
        raise Invalid("expected_" + kind, path)
    if kind == "object":
        properties = shape["properties"]
        for name in shape["required"]:
            if name not in value:
                raise Invalid("missing_field", path + "." + name)
        if value.keys() - properties.keys():
            raise Invalid("unknown_field", path)
        for name in sorted(value):
            check(value[name], properties[name], path + "." + name)
    elif kind == "array":
        if not shape["minItems"] <= len(value) <= shape["maxItems"]:
            raise Invalid("array_size", path)
        for i, item in enumerate(value):
            check(item, shape["items"], f"{path}[{i}]")
    elif kind == "string":
        if ("enum" in shape and value not in shape["enum"] or
                len(value) > shape.get("maxLength", 512) or
                not re.search(shape.get("pattern", ""), value) or
                re.search(r"[\x00-\x1f\x7f\ud800-\udfff]", value)):
            raise Invalid("invalid_string", path)
    elif kind == "integer":
        if value < shape.get("minimum", 1) or value != shape.get("const", value):
            raise Invalid("invalid_version", path)


def by_id(items):
    return {item["id"]: item for item in items}


def distinct(values, path):
    if len(set(values)) != len(values):
        raise Invalid("duplicate_id", path)


def validate(doc):
    check(doc, DEFINITION)
    if len(canonical(doc)) > 1_048_576:
        raise Invalid("file_too_large")
    for field in ("actors", "rules", "journeys", "tests"):
        distinct([item["id"] for item in doc[field]], field)
    actors, rules, flows = (by_id(doc[k]) for k in ("actors", "rules", "journeys"))
    edges = set()
    for jid, flow in flows.items():
        for field in ("steps", "transitions", "outcomes"):
            distinct([item["id"] for item in flow[field]], f"{jid}.{field}")
        steps, outcomes = by_id(flow["steps"]), by_id(flow["outcomes"])
        if flow["entry"] not in steps:
            raise Invalid("unknown_entry", jid)
        distinct([link["id"] for link in flow.get("links", [])], f"{jid}.links")
        for link in flow.get("links", []):
            if link["source"] not in steps or link["journey"] not in flows:
                raise Invalid("invalid_link", jid + "." + link["id"])
        links = {sid: [] for sid in steps}
        for sid, step in steps.items():
            if step["actor"] not in actors:
                raise Invalid("unknown_actor", f"{jid}.{sid}")
            distinct(step["permissions"], f"{jid}.{sid}.permissions")
        for edge in flow["transitions"]:
            loc = jid + "." + edge["id"]
            if edge["source"] not in steps or ("target" in edge and edge["target"] not in steps):
                raise Invalid("unknown_step", loc)
            if ("target" in edge) == ("outcome" in edge) or ("outcome" in edge and edge["outcome"] not in outcomes):
                raise Invalid("invalid_outcome", loc)
            if "expected" in edge and "target" not in edge:
                raise Invalid("unexpected_milestone", loc)
            if "handoff" in edge and ("outcome" not in edge or edge["handoff"] not in flows):
                raise Invalid("invalid_handoff", loc)
            distinct(edge["rules"], loc + ".rules")
            if set(edge["rules"]) - rules.keys():
                raise Invalid("unknown_rule", loc)
            links[edge["source"]].append(edge)
            edges.add((jid, edge["id"]))
        seen, ends, queue = set(), set(), [flow["entry"]]
        while queue:
            sid = queue.pop()
            if sid in seen:
                continue
            seen.add(sid)
            if not links[sid]:
                raise Invalid("dead_end", f"{jid}.{sid}")
            for edge in links[sid]:
                if "target" in edge:
                    queue.append(edge["target"])
                else:
                    ends.add(edge["outcome"])
        for sid, step in steps.items():
            if step["required"] and sid not in seen:
                raise Invalid("unreachable_step", f"{jid}.{sid}")
        if outcomes.keys() - ends:
            raise Invalid("unreachable_outcome", jid)
    for test in doc["tests"]:
        if (test["journey"], test["transition"]) not in edges:
            raise Invalid("unknown_transition", test["id"])
    for hint in doc["paths"]:
        if hint["journey"] not in flows:
            raise Invalid("unknown_journey", hint["prefix"])
    return doc


def validate_results(data):
    check(data, EVIDENCE)
    results = data["results"]
    distinct([(r["test"], r["rule"]) for r in results], "results")
    return results
