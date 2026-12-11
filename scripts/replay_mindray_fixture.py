
import argparse
import asyncio
import re

from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from scripts.send_test_oru import (
    HOST,
    PORT,
    send_oru,
)


# =========================================================
# Local fixture configuration
# =========================================================

PROJECT_ROOT = Path(
    __file__
).resolve().parents[1]

FIXTURE_DIRECTORY = (
    PROJECT_ROOT
    / "tests"
    / "fixtures"
    / "mindray"
)

ALLOWED_FIXTURES = (

    "continuous_single_probe",

    "continuous_dual_probe",

    "continuous_extended_metrics",

    "invalid_metric",

    "missing_equipment",

    "multiple_equipment",

    "missing_second_equipment",

    "conflicting_equipment",

    "competing_sources",
)

EXPECTED_SENDER_APPLICATION = (
    "MINDRAY_EGATEWAY"
    "^00A0370027E84537"
    "^EUI-64"
)

EXPECTED_SENDER_FACILITY = "MINDRAY"

EXPECTED_DELIMITERS = "^~\\&"


# =========================================================
# Synthetic identifier validation
# =========================================================

def validate_synthetic_identifier(
    value,
    prefix,
):

    pattern = (
        re.escape(prefix)
        + r"[A-Za-z0-9_-]{1,64}"
    )

    if not re.fullmatch(
        pattern,
        value,
    ):

        raise ValueError(
            f"Expected synthetic identifier "
            f"with prefix {prefix}"
        )

    return value


# =========================================================
# HL7 timestamp validation
# =========================================================

def parse_fixture_timestamp(value):

    if not re.fullmatch(
        r"[0-9]{14}(?:\.[0-9]{1,6})?"
        r"[+-][0-9]{4}",
        value,
    ):

        raise ValueError(
            "Expected timezone-aware HL7 timestamp"
        )

    timestamp_format = (

        "%Y%m%d%H%M%S.%f%z"

        if "." in value

        else "%Y%m%d%H%M%S%z"
    )

    return datetime.strptime(
        value,
        timestamp_format,
    )


def format_timestamp(value):

    return value.strftime(
        "%Y%m%d%H%M%S%z"
    )


# =========================================================
# Load an approved fixture
# =========================================================

def load_fixture(fixture_name):

    if fixture_name not in ALLOWED_FIXTURES:

        raise ValueError(
            "Unsupported Mindray fixture"
        )

    path = (

        FIXTURE_DIRECTORY

        / f"{fixture_name}.hl7"
    )

    content = path.read_text(
        encoding="utf-8"
    )

    segments = content.splitlines()

    if not segments:

        raise ValueError(
            "Fixture is empty"
        )

    if any(
        not segment
        for segment in segments
    ):

        raise ValueError(
            "Fixture contains empty segments"
        )

    return segments


# =========================================================
# HL7 field helpers
#
# For normal segments:
# fields[1] corresponds to field 1.
#
# For MSH:
# fields[1] corresponds to MSH-2,
# because MSH-1 is the field separator.
# =========================================================

def get_field(fields, index):

    if index >= len(fields):

        return ""

    return fields[index]


def set_field(fields, index, value):

    while len(fields) <= index:

        fields.append("")

    fields[index] = value


# =========================================================
# Validate original fixture structure
# =========================================================

