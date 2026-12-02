from datetime import datetime
import re


def parse_hl7_timestamp(value):
    """
    Converts a timezone-qualified HL7 timestamp into datetime.

    Supports:
    YYYYMMDDHHMMSS+/-ZZZZ
    YYYYMMDDHHMMSS.fraction+/-ZZZZ

    Returns None if the timestamp is empty, incomplete,
    or does not include a timezone.
    """

    if not value:
        return None

    match = re.fullmatch(
        r"(\d{14})(?:\.(\d{1,6}))?([+-]\d{4})",
        value
    )

    if not match:
        return None

    date_part, fraction, offset = match.groups()

    normalized = date_part

    if fraction:
        normalized += "." + fraction.ljust(6, "0")

    normalized += offset

    formats = [
        "%Y%m%d%H%M%S.%f%z",
        "%Y%m%d%H%M%S%z",
    ]

    for timestamp_format in formats:
        try:
            return datetime.strptime(normalized, timestamp_format)
        except ValueError:
            continue

    return None