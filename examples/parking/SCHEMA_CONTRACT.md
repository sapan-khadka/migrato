# Parking Migration — Schema Contract

## Purpose

Provide two fictional but functional parking-management
database systems for evaluating Migrato.

These schemas are not based on actual AIMS internals.

## Source: LegacyPark (MySQL)

- tbl_prk_person: legacy account holders
- tbl_prk_veh: vehicles owned by account holders
- tbl_prk_vio: parking citations issued to vehicles
- tbl_prk_pmt: payments against citations
- tbl_prk_permit: parking permits

Legacy characteristics:
- Integer primary keys
- Abbreviated column names
- Decimal currency amounts
- Numeric status codes
- Full names stored in one field

## Destination: ParkFlow (PostgreSQL)

- account_holders
- registered_vehicles
- citations
- transactions
- parking_passes

Modern characteristics:
- UUID identifiers
- Descriptive column names
- Currency in integer cents
- Descriptive statuses
- Separate first and last names
- Explicit foreign-key constraints

## Core Financial Rules

- Use decimal arithmetic for financial calculations.
- Do not use floating-point arithmetic for money.
- Preserve individual payment records.
- Track citation adjustments explicitly.
- Outstanding balance is determined by approved
  business rules, not inferred solely from field names.
- Never invent missing financial values.
- Reconcile totals independently after migration.

## Identity and Relationship Rules

- A migrated source record must have a stable
  destination identifier mapping.
- Repeated migration runs must not silently
  create duplicate records.
- Foreign-key relationships must remain valid.
- Source databases must not be modified.

## AI Evaluation Rules

- Ground-truth mappings are defined independently
  from AI-generated recommendations.
- AI does not receive hidden benchmark answers.
- The deterministic executor handles writes.
- Independent verification evaluates outcomes.
- Ambiguous business rules require human approval.
- A passing technical check does not establish
  semantic correctness by itself.

## Scope

Synthetic data only.

No real university data, production systems,
cloud deployment, or customer integrations.
