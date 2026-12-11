
import re

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Optional, Union


# =========================================================
# Supported observation value types
# =========================================================

SUPPORTED_VALUE_TYPES = frozenset({
    "NM",
    "ST",
    "CNE",
    "CWE",
    "SN",
})


# HL7 numerical representation:
# optional sign, integer or decimal.
#
# Scientific notation is intentionally not supported
# by this initial decoder.

NUMERIC_PATTERN = re.compile(
    r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)"
)


# =========================================================
# Decoded value models
# =========================================================

@dataclass(frozen=True)
class CodedValue:

    identifier: Optional[str]

    text: Optional[str]

    coding_system: Optional[str]

    alternate_identifier: Optional[str] = None

    alternate_text: Optional[str] = None

    alternate_coding_system: Optional[str] = None

    coding_system_version: Optional[str] = None

    alternate_coding_system_version: Optional[str] = None

    original_text: Optional[str] = None

@dataclass(frozen=True)
class StructuredNumericValue:

    comparator: Optional[str]

    first_number: Decimal

    separator: str

    second_number: Decimal

    @property
    def display_value(self):

        return (
            f"{self.first_number}"
            f"{self.separator}"
            f"{self.second_number}"
        )

@dataclass(frozen=True)
class DecodedObservationValue:

    value_type: Optional[str]

    raw_value: Optional[str]

    status: str

    value: Optional[
        Union[
            Decimal,
            str,
            CodedValue,
            StructuredNumericValue,
        ]
    ] = None

    reason: Optional[str] = None


# =========================================================
# Numeric decoding
# =========================================================

def decode_numeric(raw_value):

    if not isinstance(raw_value, str):
        return None

    if not NUMERIC_PATTERN.fullmatch(raw_value):
        return None

    try:

        value = Decimal(raw_value)

    except InvalidOperation:

        return None

    if not value.is_finite():
        return None

    return value


# =========================================================
# Text decoding
# =========================================================

def decode_text(raw_value):

    if not isinstance(raw_value, str):
        return None

    if not raw_value.strip():
        return None

    if any(
        ord(char) < 32
        or 127 <= ord(char) <= 159
        for char in raw_value
    ):
        return None

    # Preserve the original text.
    # Do not trim or change medication names.

    return raw_value


# =========================================================
# Coded value decoding
# =========================================================

def decode_coded(
    raw_value,
    value_type,
    component_separator="^",
):

    if value_type not in ("CNE", "CWE"):
        return None

    if not isinstance(raw_value, str):
        return None

    if not raw_value.strip():
        return None

    if any(
        ord(char) < 32
        or 127 <= ord(char) <= 159
        for char in raw_value
    ):
        return None

    if (
        not isinstance(component_separator, str)
        or len(component_separator) != 1
    ):
        return None

    components = raw_value.split(
        component_separator
    )

    # Initial support for the first nine components.
    # Preserve unsupported extended representations
    # as raw data rather than silently dropping them.

    if len(components) > 9:
        return None

    components += [""] * (
        9 - len(components)
    )

    (
        identifier,
        description,
        coding_system,
        alternate_identifier,
        alternate_text,
        alternate_coding_system,
        coding_system_version,
        alternate_coding_system_version,
        original_text,
    ) = components

    # Primary code and coding system must appear
    # together whenever a primary code is supplied.

    if bool(identifier.strip()) != bool(
        coding_system.strip()
    ):
        return None

    # Apply the same rule to alternate codes.

    if bool(alternate_identifier.strip()) != bool(
        alternate_coding_system.strip()
    ):
        return None

    # Do not normalize identifiers silently.

    for component in (
        identifier,
        coding_system,
        alternate_identifier,
        alternate_coding_system,
    ):

        if component != component.strip():
            return None

    if value_type == "CNE":

        # CNE requires an identifiable coded value.
        # Free text alone is not sufficient.

        if not identifier or not coding_system:
            return None

    elif value_type == "CWE":

        # CWE can represent uncoded text.
        # Do not invent an identifier for it.

        if not (
            identifier
            or alternate_identifier
            or description.strip()
            or original_text.strip()
        ):
            return None

    return CodedValue(

        identifier=identifier or None,

        text=description or None,

        coding_system=coding_system or None,

        alternate_identifier=(
            alternate_identifier or None
        ),

        alternate_text=alternate_text or None,

        alternate_coding_system=(
            alternate_coding_system or None
        ),

        coding_system_version=(
            coding_system_version or None
        ),

        alternate_coding_system_version=(
            alternate_coding_system_version or None
        ),

        original_text=original_text or None,
    )

