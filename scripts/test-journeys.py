"""Contract tests for optional journeys. All data is fictional."""
from __future__ import annotations

import copy
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from journeys.analysis import analyze, compare
from journeys.model import (DEFINITION, EVIDENCE, Invalid, canonical, digest, read, schema,
                            validate, validate_results)
from journeys.render import render
sys.path.insert(0, str(ROOT / "skills/diagram-design/scripts"))
from verify_geometry import check as geometry

EXAMPLES = ROOT / "journeys/examples"
SOURCE = EXAMPLES / "library.json"
RUN = EXAMPLES / "run.json"
SERVER = ROOT / "skills/diagram-design/scripts/mcp_server.py"


def cli(*args, status=0):
    result = subprocess.run([sys.executable, "-I", str(ROOT / "journeys/runner.py"), *map(str, args)],
                            capture_output=True, encoding="utf-8", timeout=30)
    if result.returncode != status:
        raise AssertionError(result.stderr + result.stdout[:400])
    return json.loads(result.stdout)


def rpc(root, name, **args):
    req = {"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": name, "arguments": args}}
    env = {k: v for k, v in os.environ.items() if not k.startswith("DIAGRAM_JOURNEY_")}
    env["DIAGRAM_JOURNEY_ROOT"] = str(root)
    response = subprocess.run([sys.executable, "-I", str(SERVER)], input=json.dumps(req)+"\n",
                              env=env, capture_output=True, encoding="utf-8", timeout=30, check=True)
    return json.loads(response.stdout)["result"]


