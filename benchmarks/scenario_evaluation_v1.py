"""Evaluator-only reference and independent checks for synthetic variants."""

import copy

from backend.migrato.plan import MigrationPlan, validate_against_schemas
from benchmarks.scenarios_v1 import read


def translated_reference(scenario):
    """Translate the known test reference for self-checks, never for planning."""

    reference = copy.deepcopy(read("examples/parking/plans/manual_v1.json"))
    for table in reference["tables"]:
        original = table["source_table"]
        table["source_table"] = scenario.table_names[original]
        columns = scenario.column_names[original]
        for field in table["fields"]:
            for item in field["inputs"]:
                if item["kind"] == "column":
                    item["column"] = columns[item["column"]]
                else:
                    related = item["table"]
                    related_cols = scenario.column_names[related]
                    item["table"] = scenario.table_names[related]
                    item["local_key"] = columns[item["local_key"]]
                    item["foreign_key"] = related_cols[item["foreign_key"]]
                    item["value_column"] = related_cols[item["value_column"]]
    return reference


def evaluate_candidate(scenario, plan):
    """Actual transformed variant rows are compared with the canonical-source oracle."""
    from backend.migrato.dry_run import DryRunError, transform_rows, validate_rows
    from backend.migrato.preflight import financial_checks
    from examples.parking.ground_truth.verify_records import verify_records

    plan = MigrationPlan.model_validate(plan.model_dump(mode="json"))
    source = scenario.evidence["source"]
    target = scenario.evidence["target"]
    errors = validate_against_schemas(plan, source, target)
    result = {
        "passed": False,
        "schema_errors": errors,
        "constraint_errors": [],
        "record_verification": None,
        "financial_reconciliation": None,
        "failure": None,
        "destination_writes": 0,
        "live_api_requests": 0,
    }
    if errors:
        return result
    try:
        transformed = transform_rows(plan, scenario.source_rows)
        result["constraint_errors"] = validate_rows(transformed, target)
        result["record_verification"] = verify_records(
            scenario.canonical_rows, transformed
        )
        result["financial_reconciliation"] = financial_checks(
            scenario.canonical_rows, transformed
        )
    except DryRunError as exc:
        result["failure"] = str(exc)
        return result
    except (ValueError, TypeError, KeyError, ArithmeticError):
        result["failure"] = "Independent evaluation could not complete."
        return result
    result["passed"] = (
        not result["constraint_errors"]
        and result["record_verification"]["passed"]
        and result["financial_reconciliation"]["passed"]
    )
    return result


def self_check(scenario):
    reference = MigrationPlan.model_validate(translated_reference(scenario))
    return evaluate_candidate(scenario, reference)