# =========================================================
# Structured numeric decoding
# Mindray eGateway HL7 Manual v35.0, Table 12
#
# Initial scope: SN ratio representations
# Example: ^1^:^2
# =========================================================

def decode_structured_numeric(
    raw_value,
    component_separator="^",
):
    """
    Decode a structured numeric ratio.

    Supported representation:
        comparator ^ first ^ separator ^ second

    This initial implementation supports ratios
    with an empty comparator and ":" separator.

    Clinical interpretation of the ratio is
    performed separately.
    """

    if not isinstance(raw_value, str):
        return None

    if (
        not isinstance(component_separator, str)
        or len(component_separator) != 1
        or component_separator == ":"
    ):
        return None

    components = raw_value.split(
        component_separator
    )

    if len(components) != 4:
        return None

    (
        comparator,
        first_raw,
        separator,
        second_raw,
    ) = components

    if comparator != "":
        return None

    if separator != ":":
        return None

    first_number = decode_numeric(first_raw)

    second_number = decode_numeric(second_raw)

    if first_number is None:
        return None

    if second_number is None:
        return None

    return StructuredNumericValue(
        comparator=None,
        first_number=first_number,
        separator=separator,
        second_number=second_number,
    )

# =========================================================
# Main observation value decoder
# =========================================================

def decode_observation_value(
    value_type,
    raw_value,
    *,
    component_separator="^",
    repetition_separator="~",
    escape_character="\\",
    result_status=None,
):

    """
    Decode a single, unescaped OBX-5 field.

    This function interprets value representation only.

    It does not validate patient association,
    observation units, device identity or clinical
    applicability.

    Repeated and escaped values are deliberately
    deferred until delimiter-aware decoding is
    integrated with the parser.
    """

    def result(
        status,
        value=None,
        reason=None,
    ):

        return DecodedObservationValue(
            value_type=value_type,
            raw_value=raw_value,
            status=status,
            value=value,
            reason=reason,
        )

    # Mindray uses X for invalid observation values.
    # Structural OBX rows may also use X; determining
    # their structural role is outside this decoder.

    if result_status == "X":

        return result(
            "invalid",
            reason="invalid_result_status",
        )

    if raw_value is None or raw_value == "":

        return result(
            "missing",
            reason="empty_value",
        )

    if not isinstance(raw_value, str):

        return result(
            "invalid",
            reason="invalid_value_representation",
        )

    if value_type is None or value_type == "":

        return result(
            "invalid",
            reason="missing_value_type",
        )

    if not isinstance(value_type, str):

        return result(
            "invalid",
            reason="invalid_value_type",
        )

    if value_type not in SUPPORTED_VALUE_TYPES:

        return result(
            "unsupported",
            reason="unsupported_value_type",
        )

    delimiters = (
        component_separator,
        repetition_separator,
        escape_character,
    )

    if (
        not all(
            isinstance(item, str)
            and len(item) == 1
            for item in delimiters
        )
        or len(set(delimiters)) != 3
    ):

        return result(
            "invalid",
            reason="invalid_delimiters",
        )

    if escape_character in raw_value:

        return result(
            "unsupported",
            reason="escaped_value_not_supported",
        )

    if repetition_separator in raw_value:

        return result(
            "unsupported",
            reason="repeated_value_not_supported",
        )

    if value_type == "NM":

        value = decode_numeric(raw_value)

    elif value_type == "ST":

        # A literal component separator in an ST
        # value should have been HL7-escaped.

        if component_separator in raw_value:

            return result(
                "invalid",
                reason="unexpected_component_separator",
            )

        value = decode_text(raw_value)
    
    elif value_type == "SN":

        components = raw_value.split(
            component_separator
        )

        if len(components) == 4:

            comparator = components[0]

            separator = components[2]

            if (
                comparator != ""
                or separator != ":"
            ):

                return result(
                    "unsupported",
                    reason=(
                        "unsupported_structured_numeric_form"
                    ),
                )

        value = decode_structured_numeric(
            raw_value,
            component_separator,
        )

    else:

        value = decode_coded(
            raw_value,
            value_type,
            component_separator,
        )


    if value is None:

        return result(
            "invalid",
            reason="invalid_value_format",
        )

    return result(
        "decoded",
        value=value,
    )