def validate_fixture(segments):

    segment_types = [

        segment.split("|", 1)[0]

        for segment in segments
    ]

    for required in (
        "MSH",
        "PID",
        "PV1",
        "OBR",
    ):

        if segment_types.count(required) != 1:

            raise ValueError(
                f"Expected exactly one {required}"
            )

    if segment_types[:4] != [

        "MSH",

        "PID",

        "PV1",

        "OBR",
    ]:

        raise ValueError(
            "Unexpected fixture segment order"
        )

    if len(segment_types) < 5:

        raise ValueError(
            "Fixture has no observations"
        )

    if any(
        name != "OBX"

        for name in segment_types[4:]
    ):

        raise ValueError(
            "Unsupported segment in fixture"
        )

    for segment in segments:

        if any(
            ord(character) < 32

            or ord(character) == 127

            for character in segment
        ):

            raise ValueError(
                "Control character inside segment"
            )

    msh = segments[0].split("|")

    if get_field(msh, 1) != EXPECTED_DELIMITERS:

        raise ValueError(
            "Unexpected HL7 delimiters"
        )

    if get_field(msh, 2) != (
        EXPECTED_SENDER_APPLICATION
    ):

        raise ValueError(
            "Unexpected sending application"
        )

    if get_field(msh, 3) != (
        EXPECTED_SENDER_FACILITY
    ):

        raise ValueError(
            "Unexpected sending facility"
        )

    if get_field(msh, 8) != (
        "ORU^R01^ORU_R01"
    ):

        raise ValueError(
            "Unsupported message type"
        )

    if get_field(msh, 10) != "T":

        raise ValueError(
            "Only test processing mode T is allowed"
        )

    if get_field(msh, 11) != "2.6":

        raise ValueError(
            "Unexpected HL7 version"
        )

    pid = segments[1].split("|")

    if get_field(pid, 3) != (
        "FIXTURE-MRN^^^HOSPITAL01^PI"
    ):

        raise ValueError(
            "Unexpected fixture patient identity"
        )

    pv1 = segments[2].split("|")

    if get_field(pv1, 19) != "FIXTURE-VISIT":

        raise ValueError(
            "Unexpected fixture visit identity"
        )

    obr = segments[3].split("|")

    if get_field(obr, 4) != (
        "182777000^monitoring of patient^SCT"
    ):

        raise ValueError(
            "Unsupported OBR service"
        )


# =========================================================
# Prepare message for a synthetic encounter
# =========================================================

def prepare_replay_message(
    fixture_name,
    *,
    mrn,
    visit_number,
    bed_code,
    observed_at,
    control_id=None,
):

    validate_synthetic_identifier(
        mrn,
        "FIXTURE-MRN-",
    )

    validate_synthetic_identifier(
        visit_number,
        "FIXTURE-REG-",
    )

    validate_synthetic_identifier(
        bed_code,
        "FIXTURE-BED-",
    )

    if control_id is None:

        control_id = (
            f"FIXTURE-ORU-"
            f"{uuid4().hex.upper()}"
        )

    validate_synthetic_identifier(
        control_id,
        "FIXTURE-ORU-",
    )

    target_time = parse_fixture_timestamp(
        observed_at
    )

    now = datetime.now(timezone.utc)

    if target_time > now:

        raise ValueError(
            "Observation timestamp cannot be future-dated"
        )

    segments = load_fixture(
        fixture_name
    )

    validate_fixture(segments)

    # Preserve relative measurement timing.
    #
    # If an observation was originally recorded
    # before the OBR timestamp, it must retain
    # that offset after replay.

    original_obr = segments[3].split("|")

    original_time = parse_fixture_timestamp(
        get_field(original_obr, 7)
    )

    time_shift = (
        target_time - original_time
    )

    prepared_segments = []

    for segment in segments:

        fields = segment.split("|")

        name = fields[0]

        if name == "MSH":

            set_field(
                fields,
                6,
                format_timestamp(now),
            )

            set_field(
                fields,
                9,
                control_id,
            )

        elif name == "PID":

            set_field(
                fields,
                3,
                f"{mrn}^^^HOSPITAL01^PI",
            )

        elif name == "PV1":

            set_field(
                fields,
                3,
                (
                    "ICU^FIXTURE-ROOM"
                    f"^{bed_code}^HOSPITAL01"
                ),
            )

            set_field(
                fields,
                19,
                visit_number,
            )

        elif name == "OBR":

            # Shift OBR-7 and OBR-8 when present.

            for position in (7, 8):

                original = get_field(
                    fields,
                    position,
                )

                if original:

                    shifted = (

                        parse_fixture_timestamp(
                            original
                        )

                        + time_shift
                    )

                    if shifted > now:

                        raise ValueError(
                            "Future-dated OBR timestamp"
                        )

                    set_field(
                        fields,
                        position,
                        format_timestamp(shifted),
                    )

        elif name == "OBX":

            # Structural OBXs usually have no OBX-14.
            # Never populate a timestamp where none
            # existed in the original fixture.

            original = get_field(
                fields,
                14,
            )

            if original:

                shifted = (

                    parse_fixture_timestamp(
                        original
                    )

                    + time_shift
                )

                if shifted > now:

                    raise ValueError(
                        "Future-dated OBX timestamp"
                    )

                set_field(
                    fields,
                    14,
                    format_timestamp(shifted),
                )

        prepared_segments.append(
            "|".join(fields)
        )

    payload = (
        "\r".join(prepared_segments)
        + "\r"
    )

    return payload, control_id


