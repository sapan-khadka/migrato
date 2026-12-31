# Changelog

## v0.1.0 — First Public Open-Source Release (2026-12-31)

Initial public release of **Migrato**, an AI-assisted MySQL-to-PostgreSQL migration and independent verification MVP.

### Capabilities
- **Schema Discovery & Profiling (`backend/migrato/discovery.py`):** Read-only introspection of relational schemas, foreign keys, and aggregate profiles.
- **Deterministic & AI-Assisted Planning (`conventional.py`, `ai/`):** Conventional ranking baseline plus structured AI proposals across 7 allowlisted transformations (`copy`, exact dollars-to-cents conversion, name splitting, license-plate normalization, stable UUIDs, enum mapping, outstanding balance calculation).
- **Preflight & Transactional Execution (`dry_run.py`, `execution.py`, `execution_transaction.py`):** Typed plan compilation, in-memory dry-run validation, empty-destination guard, one-time approval, and atomic PostgreSQL transactions with rollback on failure.
- **Independent Verification & Audit Export (`api/verification_export`):** Fresh read-only snapshot reconciliation (`10,000` synthetic records, `63,000` field values, `0` discrepancy) with downloadable JSON and Markdown audit packets.
- **Docker Compose & Synthetic Fixture (`compose.yaml`, `examples/parking/`):** Reproducible MySQL 8.4 → PostgreSQL 17 local setup with restricted reader/writer roles (`scripts/configure_roles.py`).
- **OSS Packaging & CI:** MIT `LICENSE`, `CONTRIBUTING.md`, `SECURITY.md`, and GitHub Actions CI.
