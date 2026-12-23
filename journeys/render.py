"""Offline swimlanes and the equivalent reading-order trace."""
from collections import defaultdict
from html import escape
from textwrap import wrap

from .model import by_id, canonical

CSS = """
:root{--bg:#faf9f5;--ink:#253046;--dim:#495872;--line:#b5bbc2;--accent:#aa391c;--card:#fff}
.dark{--bg:#192235;--ink:#faf9f5;--dim:#c2cde1;--line:#67748b;--accent:#ffa083;--card:#24304a}
*{box-sizing:border-box}
body{background:var(--bg);color:var(--ink);margin:auto;max-width:1280px;padding:min(4vw,56px) min(3vw,22px);font:16px/1.55 system-ui;overflow-wrap:anywhere}
h1,h2{font:normal clamp(28px,4vw,50px)/1.12 Georgia,serif;margin:.35em 0}
h2{font-size:32px}h3{font-size:18px}
a{color:var(--accent);text-underline-offset:3px}
small,code,th{font:13px/1.5 monospace;color:var(--dim)}
header,section{border-top:1px solid var(--line);margin:28px 0;padding-top:20px}
header{border-top:4px solid var(--accent)}
nav{display:flex;gap:16px;flex-wrap:wrap}
figure{overflow:auto;margin:20px 0;border:1px solid var(--line)}
svg{display:block;min-width:100%;font:14px monospace;fill:var(--ink)}
table{border-collapse:collapse;width:100%;table-layout:fixed}
th{text-transform:uppercase;letter-spacing:.08em}
td,th{border-top:1px solid var(--line);vertical-align:top;text-align:left;padding:12px 8px}
td:first-child{padding-left:0}strong{color:var(--accent)}
:target{outline:2px solid var(--accent);outline-offset:3px}
@media(max-width:620px){td,th{padding:6px 3px}body{font-size:14px}}
"""


def label(x, y, lines, color="ink", size=14):
    return "".join(f'<text x="{x}" y="{y+i*20}" style="fill:var(--{color});font-size:{size}px">{escape(line)}</text>'
                   for i, line in enumerate(lines))


