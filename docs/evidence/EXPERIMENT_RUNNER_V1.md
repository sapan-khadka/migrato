# M4B.2 — Matched-evidence experiment runner

This milestone supplies the common experiment session and evaluation contract.
It does not perform paid trials. The command-line interface opens and finalizes
only the manual and conventional arms. C and D are implemented through an
explicitly injected structured-provider client and tested using mocks only.
A real one-shot client adapter and approved budget are still required before
using any paid provider.

## A and B: offline operator workflow

Use the previously frozen scenario matrix. From the repository root:

```sh
uv run python -m benchmarks.experiment_runner_v1 prepare \
  --matrix artifacts/benchmarks/scenario_matrix_v1 \
  --scenario parking_alias_v1 --arm B --trial-id example-b \
  --run-dir artifacts/benchmarks/example-b
```

Arm A has a blank structured form. Arm B has deterministic schema-based
suggestions from the conventional planner. Both receive the exact same evidence
JSON for a given scenario, including source descriptions and profiles, observed
aggregates, and approved requirements. No oracle data is supplied to either.

The new directory contains:

- evidence.json: the frozen planning input, verified against the matrix;
- session.json: immutable trial metadata and initial proposal;
- review.json: editable copy of the initial draft for the real operator.

Never edit evidence.json or session.json. Do not inspect the evaluator reference
or source alias definitions when acting as an operator. In review.json, review
each field and resolve questions, assumptions and operation parameters; set
needs_review false only after examining the mapping. Preserve all fields,
including failures and unresolved issues, rather than deleting observations.
Enter the actual reviewer identifier, actual actively measured review duration
and intervention count (use null if not measured). Set status to "submitted"
or "aborted", and provide an abort_reason for the latter. Set confirmed true
to attest to the submission or abort, not to authorize a migration. Keep
migration_execution_authorized false.

Finalize:

```sh
uv run python -m benchmarks.experiment_runner_v1 finalize \
  --matrix artifacts/benchmarks/scenario_matrix_v1 \
  --scenario parking_alias_v1 \
  --run-dir artifacts/benchmarks/example-b
```

This creates result.json exactly once. It retains confirmed failed compilations
and aborted trials, and evaluates a compiled candidate in memory using the
same deterministic compiler, row transformation, constraints and independent
record/financial oracle. The manual arm's blank starting form is not a
meaningful initial plan score; its initial semantic metric is null. Structural
edit counts exclude explanation, confidence and review flags, and are not
counts of real human interventions.

## C and D: paired feedback intervention

C uses one structured proposal from the same evidence and the same review
form. D branches from C's reviewed final candidate only after independently
replaying C's frozen result. If C passes, D is a no-repair-needed disposition
with the same paired outcome and no second provider invocation. If C aborted
or the initial provider failed, D is marked not eligible; retain those
failures in the eventual cohort report. A C compilation or verification
failure may trigger one additional D proposal, which requires explicit human
review and another deterministic evaluation.

The repair payload includes the exact common evidence, the structured reviewed
proposal with freeform explanations/questions/assumptions removed, and
bounded diagnostic categories with known target-field labels. It does not
include semantic reference correctness flags, field answers, raw rows, expected
record values, financial discrepancy values or operator identity.

A local exclusive-create attempt record is written before each injected-client
invocation. C and D share the same scenario/trial identifier and attempt
directory, making each arm one-shot within that directory. Do not remove
attempt records or retry ambiguous/failed requests automatically. The code
counts logical injected-client invocations, not verified external HTTP calls;
a real adapter must disable SDK retries and record actual provider usage.
Provider exceptions are retained as failed attempts without raw error text.

## Metrics and limitations

Result metrics separate stage provider invocations and tokens, stage planner
duration, wall duration from preparation to submission (including idle time),
self-reported active human seconds and interventions, and structural changes.
D attributes inherited C stage effort and tokens plus its own incremental
effort. A shared initial call must count once in actual experiment spending,
not twice across attributed arms. C versus D is a paired before/after
intervention, not independent randomized AI trials. C/D shared prior
outcomes are not two independent observations. Unknown usage and human time
remain null; total cost remains null pending an approved rate basis.

The hashes are reproducible local content bindings, not signatures, and
reviewer identity is a local attestation. The shared repository is not a
blind evaluation environment. The mock responses and test-only translated
reference demonstrate mechanics; they are excluded from comparative results.

The first smoke sessions are development artifacts, not timed trials. Actual
human sessions should be scheduled deliberately, use the same review interface,
avoid the reference answers, record task order and experience, and distinguish
active time from time spent idle. Freeze the trial count, provider model,
one-repair limit, time budget and cost budget before executing the actual
comparison. Do not discard failures or rerun until a favorable result appears.
