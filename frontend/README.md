# Migrato — Local migration workspace

React, TypeScript and Vite interface for the Python/FastAPI migration engine. This is the **actual local workspace**, not the separate [browser-only portfolio demo](https://sapankhadka.dev/demos/migrato/index.html).

## Workspace

| View | Responsibility |
| --- | --- |
| Discover | Inspect source and destination schema, profiles and relationships. |
| Map | Inspect conventional suggestions and recorded AI proposals; prepare clarifications or explicitly request permitted live planning. |
| Validate | Review mappings, compile a candidate and run read-only preflight. |
| Migrate | Inspect the isolated destination; require exact, short-lived approval plus backend enablement for execution. |
| Verify | Independently inspect persisted data and display record, field and financial reconciliation. |

The backend is the execution authority. Client-side checks reject contradictory/unsafe responses and enforce explicit confirmations. Read-only observations are serialized; client failures are not automatically retried.

## Local development

Use a locally configured synthetic environment only. Python 3.12+, uv, Node.js and npm are required.

From the repository root, in one terminal:

```sh
uv sync
MIGRATO_LIVE_AI_ENABLED=0 MIGRATO_EXECUTION_ENABLED=0 uv run uvicorn backend.migrato.api.main:app --host 127.0.0.1 --port 8000
```

In a second terminal, from the repository root:

```sh
cd frontend
npm ci
npm run dev
```

Open http://127.0.0.1:5173. Vite proxies /api to http://127.0.0.1:8000. The health endpoint and API documentation are available at http://127.0.0.1:8000/api/health and http://127.0.0.1:8000/docs.

These commands start the servers with paid AI and execution disabled. Discovery and database-backed views require the local synthetic services and restricted roles configured separately; execution and persisted verification require the isolated execution destination and locally generated candidate archive. A fresh clone does not include the prior runtime archive or populated verification database. Missing configuration/evidence can therefore block database-backed views. Do not connect real data or enable writes simply to view the interface.

For a setup-free preview, use the public interactive demo. For evidence and scope of the real workflow, see the [architecture](../docs/ARCHITECTURE.md) and [API migration report](../docs/evidence/API_MIGRATION_V1.md).

## Frontend quality checks

From this directory:

```sh
npm run lint
npm run build
node --test tests/*.test.mjs
```

The recorded migration frontend suite passed 69 tests. Mock regression tests cover read-only observation, strict consent, mapping-review provenance, candidate validation, execution approval, receipt consistency, ambiguous failure handling, verification reports and serialized reads. They do not perform provider calls or database operations.
