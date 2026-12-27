"""Structured AI transformation proposals and local compilation."""

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.migrato.plan import FieldMapping


class ProposalModel(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)


class ProposedInput(ProposalModel):
    kind: Literal["column", "sum"]
    column: str | None
    table: str | None
    value_column: str | None
    foreign_key: str | None
    local_key: str | None


class EnumEntry(ProposalModel):
    source_value: str
    target_value: str


class StructuredSuggestion(ProposalModel):
    source_table: str | None
    target_table: str
    target_column: str

    operation: Literal[
        "copy",
        "split_name",
        "normalize_plate",
        "dollars_to_cents",
        "stable_uuid",
        "enum_map",
        "outstanding_cents",
        "unknown",
    ]

    inputs: list[ProposedInput] = Field(max_length=3)
    part: Literal["first", "last"] | None
    namespace: str | None
    enum_entries: list[EnumEntry] | None

    explanation: str
    needs_review: bool
    confidence: float = Field(ge=0, le=1)


class StructuredDraft(ProposalModel):
    suggestions: list[StructuredSuggestion] = Field(max_length=100)
    questions: list[str] = Field(max_length=50)
    assumptions: list[str] = Field(max_length=50)


def compile_field(suggestion):
    """Compile a resolved proposal into the existing field contract."""

    suggestion = StructuredSuggestion.model_validate(suggestion.model_dump())

    if suggestion.needs_review:
        raise ValueError("Suggestion requires human review.")

    if suggestion.operation == "unknown":
        raise ValueError("Unknown operation cannot be compiled.")

    if not suggestion.source_table:
        raise ValueError("Source table is required.")

    inputs = []

    for item in suggestion.inputs:
        if item.kind == "column":
            if item.table not in (None, suggestion.source_table):
                raise ValueError("Column input belongs to a different source table.")

            if (
                not item.column
                or item.value_column is not None
                or item.foreign_key is not None
                or item.local_key is not None
            ):
                raise ValueError("Invalid column input parameters.")

            inputs.append(
                {
                    "kind": "column",
                    "column": item.column,
                }
            )

        elif item.kind == "sum":
            if item.column is not None:
                raise ValueError("Aggregate cannot use a column field.")

            inputs.append(item.model_dump(exclude_none=True))

    mapping = None

    if suggestion.enum_entries is not None:
        mapping = {}

        for entry in suggestion.enum_entries:
            if entry.source_value in mapping:
                raise ValueError("Duplicate enum source value.")

            mapping[entry.source_value] = entry.target_value

    return FieldMapping.model_validate(
        {
            "target_column": suggestion.target_column,
            "operation": suggestion.operation,
            "inputs": inputs,
            "part": suggestion.part,
            "namespace": suggestion.namespace,
            "mapping": mapping,
        }
    )
