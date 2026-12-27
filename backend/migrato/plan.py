"""Typed migration-plan contract and schema validation."""

import hashlib
import json
from typing import Literal

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    model_validator,
)

from backend.migrato.relationships import (
    validate_relationships,
    validate_source_coverage,
)


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ColumnInput(StrictModel):
    kind: Literal["column"] = "column"
    column: str = Field(min_length=1)


class SumInput(StrictModel):
    kind: Literal["sum"] = "sum"
    table: str = Field(min_length=1)
    value_column: str = Field(min_length=1)
    foreign_key: str = Field(min_length=1)
    local_key: str = Field(min_length=1)


class FieldMapping(StrictModel):
    target_column: str = Field(min_length=1)

    operation: Literal[
        "copy",
        "dollars_to_cents",
        "split_name",
        "normalize_plate",
        "stable_uuid",
        "enum_map",
        "outstanding_cents",
    ]

    inputs: list[ColumnInput | SumInput] = Field(min_length=1, max_length=3)

    part: Literal["first", "last"] | None = None
    namespace: str | None = None
    mapping: dict[str, str] | None = None

    @model_validator(mode="after")
    def validate_operation(self):
        expected = 3 if self.operation == "outstanding_cents" else 1

        if len(self.inputs) != expected:
            raise ValueError("Incorrect number of inputs.")

        if self.operation == "outstanding_cents":
            if not (
                isinstance(self.inputs[0], ColumnInput)
                and isinstance(self.inputs[1], ColumnInput)
                and isinstance(self.inputs[2], SumInput)
            ):
                raise ValueError("Balance requires two columns and one sum.")
        elif not isinstance(self.inputs[0], ColumnInput):
            raise ValueError("Operation requires a column input.")

        if (self.part is not None) != (self.operation == "split_name"):
            raise ValueError("Invalid name-split parameters.")

        if (self.namespace is not None) != (self.operation == "stable_uuid"):
            raise ValueError("Invalid UUID parameters.")

        if self.namespace is not None and not self.namespace.strip():
            raise ValueError("UUID namespace cannot be empty.")

        if (self.mapping is not None) != (self.operation == "enum_map"):
            raise ValueError("Invalid enum parameters.")

        if self.mapping is not None and not self.mapping:
            raise ValueError("Enum mapping cannot be empty.")

        return self


class TableMapping(StrictModel):
    source_table: str = Field(min_length=1)
    target_table: str = Field(min_length=1)
    fields: list[FieldMapping] = Field(min_length=1, max_length=100)

    @model_validator(mode="after")
    def validate_unique_fields(self):
        names = [field.target_column for field in self.fields]

        if len(names) != len(set(names)):
            raise ValueError("Duplicate target column mappings.")

        return self


class MigrationPlan(StrictModel):
    version: Literal["1.0"] = "1.0"

    planner: Literal[
        "manual",
        "traditional",
        "ai",
    ]

    tables: list[TableMapping] = Field(min_length=1, max_length=50)

    @model_validator(mode="after")
    def validate_unique_tables(self):
        names = [table.target_table for table in self.tables]

        if len(names) != len(set(names)):
            raise ValueError("Duplicate target table mappings.")

        return self


def plan_digest(plan):
    """Identify the exact plan content for later approval."""
    payload = json.dumps(
        plan.model_dump(mode="json"),
        sort_keys=True,
        separators=(",", ":"),
    )

    return hashlib.sha256(payload.encode("utf-8")).hexdigest()


def validate_against_schemas(plan, source_schema, target_schema):
    """Check references, coverage and dependency ordering."""
    sources = {table["name"]: table for table in source_schema["tables"]}

    targets = {table["name"]: table for table in target_schema["tables"]}

    errors = []
    completed = set()

    planned_targets = {table.target_table for table in plan.tables}

    for missing in sorted(set(targets) - planned_targets):
        errors.append(f"Missing target table: {missing}")

    for table in plan.tables:
        source = sources.get(table.source_table)
        target = targets.get(table.target_table)

        if source is None:
            errors.append(f"Unknown source table: {table.source_table}")

        if target is None:
            errors.append(f"Unknown target table: {table.target_table}")

        if source is None or target is None:
            continue

        source_columns = {col["name"] for col in source["columns"]}

        target_columns = {col["name"] for col in target["columns"]}

        mapped_columns = {field.target_column for field in table.fields}

        for missing in sorted(target_columns - mapped_columns):
            errors.append(f"Missing target column: {table.target_table}.{missing}")

        for fk in target["foreign_keys"]:
            dependency = fk["referred_table"]

            if dependency not in completed:
                errors.append(
                    f"Unresolved dependency: {table.target_table} -> {dependency}"
                )

        for field in table.fields:
            if field.target_column not in target_columns:
                errors.append(
                    f"Unknown target column: {table.target_table}.{field.target_column}"
                )

            for item in field.inputs:
                if isinstance(item, ColumnInput):
                    if item.column not in source_columns:
                        errors.append(
                            f"Unknown source column: {table.source_table}.{item.column}"
                        )
                    continue

                aggregate = sources.get(item.table)

                if aggregate is None:
                    errors.append(f"Unknown aggregate table: {item.table}")
                    continue

                aggregate_columns = {col["name"] for col in aggregate["columns"]}

                if item.local_key not in source_columns:
                    errors.append("Unknown aggregate local key.")

                if item.value_column not in aggregate_columns:
                    errors.append("Unknown aggregate value column.")

                if item.foreign_key not in aggregate_columns:
                    errors.append("Unknown aggregate foreign key.")

                relationship = any(
                    fk["columns"] == [item.foreign_key]
                    and fk["referred_table"] == table.source_table
                    and fk["referred_columns"] == [item.local_key]
                    for fk in aggregate["foreign_keys"]
                )

                if not relationship:
                    errors.append("Aggregate lacks a matching foreign key.")

        completed.add(table.target_table)

    if not errors:
        errors.extend(validate_source_coverage(plan, source_schema))

    if not errors:
        errors.extend(validate_relationships(plan, source_schema, target_schema))

    return errors
