# Migrato

AI-assisted database migration with deterministic execution and independent verification.

**Status:** validated local engineering MVP (December 2026). The initial domain is a synthetic parking-management system migration from MySQL to PostgreSQL. No real institutional, employer, or customer data is used.

## Why Migrato?

Vendor migrations require more than copying rows: schemas, identifiers, relationships, currency conversions, and business rules must be reconciled. Migrato separates planning authority from execution authority so AI can help interpret a schema without gaining permission to change a database.

## Engineering workflow

1. **Discover** — inspect schemas and collect bounded, read-only planning evidence.
2. **Map** — create structured AI-assisted proposals, review business rules and confirm human decisions.
3. **Validate** — compile the reviewed plan and dry-run transformations, constraints, record and financial reconciliation.
4. **Migrate** — require fresh preflight, exact isolated destination identity, backend enablement, an empty target, and separate one-time human approval before deterministic execution.
5. **Verify** — re-read persisted records and independently compare against source-derived expectations; no further migration or AI request is needed.

The application includes a React/TypeScript workspace, a FastAPI/Python engine, local MySQL and PostgreSQL fixtures, a deterministic transformation compiler, and independent verification.

## Verified local engineering results

| Metric | Recorded result |
| --- | ---: |
| Persisted synthetic destination records | 10,000 |
| Independently matched records | 10,000 / 10,000 |
| Independently matched fields | 63,000 / 63,000 |
| Verification errors | 0 |
| Financial discrepancy | 0 cents |
| Writes or additional AI requests during verification | 0 |
| Latest recorded Python test suite | 616 passed, 1 skipped |
| Migration frontend regression suite | 69 passed |

The persisted verification evidence is documented in [API_VERIFICATION_V1.md](docs/evidence/API_VERIFICATION_V1.md). This verifies the observed synthetic destination snapshot, not historical write provenance, cross-database atomicity, or general production suitability.

## Reproducible evaluation

The archived planning replay demonstrates why the human review gate matters: in one known synthetic scenario, the initial AI proposal was fully semantically correct on 18/30 mappings; the revised proposal after human business clarification reached 30/30. This was not a held-out or equal-information experiment and does not establish time or cost savings.

- [Offline descriptive replay](docs/evidence/PLANNING_REPLAY_V1.md)
- [Conventional transformation baseline](docs/evidence/CONVENTIONAL_PLANNING_V1.md)
- [Synthetic scenario matrix](docs/evidence/SCENARIO_MATRIX_V1.md)
- [Matched-evidence experiment runner](docs/evidence/EXPERIMENT_RUNNER_V1.md)
- [Controlled AI adapter](docs/evidence/CONTROLLED_AI_ADAPTER_V1.md)
- [Exploratory participant pilot](docs/evidence/PARTICIPANT_PILOT_V1.md) — prepared; results pending.

## Local development and offline checks

Requires Python 3.12 or later, uv, Node.js, and npm. Docker and locally configured database services are needed for the live database integration workflows, but the archived planning replay is offline.

```sh
uv sync
uv run python -m pytest tests -q
uv run python -m benchmarks.compare_planning_v1
cd frontend
npm ci
npm run lint
npm run build
node --test tests/*.test.mjs
```

Use the evidence documentation for isolated database workflows. Do not enable live provider requests or execution simply to access the project presentation. Never connect real databases to the synthetic demo.

## Portfolio and scope

[Public portfolio case study](https://sapankhadka.dev/work/migrato) is an engineering presentation, not a live database service. The source repository and evaluation reference plans remain private while the exploratory pilot is pending. No production migration, generalized accuracy, measured human productivity gain or end-to-end cost reduction is claimed.

See [PROJECT_CHARTER.md](PROJECT_CHARTER.md) for the project's mission and engineering principles.
