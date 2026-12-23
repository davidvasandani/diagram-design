"""Read-only adapter for the repository's stdio server. No agent-selected baseline."""
from pathlib import Path
import os

from .analysis import analyze
from .model import Invalid, by_id, canonical, read, validate, validate_results
from .render import render

NAMES = {
    "list_journeys": "List journey IDs and labels in a project definition.",
    "get_journey": "Read one journey and its declared rules and tests.",
    "analyze_impact": "Trace possible effects of changed project paths in both versions.",
    "diff_journeys": "Compare the project definition against the configured baseline.",
    "verify_journey": "Check existing evidence for a revision without executing tests.",
    "render_journey": "Return the offline review HTML as text without publishing it.",
}
FIELDS = {
    "definition": {"type": "string", "description": "Project-relative JSON definition"},
    "journey": {"type": "string"},
    "changed": {"type": "array", "items": {"type": "string"}},
    "evidence": {"type": "string", "description": "Existing project-relative run JSON"},
    "revision": {"type": "string"},
}
TOOLS = [
    {"name": name, "description": description,
     "inputSchema": {"type": "object", "properties": FIELDS, "additionalProperties": False,
                     "required": ["definition", "journey"] if name == "get_journey" else ["definition"]},
     "annotations": {"readOnlyHint": True, "openWorldHint": False}}
    for name, description in NAMES.items()
]


def resolve(root, name):
    if not isinstance(name, str) or not name or Path(name).is_absolute() or Path(name).suffix != ".json":
        raise Invalid("invalid_path")
    path = (root / name).resolve()
    if not path.is_relative_to(root) or ".." in Path(name).parts:
        raise Invalid("invalid_path")
    return path


def call(name, args):
    if args.keys() - FIELDS.keys() or name not in NAMES:
        raise Invalid("invalid_argument")
    root = Path(os.environ["DIAGRAM_JOURNEY_ROOT"]).resolve(strict=True)
    doc = validate(read(resolve(root, args.get("definition"))))
    if name == "list_journeys":
        return [{"id": j["id"], "label": j["label"]} for j in doc["journeys"]]
    if name == "get_journey":
        jid = args.get("journey")
        flow = by_id(doc["journeys"]).get(jid)
        if not flow:
            raise Invalid("unknown_journey")
        rules = {r for e in flow["transitions"] for r in e["rules"]}
        return {"journey": flow, "rules": [r for r in doc["rules"] if r["id"] in rules],
                "tests": [t for t in doc["tests"] if t["journey"] == jid]}
    base = os.environ.get("DIAGRAM_JOURNEY_BASELINE")
    baseline = validate(read(resolve(root, base))) if base else None
    results = validate_results(read(resolve(root, args["evidence"]))) if "evidence" in args else []
    files = args.get("changed", [])
    if not isinstance(files, list) or not all(isinstance(f, str) for f in files):
        raise Invalid("invalid_paths")
    if "revision" in args and not isinstance(args["revision"], str):
        raise Invalid("invalid_revision")
    report = analyze(doc, baseline=baseline, trusted_digest=os.environ.get("DIAGRAM_JOURNEY_DIGEST"),
                     results=results, revision=args.get("revision"), files=files)
    return render(doc, report) if name == "render_journey" else report


def handler(name):
    def invoke(args):
        result = call(name, args)
        return [{"type": "text", "text": result if isinstance(result, str) else canonical(result)}]
    return invoke