class Journeys(unittest.TestCase):
    def setUp(self):
        self.doc = validate(read(SOURCE))
        self.proposal = copy.deepcopy(self.doc)
        self.flow = self.proposal["journeys"][0]
        self.results = validate_results(read(RUN))

    def test_contract_and_normalization(self):
        for kind, spec in [("journeys", DEFINITION), ("evidence", EVIDENCE)]:
            self.assertEqual(read(ROOT / f"journeys/{kind}.schema.json"), schema(spec))
        self.assertEqual(digest(self.doc), digest(dict(reversed(list(self.doc.items())))))
        self.flow["transitions"].reverse()
        self.assertNotEqual(digest(self.doc), digest(self.proposal))
        self.assertEqual([c["kind"] for c in compare(self.doc, self.proposal)], ["order"])
        self.assertIn("missing-test", {r["status"] for r in cli("validate", SOURCE)["coverage"]})

    def test_utf8_output_on_legacy_code_pages(self):
        result = subprocess.run([sys.executable, "-m", "journeys", "render", str(SOURCE)],
                                cwd=ROOT, env={**os.environ, "PYTHONIOENCODING": "cp1252"},
                                capture_output=True, check=True, timeout=30)
        self.assertEqual(result.stdout, render(self.doc, analyze(self.doc)).encode("utf-8"))

    def test_invalid(self):
        for code, edit in [
            ("duplicate_id", lambda f: f["steps"].append(f["steps"][0])),
            ("unknown_actor", lambda f: f["steps"][0].update(actor="unknown")),
            ("unknown_step", lambda f: f["transitions"][0].update(target="unknown")),
            ("unknown_rule", lambda f: f["transitions"][0].update(rules=["unknown"])),
            ("invalid_handoff", lambda f: f["transitions"][2].update(handoff="absent")),
            ("invalid_outcome", lambda f: f["transitions"][0].update(outcome="ready")),
            ("invalid_outcome", lambda f: f["transitions"][1].update(outcome="absent")),
            ("unreachable_step", lambda f: f["steps"].append(dict(f["steps"][0], id="lost"))),
            ("unknown_field", lambda f: f.update(approved=True)),
        ]:
            with self.subTest(code=code):
                doc = copy.deepcopy(self.doc)
                edit(doc["journeys"][0])
                with self.assertRaises(Invalid) as failure:
                    validate(doc)
                self.assertEqual(failure.exception.error["code"], code)
        with tempfile.TemporaryDirectory() as temp:
            bad = Path(temp) / "duplicate.json"
            bad.write_text('{"a":0,"a":1}', encoding="utf-8")
            self.assertEqual(cli("validate", bad, status=2), {"error": {"code": "duplicate_key", "path": "$"}})

    def test_removed_approval_and_renamed_ids(self):
        self.flow["steps"][1]["permissions"] = []
        self.flow["transitions"][2].update(condition="No release needed", id="dispatch")
        self.proposal["tests"][2]["transition"] = "dispatch"
        self.proposal["rules"][1]["statement"] += " Except on holidays."
        changes = compare(self.doc, validate(self.proposal))
        self.assertTrue({"permissions", "rule", "transition", "condition", "binding"} <= {c["kind"] for c in changes})
        self.assertTrue(analyze(self.proposal, baseline=self.doc, trusted_digest=digest(self.doc))["reviewRequired"])

    def test_removed_link_and_transitive_cycle(self):
        # Deliberately give the downstream flow an independent rule.
        del self.doc["journeys"][0]["links"]
        self.doc["journeys"][1]["transitions"][0]["rules"] = ["receipt"]
        third = copy.deepcopy(self.doc["journeys"][1])
        third["id"] = "return"
        third["transitions"][-1]["handoff"] = "reserve"
        self.doc["journeys"].append(third)
        self.doc["journeys"][1]["transitions"][-1]["handoff"] = "return"
        after = copy.deepcopy(self.doc)
        del after["journeys"][0]["transitions"][2]["handoff"]
        report = analyze(validate(after), baseline=validate(self.doc), files=["elsewhere"])
        effects = report["affected"]
        self.assertEqual(effects["unmapped"], ["elsewhere"])
        self.assertEqual(sorted(effects["suspected"]), ["deliver", "reserve", "return"])
        self.assertIn("before handoff reserve/send", effects["suspected"]["deliver"])
        self.assertFalse(report["failed"])

    def test_cosmetic_and_shared_rule(self):
        self.flow["label"] = "A different heading"
        self.proposal["skin"] = "dark"
        report = analyze(self.proposal, baseline=self.doc, trusted_digest=digest(self.doc), files=["lib/reservations/a"])
        self.assertFalse(report["reviewRequired"])
        self.assertTrue(report["unverified"])
        self.assertIn("shares available with reserve", report["affected"]["suspected"]["deliver"])
        self.proposal["rules"][1]["statement"] = "Review again"
        self.assertIn("rule available", analyze(self.proposal, baseline=self.doc)["affected"]["suspected"]["deliver"])

    def test_evidence_and_exit_codes(self):
        self.doc["tests"].append(dict(self.doc["tests"][0], id="waiting", transition="wait"))
        baseline = digest(self.doc)
        results = [dict(self.results[0], test=r["test"], rule=r["rule"]) for r in analyze(self.doc)["coverage"]]
        with tempfile.TemporaryDirectory() as temp:
            base, proposed, run = [Path(temp)/name for name in ("base.json", "new.json", "results.json")]
            base.write_text(canonical(self.doc), encoding="utf-8")
            def verify(code, enforce=True):
                proposed.write_text(canonical(self.doc), encoding="utf-8")
                run.write_text(canonical({"schemaVersion": 1, "results": results}), encoding="utf-8")
                return cli("verify", proposed, "--baseline", base, "--approved-digest", baseline,
                           "--evidence", run, "--revision", "demo", "--changed", "lib/delivery/refactor",
                           *(["--enforce"] if enforce else []), status=code)
            self.assertEqual(verify(0)["status"], "passed")
            results[0]["status"] = "failed"
            self.assertTrue(verify(1)["failed"])
            self.assertTrue(verify(0, False)["failed"])
            results[0]["status"] = "skipped"
            self.assertTrue(verify(4)["unverified"])
            results[0].update(status="passed", revision="yesterday")
            self.assertEqual(verify(4)["coverage"][0]["status"], "stale")
            results[0].update(revision="demo", provenance="simulated")
            self.assertEqual(verify(4)["coverage"][0]["status"], "simulated")
            results[0]["provenance"] = "application"
            self.doc["rules"][0]["statement"] += " On weekdays only."
            self.assertTrue(verify(3)["reviewRequired"])
            self.doc = read(base)
            self.doc["tests"].pop()
            self.assertEqual(verify(4)["removedOrChangedTests"], ["waiting"])
            base.unlink()
            self.assertFalse(verify(4)["baseline"]["trusted"])

    def test_mcp_parity(self):
        args = dict(definition="library.json", evidence="run.json", revision="demo")
        report = cli("verify", SOURCE, "--evidence", RUN, "--revision", "demo")
        for name in ("verify_journey", "diff_journeys", "analyze_impact"):
            response = rpc(EXAMPLES, name, **args)
            self.assertFalse(response["isError"])
            self.assertEqual(json.loads(response["content"][0]["text"]), report)
        self.assertTrue(report["reviewRequired"])
        self.assertEqual(rpc(EXAMPLES, "render_journey", **args)["content"][0]["text"], render(self.doc, report))
        self.assertIn("reserve", rpc(EXAMPLES, "list_journeys", **args)["content"][0]["text"])
        self.assertIn("active", rpc(EXAMPLES, "get_journey", journey="reserve", **args)["content"][0]["text"])
        for key, value in [("definition", "../journeys.schema.json"), ("evidence", str(RUN)),
                           ("command", "whoami"), ("approved", True), ("baseline", "library.json")]:
            self.assertTrue(rpc(EXAMPLES, "verify_journey", **{**args, key: value})["isError"])
        if os.name != "nt":
            with tempfile.TemporaryDirectory() as root:
                (Path(root)/"link.json").symlink_to(SOURCE)
                self.assertTrue(rpc(root, "list_journeys", definition="link.json")["isError"])

    def test_render(self):
        sample = (EXAMPLES/"review.html").read_text(encoding="utf-8")
        self.assertEqual(sample, render(self.doc, analyze(self.doc, results=self.results, revision="demo")))
        self.assertIn('data-trace-missing="true"', sample)
        with tempfile.TemporaryDirectory() as temp:
            for _ in range(2):
                cli("diff", SOURCE, "--baseline", SOURCE, "--evidence", RUN, "--revision", "demo", "--output", temp)
                self.assertEqual((Path(temp)/"review.html").read_bytes(), sample.encode())
                self.assertEqual(geometry(Path(temp)/"before.html"), [])
            self.assertEqual(geometry(Path(temp)/"review.html"), [])
        ids = re.findall(r' id="([^"]+)"', sample)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertTrue(set(re.findall(r'href="#([^"]+)"', sample)) <= set(ids))
        self.flow["label"] = '<script>alert("no")</script>'
        self.assertNotIn("<script", render(self.proposal, analyze(self.proposal)))

    def test_action_in_isolation(self):
        if os.name == "nt":
            self.skipTest("Bash composite action")
        import textwrap
        script = (ROOT/"journeys/action.yml").read_text(encoding="utf-8").split("run: |", 1)[1]
        with tempfile.TemporaryDirectory() as tmp:
            outputs = Path(tmp)/"outputs"
            env = {**os.environ, "MODULE": str(ROOT/"journeys"), "DEFINITION": str(SOURCE),
                   "RUNNER_TEMP": tmp, "GITHUB_OUTPUT": str(outputs), "EVIDENCE": str(RUN),
                   "REVISION": "demo", "CHANGED": "lib/delivery/a b.py\nother", "ENFORCE": "false",
                   "BASELINE": str(SOURCE), "APPROVED": digest(self.doc)}
            # A caller's working directory must not supply the Python package.
            (Path(tmp)/"journeys.py").write_text("raise RuntimeError()", encoding="utf-8")
            for flag, code in [("false", 0), ("true", 4)]:
                result = subprocess.run(["bash", "-eu", "-c", textwrap.dedent(script)],
                                        cwd=tmp, env={**env, "ENFORCE": flag}, timeout=30)
                self.assertEqual(result.returncode, code)
                out = Path(outputs.read_text().splitlines()[-1].split("=", 1)[1])
                summary = read(out/"summary.json")
                self.assertEqual(summary["affected"]["unmapped"], ["other"])
                self.assertTrue(summary["baseline"]["trusted"])
                self.assertTrue((out/"before.html").exists() and (out/"review.html").exists())

    def test_browser(self):
        try:
            from playwright.sync_api import sync_playwright
        except ImportError:
            self.skipTest("Install Playwright to check the rendered geometry")
        self.flow["steps"][0]["label"] = "Long label & <angle> " * 22
        self.proposal["actors"][0]["label"] = "A" * 160
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            page = browser.new_page(viewport={"width": 390, "height": 844})
            requests = []
            page.on("request", lambda req: requests.append(req.url))
            page.set_content(render(self.proposal, analyze(self.proposal)))
            self.assertEqual(requests, [])
            self.assertEqual(page.locator("h2").first.inner_text(), self.flow["label"])
            self.assertEqual(page.get_by_role("img").count(), 2)
            self.assertTrue(page.evaluate("""() => [...document.querySelectorAll('svg')].every(svg => {
                const view = svg.viewBox.baseVal
                const boxes = [...svg.querySelectorAll('text')].map(t => t.getBBox())
                return boxes.every((a,i) => a.x >= 0 && a.y >= 0 && a.x+a.width <= view.width &&
                    a.y+a.height <= view.height && boxes.slice(i+1).every(b =>
                    a.x+a.width <= b.x || a.y+a.height <= b.y || b.x+b.width <= a.x || b.y+b.height <= a.y))
            })"""))
            browser.close()


if __name__ == "__main__":
    unittest.main()
