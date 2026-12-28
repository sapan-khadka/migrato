# M4B.5 — Three-participant exploratory planning pilot

## Protocol (freeze before releasing a trial)

This is a descriptive software-project pilot, not a causal productivity
estimate or a claim about professional migration teams. If this is to become
academic human-subject research, obtain the appropriate faculty/institutional
determination before collecting data. Participation is voluntary. Use only
synthetic evidence, pseudonyms, and consented feedback; never use actual AIMS,
institutional, customer, employer, or other confidential records.

The pre-experiment survey measures background and a short, unvalidated
knowledge assessment. Check consent, independent-work agreement, and prior
exposure to the actual reference mappings before enrollment. Do not release
assessment answers, mapping answers, evaluation results, reference plans, or
other trial workspaces until the entire study closes. Do not enroll a person
who declines or has already seen the reference mappings. Do not replace
captured attempts or silently discard failures. An enrolled participant can
withdraw at any time; preserve only evidence consistent with their consent,
and close as incomplete if necessary.

The assignment balances arm, scenario, and trial position. Each participant
sees three distinct variants; each arm is tried once against each variant.
Residual carryover, difficulty, individual skill, and convenience sampling
remain limitations. Three participants are not enough to claim statistical
significance or estimate general professional productivity.

| Participant | Period 1 | Period 2 | Period 3 |
|---|---|---|---|
| reviewer-02 | A / alias | B / codes | C / decoys |
| reviewer-03 | B / decoys | C / alias | A / codes |
| reviewer-04 | C / codes | A / decoys | B / alias |

A = neutral manual blank draft; B = conventional schema heuristic; C =
one AI-generated initial structured draft. Diagnostic repair D is excluded.

Each review is limited procedurally to 30 active minutes. Pause for breaks,
submit even if unresolved, and retain overruns as deviations. The existing
browser timer measures visible running time rather than verified attention;
there is no forced browser timeout. The task evidence is frozen before each
release; send only the generated standalone review HTML to the scheduled
participant. Never send the study directory, reference, session JSON, ledger,
or evaluation files. Do not assist with decisions during review.

After each trial use the same post-trial form. Because the arm order varies,
change the old survey's labels from "Trial 1 = A" etc. to **Arm A —
Manual mapping**, **Arm B — Conventional-assisted mapping**, and **Arm C —
AI-assisted mapping**, and add a required **Study period** choice (1, 2, 3).
Do this before any participant submits post-trial feedback. Retain survey
responses privately outside the repo; join later by pseudonym, period and arm.
The CLI records operator attestations of consent, feedback presence and
deviations; it does not load private questionnaire responses or score answers.
If feedback is missing, flag it rather than inventing a response.

## Local workflow

All study evidence goes under ignored
`artifacts/benchmarks/participant_pilot_v1`. The earlier
`controlled_pilot_v1` directory and its training attempts are untouched and
excluded. No database operations or credentials are needed for initialization,
enrollment, A/B, review capture, closure, and report generation.

Before starting, run local Ruff and tests and preserve the frozen code.
Use the existing matrix `artifacts/benchmarks/scenario_matrix_v1` unchanged.

    uv run python -m benchmarks.participant_pilot_v1 init --model gpt-5.4-mini-2026-03-17
    uv run python -m benchmarks.participant_pilot_v1 status

After reviewing the participant's completed pre-survey and confirming
eligibility, enroll the specific assigned pseudonym:

    uv run python -m benchmarks.participant_pilot_v1 enroll --participant reviewer-02 --confirm "VERIFIED CONSENT AND INDEPENDENT PRE-SURVEY"

Release the next scheduled period:

    uv run python -m benchmarks.participant_pilot_v1 prepare --participant reviewer-02 --period 1

Send only the HTML at the printed path. Ask them to enter the exact assigned
pseudonym. When the participant has finished, request the original downloaded
JSON review receipt and their post-trial questionnaire. Capture with the actual
feedback/deviation values (do not automatically attest none):

    uv run python -m benchmarks.participant_pilot_v1 capture --participant reviewer-02 --period 1 --receipt "$HOME/Downloads/RECEIPT.json" --feedback recorded --deviation none_reported

