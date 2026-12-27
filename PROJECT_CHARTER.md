# Migrato — Project Charter and Core Engineering Values

**Status:** Foundational project direction, v1.0  
**Working name:** Migrato  
**Strategy:** Real product MVP, demonstrable from day one

## 1. Mission

Build a reusable, intelligent data migration engine that reduces the engineering effort required to migrate between unfamiliar, incompatible application databases without compromising data integrity. AI must deliver measurable value beyond conventional migration automation.

**North star:** AI measurably improves complex migration planning and troubleshooting while independent deterministic verification protects correctness.

## 2. Product and demonstration

Build an actual migration engine, not an animation or a hardcoded demonstration. The first case study uses two fictional parking management applications: a legacy MySQL system and a modern PostgreSQL system, with deliberately incompatible schemas and reproducible synthetic data. The engine must remain independent of parking-specific business logic; domain rules belong in explicit migration plans and fixtures.

The recruiter-facing demo must allow visitors to inspect source records, inspect an initially empty destination, compare traditional and AI-assisted planning, review mappings, run a dry run, execute real migration operations, inspect actual verification results, inject failures, and reset the environment. Aim for a no-login guided experience with isolated, bounded sessions. Provide a reproducible local Docker Compose workflow as well. Clearly label synthetic data and any prerecorded or fallback AI outputs.

## 3. Why AI belongs in this product

Traditional ETL is effective at executing known rules. Our hypothesis is that AI can reduce the work of discovering those rules when schemas, terminology and business semantics differ. AI is not required for predictable record-level operations.

Core AI capabilities:

1. **Semantic schema understanding:** interpret names, types, constraints, relationships, profiles and documentation; identify ambiguous fields and cite supporting evidence.
2. **Transformation planning:** propose structured mappings, joins, splits, merges, derived fields, unit conversions, enum conversions and identifier remapping using a constrained transformation language.
3. **Verification-guided correction:** use structured dry-run diagnostics to revise invalid plans within bounded attempts; escalate unresolved issues to a human.
4. **Data quality investigation (P1):** explain possible causes of inconsistencies and suggest evidence-based remediation without silently changing data.
5. **Business-rule discovery (P1):** propose candidate invariants, distinguish observed patterns from confirmed requirements, and obtain approval before enforcement.
6. **Natural-language requirements (P1):** translate migration instructions into explicit, reviewable plans with clear filters and dependency handling.

The primary MVP differentiator is semantic transformation planning plus verification-guided correction, not simple column matching or a chatbot interface. Novelty relative to existing products and research remains unverified.

## 4. Non-negotiable engineering values

- **Correctness before automation:** no speed or cost improvement justifies silent data loss, incorrect balances or broken relationships.
- **AI proposes; deterministic software executes and verifies:** no unrestricted AI database access, arbitrary generated SQL or code execution. Validate plans against a typed, allowlisted transformation contract.
- **Evidence before assumptions:** uncertain semantics require clarification or abstention. Passing tests does not prove an undocumented business rule.
- **Human authority:** approve the exact version of the migration plan before destination writes. Changes invalidate approval. Never silently delete, repair or invent records.
- **Independent verification:** expected results and critical invariants must not be derived solely from the AI-generated plan. Use independent fixtures, business requirements and reconciliation queries.
- **Safe execution:** read-only source access, no destination writes during dry runs, atomic rollback for supported transactions, explicit failure reporting, and duplicate-safe reruns. State the limits of rollback and supported operations.
- **Privacy and security:** synthetic data only for the demo; minimize AI inputs, protect credentials, treat metadata/documentation as untrusted input, isolate sessions, bound execution and API spending. No real institutional data or production connections without explicit authorization.
- **Honest measurement:** publish actual results, failures, limitations and costs; never fabricate benchmarks or claim superiority without evidence.
- **MVP-first:** build the smallest complete vertical slice; avoid premature microservices, enterprise authentication, billing and unnecessary abstractions. Improve architecture in response to evidence.

## 5. Architecture boundaries

Source connectors and profiling → AI or baseline planner → typed plan validation → dry run → bounded diagnostic feedback and revision → human approval → deterministic execution → independent reconciliation and report.

Three logical engines: migration (connect, transform, execute), intelligence (interpret, plan, revise), verification (independent checks and diagnostics). Start as a modular monolith; no requirement for separate AI agents. Use exact decimal arithmetic for money and database operations for bulk records. AI operates on compact metadata and profiles, not every row.

## 6. Evidence and benchmarking

Compare four approaches on identical tasks using the same execution engine, available evidence, supported transformations and independent correctness checks:

- A: human-authored mappings.
- B: conventional automated mapping using names, types, constraints and rules.
- C: AI-assisted planning without iterative diagnostic feedback.
- D: AI-assisted planning with bounded verification feedback.

Record initial and final plan accuracy, transformation correctness, human review/edit time, total planning time, interventions, error recovery, task success, reconciliation discrepancies, API cost and total estimated cost. Include failures, abstentions, and cases where conventional methods win. Use multiple schema variants, held-out cases, fixed evaluation fixtures, repeated runs where practical, and report model/configuration and sample sizes. Do not leak ground-truth answers to planners. Distinguish planning-time savings from end-to-end migration savings.

Proposed targets (not achieved results):

| Metric | Target |
|---|---|
| Human mapping effort | At least 70% reduction against manual baseline on complex tasks |
| Complex mapping recommendation accuracy | At least 90% against independently labeled ground truth |
| Manual troubleshooting effort | At least 50% reduction on defined recoverable failures |
| Expected record reconciliation | 100% for accepted clean migrations |
| Financial discrepancy | $0.00 |
| Broken required relationships / silent record loss | 0 |
| Source modifications / duplicate inserts on rerun | 0 |
| Dataset scale | 100,000 synthetic records; 1 million stretch benchmark |

Targets are hypotheses, not release marketing claims. If AI fails to improve meaningful metrics without sacrificing correctness, investigate and revise the approach rather than hiding the result.

## 7. MVP scope and release gates

P0: real MySQL-to-PostgreSQL migration; schema discovery and profiling; manual and rule-based planning; typed transformation plans; AI semantic mapping and complex transformations; dry run; bounded AI correction; approval; deterministic execution; independent verification; rollback and rerun tests; comparative benchmark; interactive public demo with isolation and limits.

P1: AI quality investigation, candidate business-rule discovery, natural-language instructions, broader schema variants. Post-MVP: additional connectors, reusable migration knowledge, resumable jobs, enterprise features and authorized customer pilots.

Build in order: (1) synthetic systems and independent ground truth, (2) deterministic vertical slice, (3) verification and failure tests, (4) traditional baseline and AI planner, (5) correction loop and comparative evaluation, (6) demo and deployment. Design the demo workflow early, but never substitute UI behavior for real execution.

Release only when supported operations pass reproducible correctness and failure tests, the demo executes real migrations safely, and benchmark results and limitations are documented. If AI impact is not demonstrated, describe the release as experimental rather than claiming an improvement.

## 8. Change discipline

Read this charter before planning or implementing new work. Every major feature should advance the mission, strengthen correctness, improve measured AI value, or enable the demonstration. Record material deviations and their rationale; do not silently redefine the success criteria. Changes to the mission, safety boundaries or evaluation criteria require explicit project-owner approval. Keep this charter concise and update it only when foundational decisions change.

## 9. Current status and limitations

This charter defines intended behavior, not completed functionality. No benchmark results, customer adoption, commercial feasibility, or competitor novelty are established here. The parking schemas are fictional, not proprietary AIMS schemas or actual SEMO records. The project is independent of any faculty-supervised research unless explicitly agreed otherwise.
