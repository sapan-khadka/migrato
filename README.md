# Migrato

**AI-assisted database migration with human-controlled execution and independent data verification.**

Migrato helps engineers move data between incompatible relational database systems. It uses AI to propose semantic mappings and identify ambiguous transformations, then uses deterministic software to validate and execute a human-reviewed plan. The model never receives database write authority.

[**Try the interactive demo**](https://sapankhadka.dev/demos/migrato/index.html) · [Engineering case study](https://sapankhadka.dev/work/migrato) · [System architecture](docs/ARCHITECTURE.md)

**Validated local MVP · December 2026 · Python / FastAPI · React / TypeScript · MySQL → PostgreSQL**

## Engineering results

| 10,000 | 63,000 | 0 |
| :---: | :---: | :---: |
| Persisted records independently matched | Field values independently matched | Verification errors |
| 5 destination tables | 30 mapped destination fields | 0-cent financial discrepancy |

Recorded on one controlled synthetic parking-management migration. Current offline verification on Python 3.12: **625 passed, 1 skipped** (`test_ai_migration.py`, requires live Docker DB opt-in), **6 subtests passed**; migration frontend: **69 passed**; benchmark UI: **8 passed**. (Historical AEO pilot reference recorded **616 passed, 1 skipped** prior to audit export additions.)

## The problem

Replacing a legacy application often means moving data into a system with a different schema, identifiers, data types and business semantics. Copying records is not enough: a migration must preserve relationships, interpret values consistently and reconcile financial data. Conventional ETL can reliably execute known rules, but deciding those rules for unfamiliar schemas can require substantial engineering effort.

Migrato addresses the **planning problem** with structured AI proposals, while keeping correctness and write authority in deterministic, independently checked software.

## How it works

```mermaid
flowchart LR
    S["Legacy MySQL"] --> D["Discover schemas"]
    D --> M["AI-assisted mapping"]
    M --> H["Human review"]
    H --> P["Compile and dry run"]
    P --> G{"Execution gate"}
    G -->|"Approved and empty target"| T["Transactional migration"]
    T --> N["PostgreSQL"]
    N --> V["Independent verification"]
    S --> V
    P -->|"Failed checks"| H
```

| Stage | What the software does |
| --- | --- |
| **Discover** | Inspects schemas, relationships and bounded aggregate profiles without modifying the source. |
| **Map** | Offers conventional ranking and structured AI suggestions. A human resolves ambiguous business rules and reviews the exact mapping proposal. |
| **Validate** | Compiles a typed, allowlisted plan; transforms data in memory and checks coverage, constraints, record reconciliation and financial totals. |
| **Migrate** | Requires a fresh preflight, a verified isolated empty destination, backend enablement and separate short-lived, one-time approval. Writes occur in a PostgreSQL transaction. |
| **Verify** | Re-reads the persisted destination and independently checks records, field values, relationships and balances against source-derived expectations. No additional AI request or migration is required. |

## Why AI matters

AI is used for interpreting unfamiliar schema semantics and proposing transformation decisions, not for generating arbitrary executable SQL. For example, a planner may recognize that a legacy identifier needs a stable UUID, that a monetary value requires exact unit conversion, or that a field depends on related payment records. Rules that cannot be established from the evidence require clarification.

The deterministic engine supports seven named transformations: copy, exact dollars-to-cents conversion, two-component name splitting, license-plate normalization, stable UUID generation, enumeration mapping and outstanding balance calculation. This limited vocabulary makes proposals inspectable and prevents unrestricted model-generated code execution.

A recorded planning replay illustrates the need for human review:

| Planning result | Fully semantic correct mappings |
| --- | ---: |
| Initial archived AI proposal | 18/30 |
| Revised proposal after human business clarification | 30/30 |

An additional [targeted correction experiment](docs/evidence/CE01_V2.md) demonstrated a one-mapping repair in a controlled fault-injection scenario, with no database writes. Neither experiment establishes general AI superiority, measured human time savings or end-to-end cost reduction. [Detailed planning replay](docs/evidence/PLANNING_REPLAY_V1.md).

## Try Migrato

### Public interactive demo — no setup

[Open Migrato](https://sapankhadka.dev/demos/migrato/index.html) and choose a guided walkthrough or independent exploration.

The browser-local demo uses **fictional retail records** and a prewritten AI-style proposal. Follow the mapping, validation, approval and verification workflow, including a deliberately incorrect mapping you can diagnose and repair. It performs real local simulation checks, but does not connect to a database or call an AI provider.

The actual engineering MVP is separate: it runs a Python/FastAPI backend against synthetic MySQL and PostgreSQL databases, compiles a richer mapping plan, gates physical inserts and independently verifies persisted rows.

### Local development — offline verification first

Requires Python 3.12+, uv, Node.js and npm. From the repository root:

```sh
uv sync
uv run ruff check backend examples tests scripts benchmarks
MIGRATO_RUN_INTEGRATION=0 uv run python -m pytest tests -q
uv run python -m benchmarks.compare_planning_v1
node --test benchmarks/tests/review_ui_v1.test.cjs

cd frontend
npm ci
npm run lint
npm run build
npm test
```

The planning replay uses checked-in synthetic fixtures and recorded proposals. Live integration tests are opt-in; the command above explicitly keeps them disabled for offline review. Do not enable paid requests or migration writes to inspect the project.

To start the actual local workspace **without enabling paid AI or execution**, see the [frontend development guide](frontend/README.md). The complete database-backed workflow requires locally configured synthetic database services, restricted roles, and the appropriate locally generated candidate evidence. [Recorded API migration results and environment](docs/evidence/API_MIGRATION_V1.md).

### Export a verification audit

With the local API and synthetic databases running, send the same JSON body used for `POST /api/planning/execution/verify` to `POST /api/planning/execution/verify/export`. Set `API_URL` to the backend base URL. In `verify-request.json`, include `scenario` set to `"parking_clean_v1"`, `confirmed` set to `true`, and the archived candidate’s `artifact_sha256`, `review_sha256` and `plan_sha256`. Use the `destination_sha256` from `GET /api/planning/execution/destination` for the intended destination.

```sh
curl -fsS --json @verify-request.json "$API_URL/api/planning/execution/verify/export?format=json" -o audit.json
curl -fsS --json @verify-request.json "$API_URL/api/planning/execution/verify/export?format=md" -o audit.md
```

JSON (`application/json`) is the default. Markdown (`text/markdown`) presents the results for human review. Invalid or repeated `format` values return HTTP 422 before verification. **HTTP 200 can include a failed verification.** Check `verification_passed` in JSON or “Verification passed” in Markdown.

Both summaries include record and field matches, discrepancy counts, financial totals and differences in cents, and evidence digests. They omit connection details and raw diagnostics. Each request runs a fresh read-only verification without writing to the destination, changing approvals or calling an AI provider. The result covers the observed synthetic snapshots only. It cannot prove a historical commit, authorize migration or guarantee later database state.

`verification_sha256` identifies the full canonical verification report before filtering and formatting. Hashing the exported file will not reproduce it. The report includes timestamps, so the two requests above can yield different digests even when the rows are unchanged.

The [export unit tests](tests/unit/test_verification_export.py) mock the verifier to check formatting, filtering and request handling. They do not connect to databases. See the [recorded live verification](docs/evidence/API_VERIFICATION_V1.md) for evidence of persisted data checks.

## Architecture and evidence

| Document | Purpose |
| --- | --- |
| [Architecture](docs/ARCHITECTURE.md) | Components, data flow, trust boundaries, approval lifecycle, verification, API map and extensibility |
| [Project charter](PROJECT_CHARTER.md) | Mission, engineering principles and original product direction |
| [Synthetic schema contract](examples/parking/SCHEMA_CONTRACT.md) | Legacy and destination data models, financial and identity rules |
| [AI migration evidence](docs/evidence/AI_MIGRATION_V1.md) | Real synthetic database migration and rollback checks |
| [Transactional API migration](docs/evidence/API_MIGRATION_V1.md) | Isolated destination, one-time approval, commit and duplicate-replay rejection |
| [Persisted verification](docs/evidence/API_VERIFICATION_V1.md) | Fresh read-only verification after an API restart |
| [Offline planning replay](docs/evidence/PLANNING_REPLAY_V1.md) | Archived planning comparison and limitations |
| [Conventional planning baseline](docs/evidence/CONVENTIONAL_PLANNING_V1.md) | Non-AI transformation planning |
| [Scenario matrix](docs/evidence/SCENARIO_MATRIX_V1.md) | Three frozen synthetic schema variants and reference self-checks |
| [Matched-evidence runner](docs/evidence/EXPERIMENT_RUNNER_V1.md) · [Measured review](docs/evidence/MEASURED_REVIEW_V1.md) | Reproducible review and evaluation tools |
| [Controlled AI adapter](docs/evidence/CONTROLLED_AI_ADAPTER_V1.md) · [Participant pilot](docs/evidence/PARTICIPANT_PILOT_V1.md) | Optional exploratory comparative evaluation; results pending |

## Technical stack

| Layer | Technologies and responsibilities |
| --- | --- |
| Backend | Python 3.12+, FastAPI, Uvicorn, Pydantic, SQLAlchemy |
| Databases | MySQL 8.4 (PyMySQL), PostgreSQL 17 (Psycopg), relational schema introspection, serializable transactions and read-only repeatable-read verification |
| AI planning | OpenAI SDK, structured proposals, bounded planning evidence and diagnostic repair; human approval required |
| Frontend | React, TypeScript, Vite |
| Local infrastructure and quality | Docker Compose, uv, pytest, Hypothesis, Node.js test runner, Ruff, Oxlint |

## Repository layout

```text
backend/migrato/       Python engine, FastAPI routes, AI planning and execution
frontend/             React/TypeScript migration workspace
examples/parking/     Fictional schemas, fixtures, business rules and independent oracle
benchmarks/           Offline replay, scenario generation and optional evaluation
tests/                Unit and opt-in database integration tests
scripts/              Local database role setup
docs/                 Architecture and engineering evidence
compose.yaml          Loopback-bound MySQL and PostgreSQL development services
```

## Scope and limitations

The migration-plan contract, schema discovery, deterministic transformation engine and reconciliation interfaces are designed to be reused. The current full live workflow, destination guard and independent oracle are deliberately specialized to the validated parking scenario. Supporting another domain requires its schema/business rules, appropriate transformations and a separate validated oracle; arbitrary production databases are not yet supported.

This is an independent engineering MVP, not a hosted migration service. There is no production customer migration or enterprise-scale performance claim. Approvals are process-local; concurrent external writers are not fully excluded, and there is no cross-database atomicity. Read-only verification establishes the observed snapshots, not historical commit provenance.

The [public case study](https://sapankhadka.dev/work/migrato), [interactive demo](https://sapankhadka.dev/demos/migrato/index.html), and [GitHub repository](https://github.com/sapan-khadka/migrato) are available publicly. Exploratory participant study protocols (`docs/evidence/PARTICIPANT_PILOT_V1.md`) remain pending and private participant data is excluded.

Built by [Sapan Khadka](https://sapankhadka.dev) · Independent software engineering project.
