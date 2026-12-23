# Reviewing versioned journeys

A library accepts a reservation, checks the reader’s membership and hands an available book to a courier. What happens when the last copy has already gone? The [sample review](examples/review.html) shows that exception and the missing test. Open the downloaded HTML locally. It needs no scripts, fonts or network access.

From a repository checkout with Python 3.10 or newer, run the following commands. This optional package uses the standard library. Existing diagram commands and the root Action work independently.

```sh
python3 -m journeys validate journeys/examples/library.json
python3 -m journeys render journeys/examples/library.json --evidence journeys/examples/run.json --revision demo --output dist/review
python3 -m journeys impact journeys/examples/library.json --changed lib/reservations/queue.py
python3 scripts/verify-geometry.py dist/review/review.html
python3 scripts/test-journeys.py
```

## Author a definition

Start with [library.json](examples/library.json). [The JSON Schema](journeys.schema.json) describes the structure. The validator also checks references, duplicate keys and IDs, reachability and terminal outcomes. Inputs are UTF-8 JSON up to 1 MiB. Use lowercase IDs starting with a letter, followed by letters, digits or hyphens. Keep them stable across revisions. A renamed ID is a removal and an addition.

- `schemaVersion` selects the file format. `version` is the positive integer behavior version. Bump it for an intentional behavior change. Keep the same version for a label or skin edit.
- Declare `actors` and shared `rules` once. Write each rule as a precise statement that a reviewer can accept or question. A rule edit always requires review.
- Give each journey an `entry` step. Each step names its actor, whether it must be reachable and any permissions. Use an empty permissions array when none apply. List steps in reading order. The entry and every required step need a reachable path, with at least one terminal outcome reachable from the entry.
- Each transition names its source, condition, rule IDs and exception flag. Give it either a target step, optionally with an observable `expected` result, or a terminal `outcome`. The latter can hand off to another journey’s entry using `handoff`. For other downstream effects, add `links` with an ID, source step, destination journey and reason. A dependency cycle terminates during analysis.
- Keep test bindings separate. Each test ID maps to one journey and transition and gives a human-readable test location. Multiple tests may check a transition. Each bound test must supply evidence for every rule on that transition. An unbound transition stays visible.
- Add repository-relative path prefixes in `paths` as impact hints. These are literal string prefixes. End a directory prefix with a slash. The optional `skin` selects `paper` or `dark`. Coordinates are calculated by the renderer.

Normalization sorts object keys and preserves array order. The canonical SHA-256 covers the entire definition. Comparison uses stable IDs, preserves step and branch order and ignores ordering within permission and rule sets. It reports label, layout, binding and mapping changes separately. The comparison traverses both versions of handoffs, links and shared rules, even for deleted edges. Path matches and graph reachability indicate possible effects only.

## Supply independent review and test evidence

Reviewers choose an immutable definition outside the proposed changes. Save its canonical digest from `validate` with the authenticated reviewer, decision, time, comments and source revision in the consumer’s trusted history. Keep earlier decisions. The module cannot publish, approve, sign, fetch or run tests. It treats missing or mismatched trusted digests as an unverified baseline. An authored approval flag is invalid.

```sh
python3 -m journeys verify proposed.json --baseline "$TRUSTED_DEFINITION" \
  --approved-digest "$REVIEWED_SHA256" --revision "$TESTED_REVISION" \
  --evidence results.json --changed lib/reservations/queue.py --output dist/review
```

The consumer must run its own application checks on the exact proposed revision every time. Emit [results](examples/run.json) in the [evidence schema](evidence.schema.json). Supply one observation per test and rule, including the source revision, status, provenance and a reference. References and locations render as text. Keep private evidence in your own project.

Only matching application and sandbox observations establish a pass or failure. Recorded fixtures and simulations retain their observed status and are unverified for real application behavior. Missing, skipped, stale or removed checks also leave gaps. A passing diagram comparison cannot prove application behavior. Review changed bindings against actual test source. Consumers must authenticate results and enforce freshness of the test files themselves.

`diff`, `impact` and `verify` return the same complete JSON report to keep automation consistent. `render` emits standalone HTML unless an output directory is specified. Choose a fresh output directory per run. It contains the normalized definition, summary and review plus the baseline HTML and JSON when available. Compare `failed`, `reviewRequired` and `unverified` independently. An unchanged definition can still have a failed check.

| Exit | Meaning |
|---|---|
| 0 | Valid advisory run, or enforced run with matching evidence and no review needed |
| 1 | Enforced run has a verified failure |
| 2 | Invalid input, invocation or I/O error |
| 3 | Enforced run changes behavior or the behavior version |
| 4 | Enforced run has other unresolved coverage or baseline gaps |

Use `--enforce` only after evaluating advisory findings. The first applicable failure in the order 1, 3, 4 determines the enforced result. Validation errors include a stable code and path. Structural validation alone never approves a draft.

## GitHub Action

Use the `journeys` subdirectory of the chosen repository at a reviewed full commit SHA. Replace the placeholders below. The caller should grant only `contents: read` and use an isolated runner with Bash and Python 3.10+. Do not give PR code write tokens. Materialize the baseline and protected digest independently of the PR and use the SHA that the application tests actually ran against.

```yaml
- id: review
  uses: OWNER/diagram-design/journeys@FULL_COMMIT_SHA
  with:
    definition: proposed.json
    revision: ${{ github.sha }}
    baseline: ${{ runner.temp }}/approved.json
    approved-digest: ${{ vars.REVIEWED_SHA256 }}
    evidence: ${{ runner.temp }}/results.json
    changed: ${{ steps.paths.outputs.files }}
    enforce: 'false'
```

Pass newline-separated changed paths. For unusual filenames use the CLI’s repeated `--changed` argument. The Action writes to a fresh runner directory and returns `steps.review.outputs.directory`. Save the directory with a pinned artifact uploader in a private job, including when enforcement fails. Set short retention and restrict access to intended reviewers. No artifact is transmitted by this Action.

## Optional MCP tools

Run `python3 -I skills/diagram-design/scripts/mcp_server.py` from a trusted checkout. Set `DIAGRAM_JOURNEY_ROOT` to the project directory at server startup. Without it the original three diagram tools remain unchanged. Optionally configure `DIAGRAM_JOURNEY_BASELINE` as a relative JSON path under that root and `DIAGRAM_JOURNEY_DIGEST` independently. Use a dedicated directory containing only files the agent may read. The original HTML tools retain their existing file permissions.

All six tools take a relative `definition` path. `get_journey` also requires `journey`. Analysis and rendering accept existing `evidence`, a `revision` and an array of `changed` paths. Only local JSON files within the configured root can be opened. The server never takes a review decision or command from an agent.

Example agent instructions for Vibe Kanban:

1. Before editing, call `list_journeys` and `get_journey` to locate affected paths. Call `analyze_impact` with the planned files and follow each dependency. Investigate unmapped changes.
2. After editing, use `diff_journeys` to explain the proposed rules. Run the consumer’s normal tests separately. Call `verify_journey` with the exact revision and fresh evidence. Identify failures, missing coverage and simulations separately.
3. Use `render_journey` to inspect the review HTML. Keep it private until the project owner authorizes publication. Leave sign-off to the authenticated reviewer.
