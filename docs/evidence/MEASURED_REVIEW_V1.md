# M4B.3A — Offline measured review workspace

This development milestone adds one common browser interface for the four
experiment conditions. It uses the frozen planning evidence and initial
proposal from an existing trial directory. It does not supply reference
answers, evaluate candidates in the browser, call AI, start a server, read
credentials, or connect to a database.

## Development smoke

Use an existing pending trial from M4B.2. For example:

```sh
uv run python -m benchmarks.review_session_v1 export \
  --matrix artifacts/benchmarks/scenario_matrix_v1 \
  --run-dir artifacts/benchmarks/m4b2_smoke_alias_b --purpose smoke
open artifacts/benchmarks/m4b2_smoke_alias_b/review_workspace.html
```

The page is a self-contained local HTML document with inline code and data,
no external assets or network connections. The same page is used for A, B, C
and D, with only the session/evidence and its observed initial draft changed.
A/B/C/D provider availability remains outside the interface. The export
includes a fingerprint of the UI assets and packet content.

Enter a pseudonymous reviewer ID and start. Inspect the evidence, choose
operation parameters and record your review. The initial suggestions remain
inspectable. Missing and duplicate target fields start blank; unexpected
entries remain visible in the original proposal, but are excluded from the
expected target field set. The operator must acknowledge coverage anomalies
before submitting. A typed explanation is required to confirm a field.
Unresolved fields and questions may be submitted as a failed candidate,
not silently dropped. Questions and assumptions may only be cleared through
an explicit recorded resolution. An aborted attempt requires an explicit
reason. Review confirmation does not authorize migration.

For this smoke, pause and resume, try saving one field, and intentionally
record an abort with reason "Development smoke". Download the receipt.
Chrome may add a numeric suffix if that filename already exists.

```sh
uv run python -m benchmarks.review_session_v1 capture \
  --matrix artifacts/benchmarks/scenario_matrix_v1 \
  --run-dir artifacts/benchmarks/m4b2_smoke_alias_b --purpose smoke \
  --receipt ~/Downloads/migrato-review-smoke-alias-b-B.json
```

Capture checks frozen evidence and session bindings, the exact generated
page, receipt fields and measurement consistency. It creates
review_submission.json exclusively; review.json is left pending and intact.
It never evaluates the candidate. Do not use the original M4B.2 finalize
command for measured reviews. When evaluation is deliberately authorized,
the new finalize action reads the captured review and writes the existing
runner's result.json exclusively. It uses the same independent evaluator.

```sh
uv run python -m benchmarks.review_session_v1 finalize \
  --matrix artifacts/benchmarks/scenario_matrix_v1 \
  --run-dir artifacts/benchmarks/m4b2_smoke_alias_b --purpose smoke
```

Keep smoke results out of all comparisons. Use fresh trial IDs and
directories for actual pilot work. Never overwrite failed trials or remove
attempt records. The capture envelope retains the purpose and original
receipt. Trial result format remains unchanged so that paired C/D replay can
verify the result; any later aggregate must inspect the capture envelope to
distinguish smoke from pilot, not simply glob all result.json files.

## Measurement definitions and limitations

- `human_active_seconds` is a proxy: monotonic elapsed time while the review
  page is visible and the operator has explicitly started/resumed, excluding
  manual pauses and document-hidden periods. It does not detect attention,
  idle time while visible, other visible windows, or work outside this page.
- Structural edit events are counted each time the operator commits a change
  to source table, operation, input columns/aggregate, or operation parameters.
  Multiple edits on one field count as multiple events; pure explanation,
  confidence and confirmation changes do not count. Field confirmations are
  recorded separately. Question/assumption resolutions and a coverage
  acknowledgement count as intervention events. The intervention metric is
  the sum of structural edit events, recorded resolution events and one
  coverage acknowledgement, if applicable.
- Evidence and proposals are hidden until the timer starts. Review must use
  the same interface across conditions. Do not use outside assistance or
  consult evaluator/reference code. Manual pause is necessary for breaks.
  Closing/reloading before download loses work; keep the tab open.
- The original proposal is preserved in session.json. Local hashes and the
  browser receipt provide reproducible bindings, not independently authenticated
  telemetry. The operator can modify local files or open multiple pages.
  One-shot capture prevents accidental overwrites, not intentional fabrication.
- The developer has already seen related parking examples. The three variants
  share semantics and a single reviewer could learn across arms. These are
  illustrative pilot conditions, not independent held-out or blinded trials.
  Record reviewer background, trial order and carryover risks.
- Keep A/B/C evaluation results withheld until human review of those arms
  is complete; D alone may receive its bounded diagnostic intervention after C.
  C/D are a paired before/after branch. A passing C requires no D paid repair.
- Before any live experiment freeze the schedule, number of trials, model,
  maximum requests/tokens and time limit, and explicitly approve the budget.
  The browser tool contains no live client. Do not extrapolate cost advantage
  from smoke results.

## Regression checks

```sh
uv run python -m pytest tests/unit/test_review_session_v1.py -v
node --test benchmarks/tests/review_ui_v1.test.cjs
```

Tests exercise the packet and receipt contracts, duplicate handling, strict
confirmation, timer arithmetic, edit accounting, and valid aborts. A separate
Chrome smoke tests actual rendering, interaction and download on the operator
machine.