Use `--feedback missing` for absent post feedback and `--deviation reported`
or `unknown` where appropriate. Record any earlier exposure, outside assistance,
interruption, or withdrawal in the private research notes. Capture checks
session, packet, expected participant, exported file and receipt fingerprints;
it does not evaluate. Earlier periods must be captured before the next release.
Trial page filenames remain specific to scenario and arm; never send the
wrong participant's page.

### AI calls are never authorized implicitly

The participant study CLI exposes only three initial C slots, each bound to
a unique scenario and participant period. No D command exists here. The
underlying existing durable adapter is reused unchanged: its legacy grant
technically contains six slots C/D but the added study manifest/grant exposes
only three C slots and detects claims outside them. This is a cooperating
local-process guard, not a tamper-proof or monetary spending limit. Do not use
internal functions to bypass it. Keep the old training cohort unchanged and
do not authorize it.

Only after separately deciding a spending budget and reviewing the estimated
usage, explicitly authorize the exact study digest (returned by init/status)
and acknowledge the wider compatibility grant:

    uv run python -m benchmarks.participant_pilot_v1 authorize --study-sha256 EXACT_DIGEST --confirm "AUTHORIZE THREE INITIAL CALLS WITH SIX-SLOT LEGACY GRANT"

This creates a local grant without reading credentials or calling a provider.
To release a scheduled C only, set the key privately in the shell and issue
one separately confirmed request:

    MIGRATO_BENCHMARK_LIVE_ENABLED=1 uv run python -m benchmarks.participant_pilot_v1 prepare --participant reviewer-02 --period 3 --confirm "MAKE ONE SYNTHETIC AI REQUEST"

Do not paste secrets into chat, do not retry a claimed/ambiguous slot, and
inspect status before any later request. Each request retains the existing
16,000 output-token cap, timeout and zero SDK/transport retries. Unknown or
mismatched provider usage blocks later requests under the legacy adapter.
Provider failure is a retained outcome, never a silent retry. Stop rather than
risk overspending. The dollar budget must be monitored independently.

### Close and report

After the nine review receipts are captured, close and evaluate:

    uv run python -m benchmarks.participant_pilot_v1 close --confirm "CLOSE STUDY AND EVALUATE"

If an attempt must stop early, retain incomplete trials, record the reason in
private notes, and use the distinct explicit phrase:

    uv run python -m benchmarks.participant_pilot_v1 close --confirm "CLOSE INCOMPLETE STUDY AND EVALUATE"

Closure freezes receipt/capture and ledger fingerprints; no new enrollment,
release, capture or provider request is permitted. Report files are staged and
published together. If offline reporting is interrupted, use

    uv run python -m benchmarks.participant_pilot_v1 resume-report

only for the exact already-closed study. Do not start a new cohort to retry AI.
The output directory contains private per-trial evaluator results,
`summary.json`, `trials.csv`, and offline `dashboard.html`.

Primary descriptive outcomes: confirmed fully-correct fields / 30 and
human active seconds, interpreted jointly. Report all scheduled and captured
counts, aborts, compile/verification failures, missing outcomes, time overruns
and deviations, not just successes. Separate unconfirmed semantic matches from
confirmed correctness. Independent record/field reconciliation and financial
differences appear only when evaluated; missing is unavailable, not zero.
Separate planner/provider latency from active human time and never treat
distribution waiting time as labor. Known provider tokens and claims are
reported; no billed monetary cost or general cost saving is established.
Survey scores, individual qualitative responses and expert-background caveats
must be handled separately; do not reveal identifying or employer details.

## Verification scope

The tests use small synthetic in-memory scenarios and mock SDK calls only.
They cover the nine-slot assignment, enrollment, ordered releases, receipt
identity and packet checks, duplicate guards, overrun retention, explicit
paid authorization, all nine mock trials, no early scoring, incomplete
closure, report recovery and out-of-scope ledger detection. Full generator,
compiler and migration verification rely on the existing tested pipeline and
require the repository's actual dependencies on the workstation. No new live
provider or database execution has been performed.