# =========================================================
# Validate acknowledgement
# =========================================================

def validate_ack(
    acknowledgement,
    control_id,
):

    msa_segments = [

        segment.split("|")

        for segment in acknowledgement.split("\r")

        if segment.startswith("MSA|")
    ]

    if len(msa_segments) != 1:

        raise ValueError(
            "Expected exactly one MSA segment"
        )

    fields = msa_segments[0]

    if len(fields) < 3:

        raise ValueError(
            "Incomplete MSA segment"
        )

    if fields[2] != control_id:

        raise ValueError(
            "ACK message control ID mismatch"
        )

    if fields[1] != "AA":

        raise ValueError(
            f"Fixture was not accepted: {fields[1]}"
        )

    return fields[1]


# =========================================================
# Local MLLP transmission
# =========================================================

async def replay_message(
    payload,
    control_id,
):

    if HOST != "127.0.0.1" or PORT != 2575:

        raise RuntimeError(
            "Fixture replay is restricted to "
            "127.0.0.1:2575"
        )

    acknowledgement = await send_oru(
        payload
    )

    validate_ack(
        acknowledgement,
        control_id,
    )

    return acknowledgement


# =========================================================
# Command-line interface
# =========================================================

def main():

    parser = argparse.ArgumentParser(

        description=(
            "Replay synthetic Mindray fixtures "
            "to the local CIS listener"
        ),
    )

    parser.add_argument(
        "fixture",
        choices=ALLOWED_FIXTURES,
    )

    parser.add_argument(
        "--mrn",
        required=True,
    )

    parser.add_argument(
        "--visit",
        required=True,
    )

    parser.add_argument(
        "--bed",
        required=True,
    )

    parser.add_argument(
        "--time",
        required=True,
    )

    parser.add_argument(
        "--id",
        default=None,
    )

    parser.add_argument(

        "--send",

        action="store_true",

        help=(
            "Transmit the prepared fixture. "
            "Without this flag, preview only."
        ),
    )

    args = parser.parse_args()

    payload, control_id = (
        prepare_replay_message(

            args.fixture,

            mrn=args.mrn,

            visit_number=args.visit,

            bed_code=args.bed,

            observed_at=args.time,

            control_id=args.id,
        )
    )

    print()

    print(f"Fixture: {args.fixture}")

    print(f"Control ID: {control_id}")

    print(f"MRN: {args.mrn}")

    print(f"Visit: {args.visit}")

    print(f"Observation time: {args.time}")

    print()

    print(
        payload.replace("\r", "\n")
    )

    if not args.send:

        print(
            "DRY RUN — no message transmitted"
        )

        return

    acknowledgement = asyncio.run(
        replay_message(
            payload,
            control_id,
        )
    )

    print("Received acknowledgement:")

    print(
        acknowledgement.replace("\r", "\n")
    )

    print(
        f"ACK verified: {control_id} -> AA"
    )


if __name__ == "__main__":

    main()
