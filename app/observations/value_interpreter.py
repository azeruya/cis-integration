
import json

from dataclasses import asdict
from decimal import Decimal

from app.observations.value_decoder import (
    CodedValue,
    StructuredNumericValue,
    DecodedObservationValue,
    decode_observation_value,
)


# =========================================================
# Default HL7 delimiters
# =========================================================

DEFAULT_DELIMITERS = {
    "field": "|",
    "component": "^",
    "repetition": "~",
    "escape": "\\",
    "subcomponent": "&",
}


# =========================================================
# Validate delimiter configuration
# =========================================================

def valid_delimiters(delimiters):

    if not isinstance(delimiters, dict):
        return False

    values = [
        delimiters.get(key)
        for key in DEFAULT_DELIMITERS
    ]

    if not all(
        isinstance(value, str)
        and len(value) == 1
        and 33 <= ord(value) <= 126
        and not value.isalnum()
        for value in values
    ):
        return False

    return len(set(values)) == 5


# =========================================================
# Interpret parsed OBX value
# =========================================================

def interpret_observation_value(
    observation,
    delimiters=None,
):

    value_type = observation.get("value_type")

    raw_value = observation.get("value")

    result_status = observation.get("status")

    if delimiters is None:

        delimiters = DEFAULT_DELIMITERS

    if not valid_delimiters(delimiters):

        return DecodedObservationValue(
            value_type=value_type,
            raw_value=raw_value,
            status="invalid",
            reason="invalid_delimiters",
        )

    if (
        isinstance(raw_value, str)
        and result_status != "X"
    ):

        # OBX-5 cannot contain an unescaped
        # field separator.

        if delimiters["field"] in raw_value:

            return DecodedObservationValue(
                value_type=value_type,
                raw_value=raw_value,
                status="invalid",
                reason="unexpected_field_separator",
            )

        # Subcomponent interpretation is not
        # supported by the current value decoder.

        if (
            delimiters["subcomponent"]
            in raw_value
        ):

            return DecodedObservationValue(
                value_type=value_type,
                raw_value=raw_value,
                status="unsupported",
                reason=(
                    "subcomponent_value_not_supported"
                ),
            )

    return decode_observation_value(
        value_type,
        raw_value,
        component_separator=(
            delimiters["component"]
        ),
        repetition_separator=(
            delimiters["repetition"]
        ),
        escape_character=(
            delimiters["escape"]
        ),
        result_status=result_status,
    )


# =========================================================
# Serialize decoded representation
# =========================================================

def serialize_decoded_value(decoded):

    if decoded.status != "decoded":
        return None

    value = decoded.value

    if isinstance(value, Decimal):

        return {
            "number": format(value, "f"),
        }

    if isinstance(value, str):

        return {
            "text": value,
        }

    if isinstance(value, CodedValue):

        return asdict(value)

    if isinstance(
        value,
        StructuredNumericValue,
    ):

        return {
            "comparator": value.comparator,

            "first_number": format(
                value.first_number,
                "f",
            ),

            "separator": value.separator,

            "second_number": format(
                value.second_number,
                "f",
            ),
        }

    raise TypeError(
        "Unexpected decoded observation type"
    )


# =========================================================
# Prepare database persistence fields
# =========================================================

def prepare_decoded_observation(
    observation,
    delimiters=None,
):

    decoded = interpret_observation_value(
        observation,
        delimiters,
    )

    payload = serialize_decoded_value(
        decoded
    )

    return {
        "value_decode_status": decoded.status,

        "value_decode_reason": decoded.reason,

        "value_decoded": (
            json.dumps(
                payload,
                ensure_ascii=False,
                allow_nan=False,
            )
            if payload is not None
            else None
        ),
    }
