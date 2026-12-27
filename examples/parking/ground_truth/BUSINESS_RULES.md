# LegacyPark Migration Ground Truth

Version: 1.0

## Citation Status Codes

0 = open
1 = paid
2 = void

## Financial Rules

net_fine = ass_amt - adj_amt

total_payments = SUM(pmt_amt)
for all payments associated with the citation.

outstanding_balance = net_fine - total_payments

Rules:
- All amounts use exact decimal arithmetic.
- Assessed amounts must be nonnegative.
- Adjustments cannot exceed assessed amounts.
- Payments must be positive.
- Total payments cannot exceed the net fine.
- Open citations must have a positive balance.
- Paid citations must have a zero balance
  and at least one payment.
- Voided citations must be fully adjusted
  and have no payments.
- Missing financial values must not be invented.

## Currency Conversion

destination_cents = source_dollars * 100

Conversion must be exact.

## Identity Rules

- Source identifiers are preserved for traceability.
- Destination UUIDs must be stable across reruns.
- Duplicate destination records are prohibited.

## Relationship Rules

- Every vehicle belongs to an existing person.
- Every citation references an existing vehicle.
- Every payment references an existing citation.
- Every permit references an existing vehicle.

## Name Transformation

For the initial clean dataset, names contain exactly
two whitespace-separated components.

The first component maps to first_name.
The second component maps to last_name.

Complex names require a separate benchmark scenario
and must not be silently interpreted using this rule.

## Plate Normalization

- Trim surrounding whitespace.
- Convert letters to uppercase.
- Detect collisions after normalization.
- Do not silently merge conflicting vehicles.

## Date Rules

- Source timestamps are interpreted as UTC.
- Preserve timestamp values in the destination.
- Permit expiration cannot precede its start date.

## Benchmark Isolation

This document represents evaluator ground truth.

It must not be supplied directly to the AI planner
during blind benchmark runs.

Separate documented and undocumented scenarios
will evaluate AI reasoning and uncertainty handling.

## Data Scope

All records are synthetic.
No actual university or customer data is used.
