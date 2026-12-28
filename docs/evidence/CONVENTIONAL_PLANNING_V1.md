# M4A.2 — Conventional transformation planning

The schema-only M4A.1 ranker remains unchanged. This additional conventional
workflow uses its rankings, deterministic whole-schema table assignment, foreign
key shape, key role, name patterns and type compatibility to create a review-only
structured draft. The bounded assignment search supports 1–8 tables with a
one-to-one source/destination relationship. It favors preserving the directed
foreign-key graph over the sum of heuristic table scores.

The draft supports the same seven transformation operations as the AI proposal
contract: copy, stable UUID, name splitting, plate normalization, dollars to
cents, enum mapping, and outstanding balance using a related-table sum.
All fields require explicit review, even if the heuristic is correct. Namespaces,
enum values and aggregate inputs must be supplied by the reviewer. A type or name
match alone does not establish meaning. Confidence is deliberately left at zero
rather than presenting heuristic rank as a calibrated probability.

## Local workflow

From the repository root, create a new review packet (no overwrite):

```sh
mkdir -p artifacts/planning
uv run python -m benchmarks.conventional_planning_v1 draft \
  --output artifacts/planning/conventional_review_v1.json
```

The packet contains immutable context (source/target schemas, approved business
requirements, candidate hints and the original draft), its digest and a separate
editable `review` section. Only edit `review`. Inspect every field, correct
source table, inputs, operations and parameters as necessary, supply meaningful
explanations, set `needs_review` false on each resolved suggestion and clear
questions/assumptions only after resolution. Set the actual reviewer's name and
strict Boolean `confirmed` true only after completing review. This does not
authorize database writes. Keep `migration_execution_authorized` false.

Supported column inputs use kind "column", a column identifier and the source
table (or null); all aggregate properties must be null. For outstanding balance
use the two approved direct financial columns in order, then kind "sum" with
the related table, value_column, foreign_key and local_key; column must be null.
UUID operations require the approved namespace; enum operations require an
array of source_value / target_value pairs. The original draft and approved
requirements provide the review context.

Compile only after completing a real review:

```sh
uv run python -m benchmarks.conventional_planning_v1 compile \
  --review artifacts/planning/conventional_review_v1.json \
  --output artifacts/planning/conventional_compiled_v1.json
```

Compilation recomputes context, rejects stale or altered evidence, and invokes
the same structured plan compiler and relational validator as the AI workflow.
The output is an unapproved candidate, not a migration command. The review
confirmation is a local operator attestation, not authenticated identity.
Structural changes exclude explanation, confidence and review-flag changes;
they are not counts of actual human actions or elapsed time.

## Development checks on the known parking schema

The deterministic draft identifies all five correct source tables and proposes
all 30 operations correctly. It matches all inputs for 28/30 fields and all
operations, inputs and parameters for 18/30 (60%). One amount-column hint is
wrong and one balance formula has no supplied inputs; UUID namespaces and
enum mappings remain unconfirmed. All 30 fields are still flagged for review.

The strict structured evaluator uses the manual reference only after proposal
generation. The regression suite also uses the known manual reference as a
test-only simulated completed review to verify compilation and independent
in-memory reconciliation, not to simulate or measure a human trial. Neither
the production draft nor compilation imports the manual reference or recorded AI
proposals. This is not a blind or equal-evidence comparison with archived AI.
The approved business-rule text is displayed to the operator; the local heuristic
does not automatically parse it. The current runner uses checked-in schema
fixtures rather than the richer historical AI profile evidence.

No provider requests, destination connections, database writes, timed review or
cost measurements are performed by the workflow. Generalization requires
matched evidence, held-out scenarios and fresh, measured human-reviewed runs.
