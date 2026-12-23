"""Local entry point. All user input is data."""
import argparse
import json
import sys
from pathlib import Path

from .analysis import analyze
from .render import render as render_page
from .model import Invalid, canonical, read, validate, validate_results


def main(argv=None):
    # Pipes on Windows inherit the local code page even when files use UTF-8.
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", newline="\n")
    cli = argparse.ArgumentParser(prog="python -m journeys")
    cli.add_argument("command", choices=["validate", "diff", "impact", "render", "verify"])
    cli.add_argument("definition", type=Path)
    cli.add_argument("--baseline", type=Path)
    cli.add_argument("--approved-digest")
    cli.add_argument("--evidence", type=Path)
    cli.add_argument("--revision")
    cli.add_argument("--changed", action="append", default=[])
    cli.add_argument("--output", type=Path)
    cli.add_argument("--enforce", action="store_true")
    args = cli.parse_args(argv)
    try:
        doc = validate(read(args.definition))
        baseline = validate(read(args.baseline)) if args.baseline and args.baseline.exists() else None
        results = validate_results(read(args.evidence)) if args.evidence and args.evidence.exists() else []
        report = analyze(doc, baseline=baseline, trusted_digest=args.approved_digest,
                         results=results, revision=args.revision, files=args.changed)
        if args.command == "render" and not args.output:
            print(render_page(doc, report), end="")
            return 0
        if args.output:
            args.output.mkdir(exist_ok=True, parents=True)
            artifacts = {"summary.json": json.dumps(report, indent=2, ensure_ascii=False, sort_keys=True) + "\n",
                         "definition.json": canonical(doc) + "\n",
                         "review.html": render_page(doc, report)}
            if baseline:
                artifacts["before.html"] = render_page(baseline, analyze(baseline))
                artifacts["before.json"] = canonical(baseline) + "\n"
            for name, content in artifacts.items():
                (args.output / name).write_bytes(content.encode())
        if args.command == "validate":
            print(canonical({"valid": True, "digest": report["digest"], "coverage": report["coverage"]}))
        else:
            print(canonical(report))
        if args.enforce:
            return {"passed": 0, "failed": 1, "review-required": 3, "unverified": 4}[report["status"]]
        return 0
    except (OSError, Invalid, UnicodeError) as exc:
        print(canonical({"error": exc.error if isinstance(exc, Invalid) else {"code": "io_error"}}))
        return 2


if __name__ == "__main__":
    sys.exit(main())
