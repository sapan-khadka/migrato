"""Scoped, deterministic merging of AI correction patches."""

from pydantic import Field

from backend.migrato.ai.correction import proposal_digest
from backend.migrato.ai.structured import (
    ProposalModel,
    StructuredDraft,
    StructuredSuggestion,
)


class PatchError(ValueError):
    """Invalid or unauthorized correction patch."""


class CorrectionPatch(ProposalModel):
    base_digest: str
    replacements: list[StructuredSuggestion] = Field(max_length=30)
    questions: list[str] = Field(max_length=50)
    assumptions: list[str] = Field(max_length=50)


def field_key(item):
    return item.target_table, item.target_column


def apply_patch(
    draft: StructuredDraft,
    patch: CorrectionPatch,
    *,
    allowed_fields: set[tuple[str, str]],
) -> StructuredDraft:
    """Merge authorized replacements without mutating the draft."""

    original = StructuredDraft.model_validate(draft.model_dump())
    patch = CorrectionPatch.model_validate(patch.model_dump())

    if patch.base_digest != proposal_digest(original):
        raise PatchError("Stale proposal digest.")

    if not allowed_fields:
        raise PatchError("No authorized correction fields.")

    if (
        original.questions
        or original.assumptions
        or any(
            item.needs_review or item.operation == "unknown"
            for item in original.suggestions
        )
    ):
        raise PatchError("Original proposal is unresolved.")

    existing = {}

    for item in original.suggestions:
        key = field_key(item)

        if key in existing:
            raise PatchError("Duplicate original field.")

        existing[key] = item

    if not allowed_fields.issubset(existing):
        raise PatchError("Unknown authorized field.")

    replacements = {}

    for item in patch.replacements:
        key = field_key(item)

        if key not in allowed_fields:
            raise PatchError("Replacement outside correction scope.")

        if key in replacements:
            raise PatchError("Duplicate replacement field.")

        replacements[key] = item

    if not replacements and not (patch.questions or patch.assumptions):
        raise PatchError("Empty correction patch.")

    merged = StructuredDraft(
        suggestions=[
            replacements.get(field_key(item), item) for item in original.suggestions
        ],
        questions=patch.questions,
        assumptions=patch.assumptions,
    )

    return StructuredDraft.model_validate(merged.model_dump())
