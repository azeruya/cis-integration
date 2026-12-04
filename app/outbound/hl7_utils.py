
from datetime import date, datetime
from typing import Optional, Union


# HL7 default encoding characters:
#
# |  Field separator
# ^  Component separator
# ~  Repetition separator
# \  Escape character
# &  Subcomponent separator


HL7_ESCAPE_MAP = {
    "\\": "\\E\\",
    "|": "\\F\\",
    "^": "\\S\\",
    "~": "\\R\\",
    "&": "\\T\\",
}


def escape_hl7(value) -> str:
    """
    Escape reserved HL7 characters in a data value.

    Only use this on individual data values,
    not on an already assembled HL7 field or segment.
    """

    if value is None:
        return ""

    value = str(value)

    if any(ord(character) < 32 for character in value):
        raise ValueError(
            "HL7 data values must not contain "
            "control characters"
        )

    return "".join(
        HL7_ESCAPE_MAP.get(character, character)
        for character in value
    )


def format_hl7_datetime(
    value: Optional[Union[str, datetime]],
) -> str:
    """
    Convert an ISO timestamp or datetime into
    an HL7 timestamp with timezone offset.
    """

    if value is None:
        return ""

    if isinstance(value, str):

        if value.endswith("Z"):
            value = value[:-1] + "+00:00"

        value = datetime.fromisoformat(value)

    if not isinstance(value, datetime):
        raise TypeError(
            "Expected a datetime or ISO timestamp"
        )

    if (
        value.tzinfo is None
        or value.utcoffset() is None
    ):
        raise ValueError(
            "HL7 timestamp must be timezone-aware"
        )

    return value.strftime("%Y%m%d%H%M%S%z")


def format_hl7_date(
    value: Optional[Union[str, date]],
) -> str:
    """
    Convert a date into HL7 YYYYMMDD format.
    """

    if value is None:
        return ""

    if isinstance(value, str):
        value = date.fromisoformat(value)

    if (
        not isinstance(value, date)
        or isinstance(value, datetime)
    ):
        raise TypeError(
            "Expected a date or ISO date string"
        )

    return value.strftime("%Y%m%d")


def build_components(*components) -> str:
    """
    Escape and combine HL7 component values.

    Preserve empty intermediate components while
    removing unnecessary trailing empty components.
    """

    values = [
        escape_hl7(component)
        for component in components
    ]

    while values and values[-1] == "":
        values.pop()

    return "^".join(values)


def build_segment(
    segment_name: str,
    fields: dict,
) -> str:
    """
    Construct a non-MSH HL7 segment using
    explicit field positions.

    Example:
        build_segment(
            "PID",
            {3: "MRN001", 8: "M"},
        )

    Field values must already be escaped and
    composite fields must already be assembled.
    """

    if (
        len(segment_name) != 3
        or not segment_name.isalnum()
        or segment_name != segment_name.upper()
    ):
        raise ValueError(
            "Invalid HL7 segment name"
        )

    if segment_name == "MSH":
        raise ValueError(
            "MSH requires a dedicated builder"
        )

    if not fields:
        return segment_name

    for position in fields:

        if (
            type(position) is not int
            or position < 1
        ):
            raise ValueError(
                "Field positions must be positive integers"
            )

    values = [""] * max(fields.keys())

    for position, value in fields.items():

        value = "" if value is None else str(value)

        if "|" in value:
            raise ValueError(
                "Unescaped field separator"
            )

        if any(ord(character) < 32 for character in value):
            raise ValueError(
                "Invalid control character in HL7 field"
            )

        values[position - 1] = value

    while values and values[-1] == "":
        values.pop()

    if not values:
        return segment_name

    return segment_name + "|" + "|".join(values)
