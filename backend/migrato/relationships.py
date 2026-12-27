"""Validate source coverage and relationship preservation."""

from collections import Counter


def validate_source_coverage(plan, source_schema):
    expected = {table["name"] for table in source_schema["tables"]}

    counts = Counter(table.source_table for table in plan.tables)

    errors = []

    for name in sorted(expected - set(counts)):
        errors.append(f"Unmapped source table: {name}")

    for name, count in sorted(counts.items()):
        if count > 1:
            errors.append(f"Source table mapped multiple times: {name}")

    return errors


def validate_relationships(plan, source_schema, target_schema):
    sources = {table["name"]: table for table in source_schema["tables"]}

    mappings = {table.target_table: table for table in plan.tables}

    errors = []

    for target in target_schema["tables"]:
        child = mappings[target["name"]]

        child_fields = {field.target_column: field for field in child.fields}

        for fk in target["foreign_keys"]:
            parent = mappings[fk["referred_table"]]

            parent_fields = {field.target_column: field for field in parent.fields}

            label = f"{child.target_table} -> {parent.target_table}"

            if len(fk["columns"]) != len(fk["referred_columns"]):
                errors.append(f"Invalid relationship: {label}")
                continue

            source_child_columns = []
            source_parent_columns = []
            valid = True

            for child_column, parent_column in zip(
                fk["columns"],
                fk["referred_columns"],
                strict=True,
            ):
                child_field = child_fields[child_column]
                parent_field = parent_fields[parent_column]

                if (
                    child_field.operation != parent_field.operation
                    or child_field.operation not in {"copy", "stable_uuid"}
                ):
                    errors.append(f"Incompatible relationship operations: {label}")
                    valid = False
                    break

                if (
                    child_field.operation == "stable_uuid"
                    and child_field.namespace != parent_field.namespace
                ):
                    errors.append(f"UUID namespace mismatch: {label}")
                    valid = False
                    break

                source_child_columns.append(child_field.inputs[0].column)

                source_parent_columns.append(parent_field.inputs[0].column)

            if not valid:
                continue

            matching_relationship = any(
                source_fk["columns"] == source_child_columns
                and source_fk["referred_table"] == parent.source_table
                and source_fk["referred_columns"] == source_parent_columns
                for source_fk in sources[child.source_table]["foreign_keys"]
            )

            if not matching_relationship:
                errors.append(f"Source relationship mismatch: {label}")

    return errors