def swimlane(flow, actors):
    jid = flow["id"]
    steps, outcomes = by_id(flow["steps"]), by_id(flow["outcomes"])
    lanes = {aid: a["label"] for aid, a in actors.items() if any(s["actor"] == aid for s in steps.values())}
    lanes[None] = "Outcome"
    pitch = 308
    width = pitch * len(lanes)
    headings = [wrap(name, 18) for name in lanes.values()]
    top = max(map(len, headings)) * 20 + 30
    shapes = [label(i*pitch+20, 27, title, "dim", 13) for i, title in enumerate(headings)]
    y = top
    description = []
    for i, edge in enumerate(flow["transitions"], 1):
        source = steps[edge["source"]]
        target = steps.get(edge.get("target"))
        end = target["label"] if target else outcomes[edge["outcome"]]["expected"]
        origin, destination = source["actor"], target and target["actor"]
        start = list(lanes).index(origin)
        finish = list(lanes).index(destination)
        tone = "accent" if edge["exception"] else "dim"
        caption = f"{i:02}  " + ("Exception · " if edge["exception"] else "") + edge["condition"]
        description.append(f'{caption}. {lanes[origin]} — {source["label"]} → {lanes[destination]} — {end}.')
        lines = wrap(caption, width // 15 - 4)
        shapes.append(f'<line x1="0" y1="{y}" x2="{width}" y2="{y}" stroke="var(--line)"/>')
        shapes.append(label(20, y+26, lines, tone, 13))
        y += 25 + len(lines)*20
        cards = [(start, source["label"]), (finish, end)]
        if start == finish:
            cards = [(start, source["label"] + " → " + end)]
        h = 28 + 20 * max(len(wrap(name, 17)) for _, name in cards)
        if start != finish:
            left, right = sorted((start, finish))
            x1, x2 = (left+1)*pitch-20, right*pitch+20
            direction = 1 if start < finish else -1
            if direction < 0:
                x1, x2 = x2, x1
            shapes.append(f'<line x1="{x1}" y1="{y+h//2}" x2="{x2-direction*3}" y2="{y+h//2}" '
                          f'stroke="var(--accent)" stroke-width="2" marker-end="url(#arrow-{jid})"/>')
        for col, name in cards:
            x = col*pitch+20
            shapes.append(f'<rect x="{x}" y="{y}" width="{pitch-40}" height="{h}" rx="6" '
                          f'fill="var(--card)" stroke="var(--{tone})"/>')
            shapes.append(label(x+12, y+28, wrap(name, 17)))
        y += h+20
    dividers = "".join(f'<line x1="{x}" x2="{x}" y1="0" y2="{top}" stroke="var(--line)"/>'
                       for x in range(pitch, width, pitch))
    return (f'<figure tabindex="0" aria-label="Scrollable actor lanes"><svg xmlns="http://www.w3.org/2000/svg" '
            f'role="img" aria-labelledby="title-{jid} desc-{jid}" viewBox="0 0 {width} {y}" width="{width}">'
            f'<title id="title-{jid}">{escape(flow["label"])}</title><desc id="desc-{jid}">{escape(" ".join(description))}</desc>'
            f'<defs><marker id="arrow-{jid}" markerWidth="8" markerHeight="6" refX="7" refY="3" orient="auto">'
            f'<polygon points="0 0, 8 3, 0 6" fill="var(--accent)"/></marker></defs>'
            + dividers + "".join(shapes) + "</svg></figure>")


def trace(row):
    rule, test, result = row["rule"], row["test"], row["evidence"]
    req = "REQ-" + rule
    if test:
        link = (f'<a data-trace-rel="verifies" data-trace-from="TST-{test}" data-trace-to="{req}" '
                f'href="#TST-{test}">{test}</a>')
    else:
        link = f'<span data-trace-rel="verifies" data-trace-to="{req}" data-trace-missing="true">Missing test</span>'
    status = row["status"]
    proof = "No evidence" if not result else escape(
        f'{result["provenance"]} · {result["status"]} · {result["reference"]} @ {result["revision"]}')
    return (f'<div data-trace-row="{req}"><a href="#{req}">{rule}</a> · {link}<br>'
            f'<strong>{status}</strong><br><small>{proof}</small></div>')


def render(doc, report):
    actors = by_id(doc["actors"])
    rows = defaultdict(list)
    for row in report["coverage"]:
        rows[row["journey"], row["transition"]].append(trace(row))
    baseline = "Digest matched" if report["baseline"]["trusted"] else "No trusted baseline"
    flags = [label for field, label in (("failed", "Failed"), ("reviewRequired", "Review required"),
                                       ("unverified", "Unverified coverage")) if report[field]]
    state = " · ".join(flags) or "Checks passed"
    chunks = [
        '<!doctype html><html lang="en"><meta charset="utf-8"><meta name="viewport" content="width=device-width">',
        '<meta http-equiv="Content-Security-Policy" content="default-src \'none\'; style-src \'unsafe-inline\'">',
        f'<title>Journey review · v{doc["version"]}</title><style>{CSS}</style><body class="{doc.get("skin", "paper")}">',
        f'<header><small>JOURNEY REVIEW / VERSION {doc["version"]}</small><h1>{state}</h1>',
        f'<p>{baseline} · Source revision <code>{escape(report["revision"] or "unspecified")}</code></p>',
        f'<code>{report["digest"]}</code></header><nav>',
    ]
    for flow in doc["journeys"]:
        chunks.append(f'<a href="#journey-{flow["id"]}">{escape(flow["label"])}</a>')
    chunks.append('<a href="#rules">Rules and tests</a></nav>')
    if report["changes"]:
        chunks.append('<h2>Changes</h2><table><tr><th>Field</th><th>Before</th><th>After</th></tr>')
        for c in report["changes"]:
            chunks.append(f'<tr><td>{c["kind"]} · {"/".join(c["ids"])}</td>'
                          f'<td>{escape(canonical(c["before"]))}</td><td>{escape(canonical(c["after"]))}</td></tr>')
        chunks.append("</table>")
    for jid, why in report["affected"]["suspected"].items():
        chunks.append(f'<p>Possible impact on <b>{jid}</b> · {escape(" · ".join(why))}</p>')
    for file in report["affected"]["unmapped"]:
        chunks.append(f'<p>Unmapped change · {escape(file)}</p>')
    for test in report["removedOrChangedTests"]:
        chunks.append(f'<p>Removed or changed test · {test}</p>')
    for flow in doc["journeys"]:
        jid = flow["id"]
        steps, ends = by_id(flow["steps"]), by_id(flow["outcomes"])
        chunks.append(f'<section id="journey-{jid}"><small>{jid}</small><h2>{escape(flow["label"])}</h2>')
        chunks.append(swimlane(flow, actors))
        chunks.append('<h3>Steps and permissions</h3><ol>')
        for step in steps.values():
            permissions = ", ".join(step["permissions"]) or "No permission specified"
            chunks.append(f'<li id="step-{jid}.{step["id"]}">{escape(actors[step["actor"]]["label"])} · '
                          f'{escape(step["label"])} <small>{permissions}</small></li>')
        chunks.append('</ol><table><tr><th>Decision</th><th>Next step or outcome</th><th>Rule, test and evidence</th></tr>')
        for i, edge in enumerate(flow["transitions"], 1):
            src, target = edge["source"], edge.get("target")
            next_step = (f'<a href="#step-{jid}.{target}">{escape(steps[target]["label"])}</a>' if target
                         else escape(ends[edge["outcome"]]["expected"]))
            if "expected" in edge:
                next_step += "<br>" + escape(edge["expected"])
            if "handoff" in edge:
                next_step += f' <a href="#journey-{edge["handoff"]}">→ {edge["handoff"]}</a>'
            kind = "Exception" if edge["exception"] else "Decision"
            chunks.append(f'<tr id="edge-{jid}.{edge["id"]}"><td>{i:02} · {kind} from '
                          f'<a href="#step-{jid}.{src}">{src}</a><br>{escape(edge["condition"])}</td>'
                          f'<td>{next_step}</td><td>{"".join(rows[jid, edge["id"]])}</td></tr>')
        chunks.append("</table>")
        for link in flow.get("links", []):
            chunks.append(f'<p>From <a href="#step-{jid}.{link["source"]}">{link["source"]}</a> → '
                          f'<a href="#journey-{link["journey"]}">{link["journey"]}</a> · {escape(link["reason"])}</p>')
        chunks.append("</section>")
    chunks.append('<section id="rules"><h2>Rules and tests</h2>')
    for rule in doc["rules"]:
        req = "REQ-" + rule["id"]
        chunks.append(f'<p data-trace-kind="requirement" data-trace-id="{req}" id="{req}">'
                      f'<b>{rule["id"]}</b> · {escape(rule["statement"])}</p>')
    for test in doc["tests"]:
        tid = "TST-" + test["id"]
        chunks.append(f'<p data-trace-kind="test" data-trace-id="{tid}" id="{tid}">'
                      f'<a href="#edge-{test["journey"]}.{test["transition"]}">{test["id"]}</a> · '
                      f'<code>{escape(test["location"])}</code></p>')
    return "\n".join(chunks + ["</section></body></html>"]) + "\n"
