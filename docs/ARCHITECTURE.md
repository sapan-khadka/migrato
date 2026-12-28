# Migrato — System Architecture

**Version covered:** local engineering MVP v0.1.0 · December 2026

[Project overview](../README.md) · [Engineering case study](https://sapankhadka.dev/work/migrato) · [Public demo](https://sapankhadka.dev/demos/migrato/index.html)

## 1. Architecture goals

Migrato addresses the semantic gap between databases. A source column name, data type or matching heuristic does not establish how its value should be represented in the destination. The architecture separates **evidence and interpretation**, **human decisions**, **deterministic execution**, and **independently derived correctness checks**.

Design decisions:

- AI proposes typed mappings and bounded revisions. It is not an SQL executor, database agent or approver.
- Human review of business rules and mappings is separate from permission to write.
- The engine validates a plan against schemas and relationships, then independently checks outcomes before any physical writes.
- A bounded, isolated destination transaction either completes with verified inserts or rolls back on pre-commit failure. Persisted verification is a distinct read operation.
- Local, single-worker MVP architecture avoids unnecessary service infrastructure while retaining clear authority boundaries.

## 2. Component architecture

```mermaid
flowchart TB
    U["Human operator"] --> UI["React / TypeScript workspace"]
    UI -->|"Local JSON API"| API["FastAPI application"]

    subgraph Core["Python migration engine"]
        D["Schema discovery and aggregate profiles"]
        P["Conventional ranker / structured AI planner"]
        R["Review and compiler"]
        V["In-memory dry run and constraint checks"]
        G["Execution preparation and approval"]
        X["Transaction executor"]
        Q["Persisted-data verification"]
        O["Independent scenario oracle"]
        D --> P --> R --> V --> G --> X
        O --> V
        O --> X
        O --> Q
    end

    API --> D
    API --> R
    API --> G
    API --> Q
    P <-->|"Bounded structured request / proposal"| LLM["Opt-in external AI provider"]
    S[("Synthetic MySQL source")] -->|"Restricted read access"| D
    S -->|"Bounded snapshot"| V
    S -->|"Re-read snapshot"| X
    S -->|"Read snapshot"| Q
    X -->|"Approved inserts only"| T[("Isolated PostgreSQL destination")]
    T -->|"Read-only snapshot"| Q
    R --> A["Local candidate evidence"]
    A --> G
    A --> Q
```

The application has one backend process with separate Python modules, not a microservice deployment. Vite binds to loopback and proxies /api requests to the local FastAPI server. Docker Compose provides MySQL 8.4 and PostgreSQL 17 services. The demonstrated execution database is separately provisioned and restricted to the synthetic execution scenario.

### Components and code ownership

| Component | Implementation | Responsibility |
| --- | --- | --- |
| Workspace | [frontend/src/App.tsx](../frontend/src/App.tsx), [components](../frontend/src/components), [lib](../frontend/src/lib) | Discover, Map, Validate, Migrate and Verify screens. Check API responses, preserve explicit confirmation and serialize execution observations. |
| API composition | [api/main.py](../backend/migrato/api/main.py) | FastAPI routes and typed request/response contracts. |
| Connectors and discovery | [connections.py](../backend/migrato/connections.py), [discovery.py](../backend/migrato/discovery.py) | SQLAlchemy engines using PyMySQL and Psycopg; schema inspection and bounded aggregate profiles. |
| Conventional planning | [baseline.py](../backend/migrato/baseline.py), [conventional.py](../backend/migrato/conventional.py) | Schema ranking and a review-required deterministic transformation draft for offline evaluation. |
| AI planning | [ai/](../backend/migrato/ai), [structured_planner.py](../backend/migrato/ai/structured_planner.py) | Prepare bounded evidence, validate structured proposals, support clarification and bounded diagnostic repair experiments. |
| Review and compilation | [api/review.py](../backend/migrato/api/review.py), [ai/compiler.py](../backend/migrato/ai/compiler.py), [plan.py](../backend/migrato/plan.py), [relationships.py](../backend/migrato/relationships.py) | Validate proposal provenance, human decisions, exact plan vocabulary, schema references, coverage and dependency order. |
| Deterministic operations | [transformations.py](../backend/migrato/transformations.py), [dry_run.py](../backend/migrato/dry_run.py), [preflight.py](../backend/migrato/preflight.py) | Evaluate a bounded source snapshot, transform in memory, validate records and reconcile financial totals. |
| Execution authority | [api/execution_preparation.py](../backend/migrato/api/execution_preparation.py), [api/execution_run.py](../backend/migrato/api/execution_run.py), [execution_destination.py](../backend/migrato/execution_destination.py) | Validate destination identity, fresh evidence, expiry and one-time consent. Enforce fixed local execution scope. |
| Transaction executor | [execution_transaction.py](../backend/migrato/execution_transaction.py) | Re-read and revalidate the source, insert a consistent candidate, verify inside the destination transaction and commit or roll back. |
| Independent verifier | [api/execution_verification.py](../backend/migrato/api/execution_verification.py), [ground_truth/verify_records.py](../examples/parking/ground_truth/verify_records.py) | Derive expected destination values from scenario rules independently of the migration plan; compare persisted snapshots. |
| Evaluation harness | [benchmarks](../benchmarks) | Offline replay, frozen synthetic variants, human review receipts, measured trials and bounded optional provider calls. Separate from migration authority. |

## 3. Planning and compilation

### Evidence boundary

Discovery inspects table and column names, data types, keys, row counts and basic aggregate/null/distinct profiles. The synthetic financial relationship profiler supplies additional aggregate context. The structured planner constructs bounded evidence, not a raw row export. Its core request limits evidence JSON to 50,000 UTF-8 bytes; actual model input also includes instructions and schema. The local live UI adapter is restricted to the known synthetic schema and caps requests to two per process and requested output to 16,000 tokens per request. Live AI requires explicit backend enablement; archived proposals can be examined without provider calls.

Conventional ranking, recorded initial/revised proposals and optional live AI planning are distinct inputs to review. The offline conventional transformation and comparative benchmark tools are not an alternate unrestricted production execution pipeline.

### Review boundary

The structured draft is a suggestion, not a MigrationPlan or authorization. It records proposed source and destination fields, operation parameters, uncertainty and questions. Business clarification supplies explicitly reviewed rules when the evidence is insufficient. Human review records corrections and answers; the compiler rejects missing/duplicate coverage, unsupported operations, invalid source references, incompatible parameters or relationship/dependency violations.

A compiled candidate is still unapproved and has not performed a dry run. The UI preserves the server evidence bytes; the local execution preflight explicitly requires the archived local-live-revised candidate and verifies the evidence/plan bindings again. The public demo and offline recorded review are not substitutes for that archive.

### Transformation contract

The typed plan is defined by strict Pydantic models in [plan.py](../backend/migrato/plan.py). A plan has a version, planner identity, ordered table mappings, and destination field mappings. A field uses column inputs, or the specific supported aggregate input for outstanding balances. Unrecognized fields and operations are rejected.

| Operation | Semantics |
| --- | --- |
| copy | Preserve an existing value; destination type/constraint checks still apply. |
| dollars_to_cents | Convert exact decimal-compatible values to integer cents; reject precision loss or invalid values. |
| split_name | Extract first or last component from a name with exactly two whitespace-separated components; reject unsupported structures. |
| normalize_plate | Trim and uppercase a plate; reject empty values, with uniqueness checked downstream. |
| stable_uuid | Deterministic UUIDv5 derived from the source ID and entity namespace; foreign keys must use the matching namespace. |
| enum_map | Use explicitly supplied source-to-target vocabulary; reject unknown codes. |
| outstanding_cents | Compute assessed minus adjustments minus the sum of associated payments using exact cents; reject invalid negative financial values and overpayments. |

The supported transformation set is intentionally small. Arbitrary generated SQL, arbitrary code, unrestricted joins or arbitrary schema changes are not available.

### Dry-run pipeline

```mermaid
flowchart TD
    E["Current schemas and aggregate evidence"] --> B["Verify archived proposal and review bindings"]
    B --> C["Compile typed candidate"]
    C --> S["Read bounded source snapshot"]
    S --> T["Deterministic transformations in memory"]
    T --> K["Type and relational constraint checks"]
    T --> O["Independent record and financial reconciliation"]
    K --> P{"All checks pass?"}
    O --> P
    P -->|"No"| F["Failed report: no writes"]
    P -->|"Yes"| R["Read-only validation report"]
    R --> H["Separate isolated execution preflight"]
```

A successful dry run is not approval. A populated destination may be inspected and verified, but it cannot be approved for a new migration.

## 4. Execution authority and transaction lifecycle

```mermaid
sequenceDiagram
    actor H as Human
    participant UI as Workspace
    participant A as Backend approval gate
    participant S as MySQL reader
    participant T as PostgreSQL destination

    H->>UI: Request isolated preflight
    UI->>A: Confirm read-only preflight
    A->>S: Read current schema and source snapshot
    A->>T: Inspect identity, schema and counts
    A-->>UI: Eligible, digest-bound preflight or blocked report
    H->>UI: Explicitly approve exact candidate
    UI->>A: Confirm matching preflight and destination
    A->>S: Revalidate evidence
    A->>T: Revalidate identity and emptiness
    A-->>UI: Short-lived approval
    H->>UI: Confirm one-time execution
    UI->>A: Submit exact approval
    A->>A: Check backend enablement, consume approval
    A->>S: Re-read and independently evaluate
    A->>T: Begin serializable transaction and lock
    A->>T: Verify identity and emptiness, then insert in dependency order
    A->>T: Reconcile actual inserted rows
    A->>S: Re-read source before commit
    alt All checks pass and approval is fresh
        A->>T: Commit
        A-->>UI: Commit receipt, independent verification pending
    else Pre-commit failure
        A->>T: Roll back
        A-->>UI: Controlled failure, no automatic retry
    end
```

### Gates and bindings

- Backend execution is disabled unless the local process explicitly sets `MIGRATO_EXECUTION_ENABLED=1` and `MIGRATO_LIVE_AI_ENABLED=0`. This is a documented implementation condition, not an instruction to activate writes.
- Execution is restricted to the expected loopback PostgreSQL destination, database, restricted writer role, schema and tables. The source uses a restricted reader. The execution writer has no UPDATE, DELETE or DDL privileges.
- A preflight binds the archive, review, plan, proposal, planning evidence, both schema digests, source snapshot and destination identity. Eligibility requires successful independent checks and zero target rows.
- The server issues preflight and approval records with 15-minute TTLs. A new preflight invalidates older preparation state. Approval rechecks fresh evidence and consumes the pending preflight.
- The execution endpoint checks a server-issued approval, exact binding values, confirmation and expiry; consumes the approval before opening connections. Changed input, stale state and replay fail closed. An ambiguous client failure is not retried automatically.
- SHA-256 content digests identify evidence versions; they are not authentication, signatures or permission by themselves.

### Transaction and concurrency

The executor opens a serializable PostgreSQL transaction, sets bounded lock/statement timeouts, acquires a transaction advisory lock for cooperating sessions and checks target identity and emptiness. SQLAlchemy inserts transformed records in dependency order in batches of up to 1,000. It checks actual row counts, independently reconciles inserted records and financial totals before commit, and re-reads the source snapshot and schema evidence. An exception before commit rolls back the destination transaction.

The MySQL reader cannot freeze external source changes. The locks do not exclude all external writers. Approval/commit-status state is process-local, and a PostgreSQL transaction is not a distributed transaction across both databases. A lost response is not proof of rollback: inspect and verify the persisted destination rather than retrying blindly.

## 5. Independent verification

```mermaid
flowchart LR
    S[("Read-only MySQL snapshot")] --> O["Independent scenario rules"]
    O --> E["Expected records and field values"]
    T[("Persisted PostgreSQL")] --> R["Repeatable-read, read-only snapshot"]
    E --> C["Compare records, fields and relationships"]
    R --> C
    S --> F["Independent financial totals"]
    R --> F
    C --> J["Verification report"]
    F --> J
```

The parking oracle derives expected values directly from source records and approved scenario semantics, rather than trusting the executor's output or the AI plan. The verifier separately compiles and checks the candidate, reads the actual destination in a read-only repeatable-read transaction, validates constraints, checks record coverage and field equality, and compares integer-cent aggregates. It rechecks source and schema evidence, fingerprints the snapshots, and returns a report with aggregate results.

Verification can run after the backend restarts, without relying on prior process-local commit state. It does not write records, consume an execution approval or call a model. A successful report establishes correctness of the observed scenario snapshots; it does not prove who performed a historical write or guarantee later state.

### Recorded acceptance evidence

| Result | Value |
| --- | ---: |
| Source records | 10,000 |
| Committed destination records | 10,000 |
| Independently matched persisted records | 10,000 / 10,000 |
| Independently matched field values | 63,000 / 63,000 |
| Verification errors | 0 |
| Financial differences (assessed, adjustments, payments, outstanding) | 0 cents each |
| Database writes during persisted verification | 0 |
| Additional provider requests during execution or verification | 0 |

The real synthetic migration also recorded a forced pre-commit rollback and consumed-approval replay rejection. See the [transaction evidence](evidence/API_MIGRATION_V1.md) and [persisted verification evidence](evidence/API_VERIFICATION_V1.md). Test counts in these documents belong to their respective checkpoints; the root README reports the latest recorded suite totals.

## 6. API surface

Endpoints are local development APIs. A POST is not necessarily a database write; review, preflight and verification POSTs require explicit consent but do not modify migration databases. The table lists route groups and representative endpoints, not a request recipe. The running FastAPI server provides its OpenAPI schema.

| Route | Method | Authority / result |
| --- | --- | --- |
| /api/health | GET | Application health |
| /api/schemas | GET | Schema/profile observation |
| /api/planning/traditional | GET | Conventional ranked hints |
| /api/planning/ai/recorded and /api/planning/ai/recorded/{stage} | GET | Archived synthetic proposals |
| /api/planning/clarifications/template | GET | Clarification template |
| /api/planning/clarifications/prepare | POST | Review-only clarification document |
| /api/planning/ai/live/status | GET | Live planner availability/budget |
| /api/planning/ai/live/generate and /api/planning/ai/live/revise | POST | Explicitly enabled, bounded paid planning only |
| /api/planning/review/{source} | GET | Review source |
| /api/planning/review/{source}/validate | POST | Compile reviewed, unapproved candidate |
| /api/planning/preflight/candidate | GET | Archived candidate metadata |
| /api/planning/preflight/run | POST | Read-only dry run |
| /api/planning/execution/candidate, /status and /destination (same prefix) | GET | Isolated candidate, process-local status and observed destination respectively |
| /api/planning/execution/preflight | POST | Fresh read-only preflight |
| /api/planning/execution/approve | POST | Ephemeral server-side approval; no migration |
| /api/planning/execution/execute | POST | One-shot destination transaction; separately enabled and approved |
| /api/planning/execution/verify | POST | Independent read-only persisted verification |

The frontend checks schema, scope, consent, identities and report consistency, but backend gates are the authority. Execution observation requests are serialized until response bodies finish; cancelled queued reads are skipped and started reads drain before remount requests. A conflict is not automatically retried.

## 7. Domain boundaries and deployment

| Reusable foundation | Current scenario-specific integration |
| --- | --- |
| SQLAlchemy discovery and schema profiles | Synthetic parking-schema restrictions and business clarification rules |
| Strict plan contract, operation registry and compiler | Supported transformation vocabulary includes parking-oriented operations |
| In-memory transformation and schema constraint checks | Parking balance observations and ground-truth verification |
| General principles of digest-bound approvals, transactions and read-only verification | Fixed isolated execution identity, expected table set, local artifact names and approval state |

The implemented MVP migrates synthetic LegacyPark (MySQL) into ParkFlow-style PostgreSQL schemas. It does not connect to actual AIMS, university data, or a production parking system. The architecture can support new domains after engineering appropriate connector/scope adaptations, business-rule definitions, transformation coverage and independently defined verification.

For local development, Docker Compose binds services to loopback; the frontend development server and API also run locally. Credentials and runtime archives belong outside version control. The public retail walkthrough is a separate browser-only illustration hosted on the portfolio; it does not exercise the actual backend or provider and is not proof of additional supported database domains.

## 8. Testing and evidence strategy

- Unit tests cover schema validation, transformations, reference verification, malformed proposals, approval scope and failed/ambiguous requests.
- Frontend regression tests mock endpoint responses and test consent, provenance, reconciliation, error handling and serialized reads.
- Optional database integration exercises restricted synthetic data and actual transactional behavior.
- Recorded evidence documents demonstrate a real migration, rollback, zero-cent reconciliation, duplicate replay rejection and verification after restart.
- Offline replay and scenario self-checks validate evaluation tooling; they do not measure human productivity. The three-participant exploratory pilot is optional and results are pending.

See the [README](../README.md) for test commands and evidence links. Do not enable live AI or migration execution merely to inspect the project.

## 9. Limitations and next engineering steps

The MVP validates one real synthetic database scenario. Three further synthetic variant reference checks test the benchmark infrastructure, not successful comparative participant planning. Bounds are deliberately local (50 tables, 100 columns per table, 100,000 source rows and 100,000 destination verification rows); they are not enterprise throughput claims. There is no multi-user production authentication, distributed approval storage, generalized CDC, arbitrary schema conversion, cross-database atomicity, or guarantee against external writers.

Potential future work, not implemented promises: additional domain adapters and independent oracles, durable multi-worker authorization, explicit concurrency/isolation contracts, streaming/batched transformation at larger scale, and matched-evidence human-effort/cost studies. Preserve the independent verification boundary as any of these capabilities expand.
