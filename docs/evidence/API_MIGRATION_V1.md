# Human-Approved Transactional API Migration V1

## Objective

Demonstrate a real, human-approved MySQL-to-PostgreSQL
migration using an AI-generated, human-reviewed candidate
and deterministic execution.

## Environment

- Scenario: parking_clean_v1
- Dataset: synthetic parking management records
- Source: MySQL, legacy_parking, port 3307
- Destination: PostgreSQL 17, migrato_execution, port 15435
- Destination role: restricted execution_writer
- Additional AI requests during execution: 0

## Verification Results

| Metric | Result |
|---|---:|
| Backend tests passed | 508 |
| Backend tests skipped | 1 |
| Focused preparation and execution tests passed | 72 |
| Source records | 10000 |
| Migrated records | 10000 |
| Independently matched records | 10000 |
| Independently matched fields | 63000 |
| Missing records | 0 |
| Unexpected records | 0 |
| Verification errors | 0 |
| Financial discrepancy in cents | 0 |
| Duplicate records after replay | 0 |

## Destination Table Counts

| Table | Records |
|---|---:|
| account_holders | 1000 |
| registered_vehicles | 1500 |
| citations | 3500 |
| transactions | 2500 |
| parking_passes | 1500 |

## Financial Reconciliation

All source and destination totals matched exactly.

| Category | Source cents | Destination cents |
|---|---:|---:|
| Assessed | 25701000 | 25701000 |
| Adjustments | 3427500 | 3427500 |
| Payments | 12086987 | 12086987 |
| Outstanding | 10186513 | 10186513 |

## Safety Verification

1. Disabled execution returned HTTP 403.
2. Destination was independently confirmed empty.
3. An intentional pre-commit exception rolled back all inserts.
4. Fresh preflight and digest-bound approval were obtained.
5. The approved migration committed successfully.
6. Fresh database connections independently verified persisted records.
7. The source snapshot digest remained unchanged.
8. Replaying the consumed approval returned HTTP 409.
9. Destination identity and counts remained unchanged after replay.

## Evidence Bindings

Source snapshot SHA-256:

5bbb081db441fc863771f108b499e01c682969a5ac907c54dcefa5a7d7920bf9

Migration plan SHA-256:

4bbcf62a8b3419acbf9751a645b3c54f3a5c66220f41b11b84e5e42334134828

Local evidence files:

- artifacts/execution/approved_request_v1.json
- artifacts/execution/committed_migration_v1.json
- artifacts/execution/postcommit_verification_v1.json

These runtime artifacts remain outside version control.

## Limitations

- Results establish correctness for one controlled synthetic scenario.
- No general-purpose migration accuracy claim is established.
- Advisory locks coordinate cooperating execution sessions only.
- External database writers are not fully excluded.
- Source snapshots are revalidated but external source writes are not frozen.
- Approval and execution state are process-local.
- Post-commit verification currently uses a standalone read-only script.
- The rollback test directly invokes the internal transaction function.
- Comparative AI productivity and cost benefits require further benchmarks.

## Conclusion

Migrato successfully demonstrated real database migration,
human approval, deterministic transactional execution,
rollback, independent record-level reconciliation,
financial preservation, and duplicate execution rejection.
