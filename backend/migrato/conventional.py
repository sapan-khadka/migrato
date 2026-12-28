"""Review-only conventional planning with deterministic schema heuristics."""

import hashlib
import json
from collections import Counter
from itertools import permutations

from backend.migrato.ai.clarifications import validate_clarifications
from backend.migrato.ai.compiler import compile_plan
from backend.migrato.ai.structured import StructuredDraft
from backend.migrato.baseline import normalize_name, rank_mappings, type_family
from backend.migrato.plan import MigrationPlan, plan_digest

MAX_TABLES = 8
VERSION = "conventional_review_v1"


def digest(value):
    encoded = json.dumps(value, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(encoded).hexdigest()


def table_index(schema):
    tables = {table["name"]: table for table in schema["tables"]}
    if len(tables) != len(schema["tables"]):
        raise ValueError("Duplicate schema table.")
    return tables


def relationship_shape(tables, assignment):
    return Counter(
        (assignment[name], assignment[fk["referred_table"]], len(fk["columns"]))
        for name, table in tables.items()
        for fk in table["foreign_keys"]
    )


def choose_tables(source, target, ranking):
    """Prefer a one-to-one mapping preserving directed FK shape, then rank score."""

    source_names = sorted(source)
    target_names = sorted(target)
    scores = {
        (mapping["target_table"], candidate["source_table"]): round(
            candidate["score"] * 10000
        )
        for mapping in ranking["mappings"]
        for candidate in mapping["candidates"]
    }
    source_shape = relationship_shape(source, {name: name for name in source})
    best_score = None
    best_assignment = None
    best_graph = False
    for choices in permutations(source_names):
        assignment = dict(zip(target_names, choices, strict=True))
        graph_match = relationship_shape(target, assignment) == source_shape
        score = (
            graph_match,
            sum(
                scores[target_name, source_name]
                for target_name, source_name in assignment.items()
            ),
        )
        if best_score is None or score > best_score:
            best_score = score
            best_assignment = assignment
            best_graph = graph_match
    return best_assignment, best_graph


def key_column(target_col, source_table, target_table, assignment):
    name = target_col["name"]
    if (
        target_table["primary_key"] == [name]
        or (name.startswith("legacy_") and name.endswith("_id"))
    ) and len(source_table["primary_key"]) == 1:
        return source_table["primary_key"][0]
    matching = []
    for fk in target_table["foreign_keys"]:
        if fk["columns"] != [name]:
            continue
        parent = assignment[fk["referred_table"]]
        matching.extend(
            related["columns"][0]
            for related in source_table["foreign_keys"]
            if related["referred_table"] == parent and len(related["columns"]) == 1
        )
    return matching[0] if len(matching) == 1 else None


def column_input(column, table):
    return {
        "kind": "column",
        "column": column,
        "table": table,
        "value_column": None,
        "foreign_key": None,
        "local_key": None,
    }


def propose_field(column, source_table, target_table, assignment, candidates):
    """Use generic type/name/key rules; never approve inferred business semantics."""

    name = column["name"]
    normalized = normalize_name(name)
    target_type = type_family(column["type"])
    columns = {item["name"]: item for item in source_table["columns"]}
    ordered = [item["source_column"] for item in candidates]
    compatible = [
        item for item in ordered if type_family(columns[item]["type"]) == target_type
    ]
    monetary = [
        item for item in ordered if type_family(columns[item]["type"]) == "decimal"
    ]
    codes = [
        item
        for item in ordered
        if type_family(columns[item]["type"]) == "integer"
        and any(word in normalize_name(item) for word in ("stat", "code", "enum"))
    ]
    key = key_column(column, source_table, target_table, assignment)
    chosen = key or (compatible or ordered)[0]
    operation = "unknown"
    part = None
    inputs = None
    explanation = "No justified operation inferred; select inputs and an operation."
    source_type = type_family(columns[chosen]["type"])

    if normalized.endswith("cents") and (
        "outstanding" in normalized or "balance" in normalized
    ):
        operation = "outstanding_cents"
        inputs = []
        explanation = "Supply assessed and adjustment columns plus related payment sum."
    elif target_type == "uuid" and key and source_type == "integer":
        operation = "stable_uuid"
        explanation = (
            "Key relationship suggests stable UUID; supply approved namespace."
        )
    elif target_type == "integer" and normalized.endswith("cents") and monetary:
        chosen = monetary[0]
        operation = "dollars_to_cents"
        explanation = "Decimal-to-cents hint; confirm source column and currency units."
    elif target_type == "text" and normalized in ("firstname", "lastname"):
        exact = [item for item in compatible if normalize_name(item) == normalized]
        full = [
            item
            for item in compatible
            if "full" in normalize_name(item)
            and ("name" in normalize_name(item) or "nm" in normalize_name(item))
        ]
        if len(exact) == 1:
            chosen = exact[0]
            operation = "copy"
            explanation = "Matching named text field; confirm semantics."
        elif len(full) == 1:
            chosen = full[0]
            operation = "split_name"
            part = "first" if normalized == "firstname" else "last"
            explanation = "Full-name hint; confirm approved name-splitting rule."
    elif target_type == "text" and "status" in normalized and codes:
        chosen = codes[0]
        operation = "enum_map"
        explanation = "Status-code hint; supply confirmed vocabulary."
    elif (
        target_type == "text"
        and normalized in ("licenseplate", "platenumber", "registrationplate")
        and source_type == "text"
    ):
        operation = "normalize_plate"
        explanation = "Plate-text hint; confirm normalization and source column."
    elif source_type == target_type:
        operation = "copy"
        explanation = "Compatible type or key-role hint; confirm business meaning."

    return {
        "source_table": source_table["name"],
        "target_table": target_table["name"],
        "target_column": name,
        "operation": operation,
        "inputs": inputs
        if inputs is not None
        else [column_input(chosen, source_table["name"])],
        "part": part,
        "namespace": None,
        "enum_entries": None,
        "explanation": explanation,
        "needs_review": True,
        "confidence": 0.0,
    }


def create_packet(source_schema, target_schema, *, scenario, clarifications):
    """Create an editable review packet using only supplied planning evidence."""

    source = table_index(source_schema)
    target = table_index(target_schema)
    if len(source) != len(target) or not 1 <= len(source) <= MAX_TABLES:
        raise ValueError("Conventional v1 requires one-to-one schemas with 1–8 tables.")
    if any(not table["columns"] for table in (*source.values(), *target.values())):
        raise ValueError("Every table must have columns.")
    business = (
        validate_clarifications(clarifications, scenario=scenario)
        if clarifications is not None
        else None
    )
    top_k = max(len(source), *(len(table["columns"]) for table in source.values()))
    ranking = rank_mappings(source_schema, target_schema, top_k=top_k)
    assignment, graph_match = choose_tables(source, target, ranking)
    suggestions = []
    hints = []
    for mapping in ranking["mappings"]:
        target_name = mapping["target_table"]
        chosen_table = assignment[target_name]
        selected = next(
            item
            for item in mapping["candidates"]
            if item["source_table"] == chosen_table
        )
        columns = {
            item["target_column"]: item["candidates"] for item in selected["columns"]
        }
        for field in target[target_name]["columns"]:
            suggestion = propose_field(
                field,
                source[chosen_table],
                target[target_name],
                assignment,
                columns[field["name"]],
            )
            suggestions.append(suggestion)
            hints.append(
                {
                    "target_table": target_name,
                    "target_column": field["name"],
                    "source_table": chosen_table,
                    "ranked_columns": columns[field["name"]][:3],
                }
            )
    draft = StructuredDraft.model_validate(
        {
            "suggestions": suggestions,
            "questions": [
                "Confirm every mapping, business rule, and transformation parameter."
            ],
            "assumptions": [],
        }
    ).model_dump(mode="json")
    context = {
        "version": VERSION,
        "scenario": scenario,
        "source_schema": source_schema,
        "target_schema": target_schema,
        "approved_business_requirements": business,
        "table_assignment": assignment,
        "foreign_key_shape_matches": graph_match,
        "ranked_hints": hints,
        "draft": draft,
    }
    return {
        "context": context,
        "context_sha256": digest(context),
        "review": {
            "confirmed": False,
            "reviewer": "",
            "migration_execution_authorized": False,
            "draft": json.loads(json.dumps(draft)),
        },
    }


def structure(item):
    return {
        key: item[key]
        for key in (
            "source_table",
            "operation",
            "inputs",
            "part",
            "namespace",
            "enum_entries",
        )
    }


def compile_review(packet, source_schema, target_schema, *, scenario, clarifications):
    """Recompute the trusted draft, validate explicit review, and compile without writes."""

    expected = create_packet(
        source_schema, target_schema, scenario=scenario, clarifications=clarifications
    )
    if (
        set(packet) != set(expected)
        or packet["context_sha256"] != expected["context_sha256"]
        or digest(packet["context"]) != expected["context_sha256"]
    ):
        raise ValueError("Review context is altered or stale.")
    review = packet["review"]
    if (
        set(review) != set(expected["review"])
        or review["confirmed"] is not True
        or review["migration_execution_authorized"] is not False
        or not isinstance(review["reviewer"], str)
        or not review["reviewer"].strip()
    ):
        raise ValueError("Explicit human review confirmation is required.")
    draft = StructuredDraft.model_validate(review["draft"])
    if draft.questions or draft.assumptions:
        raise ValueError("Resolve review questions and assumptions before compilation.")
    if any(not item.explanation.strip() for item in draft.suggestions):
        raise ValueError("Every reviewed field must have an explanation.")
    compiled = compile_plan(draft, source_schema, target_schema)
    plan = MigrationPlan.model_validate(
        {**compiled.model_dump(), "planner": "traditional"}
    )
    previous = {
        (item["target_table"], item["target_column"]): structure(item)
        for item in expected["context"]["draft"]["suggestions"]
    }
    current = draft.model_dump(mode="json")
    changed = [
        [item["target_table"], item["target_column"]]
        for item in current["suggestions"]
        if previous[(item["target_table"], item["target_column"])] != structure(item)
    ]
    return {
        "status": "compiled_unapproved_candidate",
        "planner": "traditional",
        "scenario": scenario,
        "approved": False,
        "migration_execution_authorized": False,
        "live_api_requests": 0,
        "destination_writes": 0,
        "context_sha256": expected["context_sha256"],
        "review_sha256": digest(review),
        "reviewer": review["reviewer"],
        "reviewed_fields": len(current["suggestions"]),
        "structurally_changed_fields": changed,
        "plan_sha256": plan_digest(plan),
        "plan": plan.model_dump(mode="json"),
        "human_review_seconds": None,
    }
