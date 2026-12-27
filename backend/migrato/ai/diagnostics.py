"""Restrict migration diagnostics before external transmission."""

import re

ALLOWED_CODES = {
    "PLAN_COMPILATION_FAILED": "compilation",
    "TRANSFORMATION_FAILED": "transformation",
    "RECORD_CONSTRAINT_FAILED": "validation",
    "INDEPENDENT_VERIFICATION_FAILED": "reconciliation",
}

ALLOWED_OPERATIONS = {
    "copy",
    "split_name",
    "normalize_plate",
    "dollars_to_cents",
    "stable_uuid",
    "enum_map",
    "outstanding_cents",
}

MAX_DIAGNOSTICS = 50
MAX_ERROR_COUNT = 100_000

REASONS = {
    "UUID namespace mismatch": "UUID_NAMESPACE_MISMATCH",
    "Source relationship mismatch": "SOURCE_RELATIONSHIP_MISMATCH",
    "Incompatible relationship operations": "RELATIONSHIP_OPERATION_MISMATCH",
    "Cannot compile target field": "INVALID_FIELD_MAPPING",
    "Missing target fields": "MISSING_TARGET_FIELDS",
    "Duplicate target field": "DUPLICATE_TARGET_FIELD",
    "Unexpected target field": "UNEXPECTED_TARGET_FIELD",
    "Unknown source column": "UNKNOWN_SOURCE_COLUMN",
    "Unknown source table": "UNKNOWN_SOURCE_TABLE",
    "Unmapped source table": "UNMAPPED_SOURCE_TABLE",
    "Source table mapped multiple times": "DUPLICATE_SOURCE_MAPPING",
    "null values": "NULL_VALUES",
    "duplicate keys": "DUPLICATE_KEYS",
    "unresolved foreign keys": "UNRESOLVED_FOREIGN_KEYS",
}


def sanitize_diagnostics(diagnostics, target_schema):
    """Return only recognized structural diagnostic information."""

    if not isinstance(diagnostics, list):
        raise TypeError("Diagnostics must be a list.")

    allowed_fields = {
        (table["name"], column["name"])
        for table in target_schema["tables"]
        for column in table["columns"]
    }

    sanitized = []

    for item in diagnostics[:MAX_DIAGNOSTICS]:
        if not isinstance(item, dict):
            raise TypeError("Invalid diagnostic.")

        code = item.get("code")

        if code not in ALLOWED_CODES:
            raise ValueError("Unsupported diagnostic code.")

        stage = ALLOWED_CODES[code]

        if item.get("stage") != stage:
            raise ValueError("Diagnostic stage mismatch.")

        result = {
            "stage": stage,
            "code": code,
        }

        message = item.get("message", "")

        if not isinstance(message, str):
            raise TypeError("Invalid diagnostic message.")

        message = message[:2000]

        fields = []

        for table, column in sorted(allowed_fields):
            dotted = f"{table}.{column}"
            pair = repr((table, column))

            if dotted in message or pair in message:
                fields.append(
                    {
                        "table": table,
                        "column": column,
                    }
                )

        if fields:
            result["target_fields"] = fields[:30]

        reasons = sorted(
            {reason for pattern, reason in REASONS.items() if pattern in message}
        )

        if reasons:
            result["reasons"] = reasons

        operation = re.search(
            r"\boperation ([a-z_]+)\b",
            message,
        )

        if operation and operation.group(1) in ALLOWED_OPERATIONS:
            result["operation"] = operation.group(1)

        count = item.get("count")

        if type(count) is int and 0 <= count <= MAX_ERROR_COUNT:
            result["count"] = count

        sanitized.append(result)

    return sanitized
