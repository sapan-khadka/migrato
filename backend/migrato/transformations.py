"""Deterministic, allowlisted migration transformations."""

from decimal import Decimal, InvalidOperation
from uuid import NAMESPACE_URL, uuid5


class TransformationError(ValueError):
    """Raised when a transformation cannot be safely performed."""


def exact_decimal(value):
    if isinstance(value, bool) or not isinstance(value, (Decimal, int, str)):
        raise TransformationError("Expected an exact decimal-compatible value.")

    try:
        result = Decimal(value)
    except InvalidOperation as exc:
        raise TransformationError("Invalid decimal value.") from exc

    if not result.is_finite():
        raise TransformationError("Non-finite decimal value.")

    return result


def dollars_to_cents(value):
    amount = exact_decimal(value)

    numerator, denominator = amount.as_integer_ratio()
    cents, remainder = divmod(numerator * 100, denominator)

    if remainder:
        raise TransformationError("Currency conversion would lose precision.")

    return cents


def split_name(value, *, part):
    if not isinstance(value, str):
        raise TransformationError("Expected a string name.")

    components = value.split()

    if len(components) != 2:
        raise TransformationError("Ambiguous name: exactly two components required.")

    if part == "first":
        return components[0]

    if part == "last":
        return components[1]

    raise TransformationError("Unknown name component.")


def normalize_plate(value):
    if not isinstance(value, str):
        raise TransformationError("Expected a string license plate.")

    normalized = value.strip().upper()

    if not normalized:
        raise TransformationError("License plate cannot be empty.")

    return normalized


def stable_uuid(value, *, namespace):
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise TransformationError("Invalid source identifier.")

    if not str(value).strip():
        raise TransformationError("Source identifier cannot be empty.")

    if not isinstance(namespace, str) or not namespace.strip():
        raise TransformationError("A namespace is required.")

    scoped_namespace = uuid5(NAMESPACE_URL, namespace)

    return uuid5(scoped_namespace, str(value))


def enum_map(value, *, mapping):
    key = str(value)

    if key not in mapping:
        raise TransformationError("Unknown enumeration value.")

    return mapping[key]


def outstanding_cents(assessed, adjustment, payments):
    assessed = dollars_to_cents(assessed)
    adjustment = dollars_to_cents(adjustment)
    payments = dollars_to_cents(payments)

    if min(assessed, adjustment, payments) < 0:
        raise TransformationError("Negative financial input.")

    if adjustment > assessed:
        raise TransformationError("Adjustment exceeds assessed amount.")

    balance = assessed - adjustment - payments

    if balance < 0:
        raise TransformationError("Payments exceed adjusted amount.")

    return balance


def copy_value(value):
    return value


OPERATIONS = {
    "copy": copy_value,
    "dollars_to_cents": dollars_to_cents,
    "split_name": split_name,
    "normalize_plate": normalize_plate,
    "stable_uuid": stable_uuid,
    "enum_map": enum_map,
    "outstanding_cents": outstanding_cents,
}


def apply_operation(operation, *args, **kwargs):
    if operation not in OPERATIONS:
        raise TransformationError("Unsupported transformation operation.")

    return OPERATIONS[operation](*args, **kwargs)
