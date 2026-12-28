# M4B.3B — Budget-controlled synthetic AI adapter

This milestone connects the existing matched-evidence runner to a narrowly
scoped OpenAI SDK adapter. It makes no actual provider calls during installation,
offline inspection or regression testing. The application backend's live-AI
and execution settings remain unchanged. Nothing writes to either migration
database; only local benchmark artifacts are created during actual trials.

## Offline inspection (no activation)

Run from the repository root:

```sh
uv run python -m benchmarks.live_trials_v1 inspect \
  --model gpt-5.4-mini-2026-03-17
```

This regenerates the three synthetic scenarios and verifies their existing matrix
evidence/source snapshot bindings. It displays a proposed manifest (including
a timestamp and digest) but does not initialize a cohort, read credentials,
instantiate an SDK or issue a request. The proposed digest is not an
authorization; the real manifest is generated once at initialization.

## Request and token allocation

The CLI has one fixed cohort path:
`artifacts/benchmarks/controlled_pilot_v1`.
There are exactly six individually reserved slots: C for each of the three
scenarios and one paired D repair per scenario. D is only eligible after a
failed C compilation or verification; passing C and aborted/provider-failed
C require no additional paid request. A and B remain free/offline.

- Maximum six local structured-provider invocations.
- Maximum requested output tokens: 16,000 per invocation, 96,000 reserved
  across six slots. This is the model endpoint's requested output limit,
  not an independently audited guarantee of provider billing.
- The frozen planning input JSON is capped at 100,000 UTF-8 bytes per call;
  fixed instructions and structured schema are additional input. There is
  **no exact preflight input-token cap or hard dollar cap** in this version.
- Reported input/output/total tokens, optional cached input tokens, optional
  reasoning output tokens, provider model and elapsed duration are captured in
  local receipts. Missing/inconsistent usage is retained as unknown and blocks
  further paid attempts instead of assuming zero.
- The SDK's retry count and underlying HTTP transport retries are both zero.
  Redirects and environment proxies are disabled. The fixed URL is
  https://api.openai.com/v1. The request uses `store=False`.
  These are local client settings; they are not an independent guarantee
  about upstream provider operations, retention or invoice totals.

## Activation is not part of this milestone's smoke test

Do not initialize or authorize a real cohort until the operator has agreed to
the experiment schedule, model snapshot, allocated request/output limits and
acceptable maximum spending. Verify the provider's current rate basis before
that decision; the local manifest does not enforce a monetary ceiling.
Use provider-side spending controls where available. The model must return
the exact selected snapshot; a mismatch is not a successful trial.

The later authorized workflow is:

1. `init --model MODEL` creates the canonical cohort and immutable manifest.
   The manifest fingerprints the program, shared scenario matrix, individual
   evidence and source snapshots. No credentials are read.
2. `authorize --cohort-sha256 SHA --confirm "AUTHORIZE UP TO 6 SYNTHETIC AI REQUESTS"`
   records an exclusive local authorization of the exact manifest. It still
   performs no requests and grants no migration authority.
3. Each actual request requires the exact authorization digest, selected scenario,
   explicit phrase `MAKE ONE SYNTHETIC AI REQUEST` and
   `MIGRATO_BENCHMARK_LIVE_ENABLED=1` in that process. A key must be supplied
   in the shell as `OPENAI_API_KEY`; this adapter will not load or print a
   credential file. Do not print keys or paste them into the chat.
4. `prepare-c` produces a review-only C session in the fixed scenario/C path.
   The existing review workspace exports/captures it as purpose `pilot`.
5. A and B sessions must use the cohort paths
   `artifacts/benchmarks/controlled_pilot_v1/SCENARIO/A` and
   `.../SCENARIO/B`, with shared trial ID `pilot-SCENARIO`. Capture all nine
   A/B/C reviews before evaluating them. The later D command explicitly checks
   all nine receipts, matching frozen evidence, and matching C request claims.
   The general offline finalize command remains available; the requirement to
   withhold baseline evaluation results is procedural.
6. Finalize C from its already captured measured review. `prepare-d` replays the
   C result, requires the exact paired parent, then sends at most one sanitized
   repair request. Prior explanations, questions, assumptions and confidence
   are stripped; unknown identifiers and unapproved UUID/enum strings are
   redacted locally. The outgoing request hash and redaction count are recorded.
   Only approved synthetic evidence and bounded diagnostic categories/labels
   enter the request; no row payload, reviewer identity or oracle answer is
   supplied. The original human review remains unchanged. D disposition is
   retained without constructing a client when no repair is needed/eligible.

## Durable attempt semantics

The OS file lock serializes CLI cohort operations. A fixed exclusive-create
claim is flushed to disk before invoking the SDK. Even if the process is
interrupted, the reserved slot is not automatically reused; a missing receipt,
unknown usage, provider exception, model mismatch or output-cap violation
blocks subsequent paid attempts in this cohort. A provider refusal/no draft
with a valid reported usage and model is retained as a failed proposal.
A known successful response cannot be retried even if later review files fail
to save. Retain all attempt records and do not delete or recreate the cohort
to bypass the limit.

`status` reads local claims/receipts, reporting known usage and uncertain
outcomes. The ledger measures actual adapter invocations rather than adding
C and D attributed usage together (which would count the shared C call twice).
The underlying runner's provider transport label remains `injected` because
it receives the budgeted client as a dependency; the adapter ledger is the
separate billing-attribution evidence.

This is a local procedural safety mechanism, not an authenticated external
budget service or adversarial security boundary. A user with write access can
modify or delete local artifacts, use another checkout or call the provider
outside this CLI. A filesystem crash, provider outage or billed timeout may
leave uncertainty; all such observed failures are retained and never retried.
The program fingerprint covers the selected migration/evaluation sources
and evidence files; it does not fingerprint the complete installed runtime.

The three variants share the same parking domain and the operator is familiar
with the project. A single-person comparison is descriptive pilot evidence,
not a blinded independent trial or general migration accuracy claim.

## Regression tests

```sh
uv run python -m pytest tests/unit/test_live_trials_v1.py -v
```

Tests use injected fake clients exclusively, including six-slot exhaustion,
request shape and usage limits, restart/duplicate protection, preserved
provider failures, one mocked C-to-D replay, exact SDK configuration mocks,
and no SDK creation when C does not need a repair. No actual provider request
is needed to validate these local mechanisms.
