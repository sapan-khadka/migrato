# M4B.1 — Synthetic scenario matrix and shared evidence

This milestone prepares the comparison inputs. It does not run an AI trial,
measure human review time or establish comparative results.

## Frozen scenario definitions

All variants retain the same five target tables and 30 destination fields.
They reuse the approved synthetic parking business semantics and existing
seven transformation operations. No new business approval or execution
authorization is inferred.

| Variant | Seed | Source challenge |
| --- | ---: | --- |
| parking_alias_v1 | 137 | Descriptive but different table and column identifiers |
| parking_codes_v1 | 271 | Terse legacy identifiers with data-dictionary descriptions |
| parking_decoys_v1 | 419 | Misleading non-authoritative columns plus plate normalization |

Each scenario uses scale 1 (10,000 records). The decoy variant adds three
non-authoritative source columns, but no records or destination fields.
Column and table ordering are normalized by alias names.

## Generate and validate

From the repository root:

```sh
uv run python -m benchmarks.scenario_matrix_v1 \
  --output-dir artifacts/benchmarks/scenario_matrix_v1
```

The command creates three evidence JSON files and a manifest in a **new**
directory, refusing to overwrite any existing matrix. Each planning evidence
file contains the source and target schema, source data-dictionary descriptions,
actual row and column profiles, observed financial aggregates, and validated
original business requirements. It contains no raw source rows, alias translation
map, proposed mapping, or reference plan.

The evaluator regenerates the typed synthetic rows and translates the existing
manual reference into variant identifiers for a reference self-check only.
All records are transformed with the common engine; the independent oracle
and financial checks compare the actual variant output with canonical source
semantics, rather than deriving expected values from the proposed plan.

The manifest binds each evidence file and typed input snapshot by SHA-256,
records the fixture-generator package version and seeds, and provides a
matrix digest. Reopening recomputes all scenario bindings and refuses
changed evidence or snapshots. These are content fingerprints, not
authenticity signatures or a true access-control boundary.

Each self-check should independently match 10,000 records and 63,000 fields
with zero financial discrepancy. Those checks establish fixture correctness
and evaluator compatibility, not migration performance of any planner.
No source or destination database connection, record write, or AI call occurs.

## Prospective comparison protocol

The matrix is a development/evaluation suite within one synthetic domain,
not a statistically independent collection of production migrations.

| Arm | Initial planning | Review and feedback |
| --- | --- | --- |
| A | Human builds a structured plan from evidence | Human review, no iterative diagnostic-assisted AI repair |
| B | Conventional ranker and deterministic draft | Human review, no iterative diagnostic-assisted AI repair |
| C | AI structured draft | Same human review, no iterative diagnostic-assisted AI repair |
| D | Same initial AI planning procedure as C | Same human review plus bounded diagnostic-assisted AI repair |

Only the applicable frozen scenario evidence JSON is supplied to each planner
or reviewer. The evaluator manifest, source generator, canonical translation,
reference plan and oracle stay outside the planning input. The repo is
shared during development, so this is a procedural separation, not a claim
of blind isolation. For actual human trials, operators must not consult
evaluation answers. Randomize/counterbalance order where feasible and record
operator experience; repeated use of the same semantics can create learning
effects.

Use the same schema validation, field-level semantic scoring, transformation
engine, record oracle and exact financial reconciliation across arms.
Clarifications are pre-supplied in every arm, not available exclusively to AI.
The conventional assistant can expose its automatic draft and the full evidence,
with human interpretation of descriptions. In arm D the evaluator should expose
bounded, sanitized diagnostic categories, not reference answers or target values.
Freeze the repair budget and provider/model configuration before paid trials;
keep C and D identical except for the designated feedback intervention.

Record per run: scenario/evidence/snapshot hashes; initial and final semantic
mapping score; proposed, reviewed, changed and unresolved fields; human active
planning/review duration; clarification and correction events; total wall
time; model requests/tokens and rate assumptions; independent verification
outcome and financial differences. Keep time and cost null when not measured.
Failed or aborted attempts remain in the denominator. Report paired per-scenario
results and variation, not just averages.

The next implementation will bind the actual planning runners to these frozen
inputs, with equal evidence and explicit human review. Actual paid trials and
repeat count require a separate budget decision. The known parking semantics,
source-only variations, deterministic fixture generation and reused authoring
knowledge limit generalization. Do not claim a blind held-out evaluation or
causal AI productivity superiority from the self-checks.
