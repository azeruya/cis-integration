import argparse
import asyncio
import re

from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation


# ---------------------------------------------------------
# Local development configuration
# ---------------------------------------------------------

HOST = "127.0.0.1"
PORT = 2575

MLLP_START = b"\x0b"
MLLP_END = b"\x1c\r"

# ---------------------------------------------------------
# Synthetic clinical containment paths
# Mindray eGateway HL7 Reference Manual v35.0
# ---------------------------------------------------------

SYNTHETIC_CONTAINMENT_PATHS = {
    "147842": "1.7.4.147842",
    "150456": "1.3.1.150456",
    "151578": "1.7.1.151578",
    "150021": "1.1.9.150021",
    "150022": "1.1.9.150022",
    "150023": "1.1.9.150023",
    "150344": "1.2.1.150344",
    "150087": "1.1.1.150087",
}


SYNTHETIC_EQUIPMENT_ID = (
    "661000049B000205"
)


APERIODIC_OBSERVATION_CODES = frozenset({
    "150021",
    "150022",
    "150023",
})

# ---------------------------------------------------------
# Build HL7 segment using actual field positions
# ---------------------------------------------------------

def build_segment(name, fields):

    last_position = max(fields)

    values = [""] * last_position

    for position, value in fields.items():

        values[position - 1] = str(value)

    return name + "|" + "|".join(values)


# ---------------------------------------------------------
# Build synthetic ORU message
# ---------------------------------------------------------

def build_oru_message(
    control_id,
    observation_time,
    bed,
    mrn="E2E-MRN-001",
    visit_number="E2E-REG-001",
    patient_name="Synthetic^Integration",
    dob="20000520",
    profile="basic",
    result_status="F",
    sender_application="Mindray",
    sender_facility="HOSPITAL01",
    receiving_facility="HOSPITAL01",
    assigning_authority="HOSPITAL01",
    identifier_type="PI",
    facility_code="HOSPITAL01",
    department_code="ICU",
    room_code="ICU01",
    measurement_values=None,
):

    # Restrict command-line identifiers to simple
    # synthetic values without HL7 delimiters.

    for value in (
        control_id,
        bed,
        mrn,
        visit_number,
        sender_application,
        sender_facility,
        receiving_facility,
        assigning_authority,
        identifier_type,
        facility_code,
        department_code,
        room_code,
    ):

        if not re.fullmatch(
            r"[A-Za-z0-9_-]+",
            value,
        ):

            raise ValueError(
                "Invalid synthetic identifier"
            )

    parsed_time = datetime.strptime(
        observation_time,
        "%Y%m%d%H%M%S%z",
    )

    observation_time = parsed_time.strftime(
        "%Y%m%d%H%M%S%z"
    )

    message_time = datetime.now(
        timezone.utc
    ).strftime(
        "%Y%m%d%H%M%S%z"
    )

    # -----------------------------------------------------
    # MSH — Message header
    # -----------------------------------------------------

    msh = "|".join([
        "MSH",
        "^~\\&",
        sender_application,
        sender_facility,
        "CIS",
        receiving_facility,
        message_time,
        "",
        "ORU^R01^ORU_R01",
        control_id,
        "T",
        "2.6",
    ])

    # -----------------------------------------------------
    # PID — Patient identification
    # -----------------------------------------------------

    pid = build_segment(
        "PID",
        {
            1: "1",
            3: (
                f"{mrn}^^^{assigning_authority}"
                f"^{identifier_type}"
            ),
            5: patient_name,
            7: dob,
            8: "M",
        },
    )

    # -----------------------------------------------------
    # PV1 — Patient visit and location
    # -----------------------------------------------------

    pv1 = build_segment(
        "PV1",
        {
            1: "1",
            2: "I",
            3: (
                f"{department_code}^{room_code}"
                f"^{bed}^{facility_code}"
            ),
            19: visit_number,
        },
    )

    # -----------------------------------------------------
    # OBR — Observation group
    # -----------------------------------------------------

    obr = build_segment(
        "OBR",
        {
            1: "1",
            3: control_id,
            4: "182777000^monitoring of patient^SCT",
            7: observation_time,
        },
    )

    # -----------------------------------------------------
    # OBX — Individual vital signs
    # -----------------------------------------------------

    observations = [
        (
            "1",
            "147842^MDC_ECG_HEART_RATE^MDC",
            "80",
            "264864^MDC_DIM_BEAT_PER_MIN^MDC",
        ),
        (
            "2",
            "150456^MDC_PULS_OXIM_SAT_O2^MDC",
            "98",
            "262688^MDC_DIM_PERCENT^MDC",
        ),
        (
            "3",
            "151578^MDC_TTHOR_RESP_RATE^MDC",
            "18",
            "264928^MDC_DIM_RESP_PER_MIN^MDC",
        ),
    ]

    if profile not in ("basic", "icu"):

        raise ValueError(
            "Unsupported synthetic observation profile"
        )

    if profile == "icu":

        observations.extend([

            (
                "4",
                "150021^MDC_PRESS_BLD_NONINV_SYS^MDC",
                "120",
                "266016^MDC_DIM_MMHG^MDC",
            ),

            (
                "5",
                "150022^MDC_PRESS_BLD_NONINV_DIA^MDC",
                "78",
                "266016^MDC_DIM_MMHG^MDC",
            ),

            (
                "6",
                "150023^MDC_PRESS_BLD_NONINV_MEAN^MDC",
                "92",
                "266016^MDC_DIM_MMHG^MDC",
            ),

            (
                "7",
                "150344^MDC_TEMP^MDC",
                "36.8",
                "268192^MDC_DIM_DEGC^MDC",
            ),

            (
                "8",
                "150087^MDC_PRESS_BLD_VEN_CENT_MEAN^MDC",
                "8",
                "266016^MDC_DIM_MMHG^MDC",
            ),

        ])

    if result_status not in ("F", "R", "X"):

        raise ValueError(
            "Unsupported synthetic result status"
        )

    overrides = validate_synthetic_measurement_values(
        measurement_values
    )

    available_codes = {
        code.split("^", 1)[0]
        for _, code, _, _ in observations
    }

    if not set(overrides).issubset(available_codes):

        raise ValueError(
            "Measurement override is not available "
            "in the selected profile"
        )

    obx_segments = []

    for set_id, code, value, unit in observations:

        observation_code = code.split(
            "^",
            1,
        )[0]

        value = overrides.get(
            observation_code,
            value,
        )

        fields = {

            1: set_id,

            2: (
                "NM"
                if result_status != "X"
                else ""
            ),

            3: code,

            4: SYNTHETIC_CONTAINMENT_PATHS[
                observation_code
            ],

            5: (
                value
                if result_status != "X"
                else ""
            ),

            6: unit,

            11: result_status,

            14: observation_time,
        }

        # -----------------------------------------------------
        # OBX-17 — Observation method
        # -----------------------------------------------------

        if observation_code in (
            APERIODIC_OBSERVATION_CODES
        ):

            fields[17] = "^APERIODIC"

        # -----------------------------------------------------
        # OBX-18 — Equipment identifier
        #
        # Supply the identifier on the first OBX.
        # Subsequent OBXs inherit the equipment context.
        # -----------------------------------------------------

        if set_id == "1":

            fields[18] = (

                f"{SYNTHETIC_EQUIPMENT_ID}"

                f"^^{SYNTHETIC_EQUIPMENT_ID}"

                "^EUI-64"
            )

        segment = build_segment(
            "OBX",
            fields,
        )

        obx_segments.append(segment)

    segments = [
        msh,
        pid,
        pv1,
        obr,
        *obx_segments,
    ]

    return "\r".join(segments) + "\r"

SYNTHETIC_PARAMETER_CODES = {
    "heart_rate": "147842",
    "spo2": "150456",
    "respiratory_rate": "151578",
    "systolic_bp": "150021",
    "diastolic_bp": "150022",
    "mean_arterial_pressure": "150023",
    "temperature": "150344",
    "cvp": "150087",
}


def validate_synthetic_measurement_values(values):

    if values is None:

        return {}

    if not isinstance(values, dict):

        raise ValueError(
            "Measurement overrides must be a dictionary"
        )

    normalized = {}

    for field, value in values.items():

        if field not in SYNTHETIC_PARAMETER_CODES:

            raise ValueError(
                "Unsupported synthetic measurement field"
            )

        if isinstance(value, bool):

            raise ValueError(
                "Invalid synthetic measurement value"
            )

        raw_value = str(value)

        if (
            len(raw_value) > 32
            or not re.fullmatch(
                r"-?[0-9]+(?:\.[0-9]+)?",
                raw_value,
            )
        ):

            raise ValueError(
                "Invalid synthetic measurement value"
            )

        try:

            numeric = Decimal(raw_value)

        except InvalidOperation as exc:

            raise ValueError(
                "Invalid synthetic measurement value"
            ) from exc

        if not numeric.is_finite():

            raise ValueError(
                "Invalid synthetic measurement value"
            )

        normalized[
            SYNTHETIC_PARAMETER_CODES[field]
        ] = raw_value

    return normalized

# ---------------------------------------------------------
# Receive MLLP acknowledgement
# ---------------------------------------------------------

async def receive_ack(reader):

    buffer = bytearray()

    while True:

        chunk = await reader.read(4096)

        if not chunk:

            raise ConnectionError(
                "Connection closed before ACK"
            )

        buffer.extend(chunk)

        if len(buffer) > 1024 * 1024:

            raise ValueError(
                "ACK exceeds maximum size"
            )

        if MLLP_END in buffer:

            frame, _, remaining = bytes(
                buffer
            ).partition(MLLP_END)

            if not frame.startswith(MLLP_START):

                raise ValueError(
                    "Invalid MLLP acknowledgement"
                )

            if remaining:

                raise ValueError(
                    "Unexpected additional ACK data"
                )

            return frame[1:].decode("utf-8")


# ---------------------------------------------------------
# Send ORU to local CIS listener
# ---------------------------------------------------------

async def send_oru(payload):

    reader, writer = await asyncio.wait_for(
        asyncio.open_connection(HOST, PORT),
        timeout=5,
    )

    try:

        framed = (
            MLLP_START
            + payload.encode("utf-8")
            + MLLP_END
        )

        writer.write(framed)

        await asyncio.wait_for(
            writer.drain(),
            timeout=5,
        )

        ack = await asyncio.wait_for(
            receive_ack(reader),
            timeout=10,
        )

        return ack

    finally:

        writer.close()

        await writer.wait_closed()


# ---------------------------------------------------------
# Command-line entry point
# ---------------------------------------------------------

def main():

    parser = argparse.ArgumentParser(
        description="Send synthetic ORU to local CIS"
    )

    parser.add_argument(
        "--id",
        required=True,
    )

    parser.add_argument(
        "--time",
        required=True,
    )

    parser.add_argument(
        "--bed",
        required=True,
    )

    parser.add_argument(
        "--mrn",
        default="E2E-MRN-001",
    )

    parser.add_argument(
        "--visit",
        default="E2E-REG-001",
    )

    parser.add_argument(
        "--name",
        default="Synthetic^Integration",
    )

    parser.add_argument(
        "--dob",
        default="20000520",
    )

    parser.add_argument(
        "--profile",
        choices=["basic", "icu"],
        default="basic",
    )

    parser.add_argument(
        "--result-status",
        choices=["F", "R", "X"],
        default="F",
    )

    parser.add_argument(
        "--sender-application",
        default="Mindray",
    )

    parser.add_argument(
        "--sender-facility",
        default="HOSPITAL01",
    )

    parser.add_argument(
        "--receiving-facility",
        default="HOSPITAL01",
    )

    parser.add_argument(
        "--assigning-authority",
        default="HOSPITAL01",
    )

    parser.add_argument(
        "--identifier-type",
        default="PI",
    )

    parser.add_argument(
        "--facility-code",
        default="HOSPITAL01",
    )

    parser.add_argument(
        "--department-code",
        default="ICU",
    )

    parser.add_argument(
        "--room-code",
        default="ICU01",
    )

    for field in SYNTHETIC_PARAMETER_CODES:

        parser.add_argument(
            "--" + field.replace("_", "-"),
            dest=field,
            default=None,
        )

    args = parser.parse_args()

    measurement_values = {

        field: getattr(args, field)

        for field in SYNTHETIC_PARAMETER_CODES

        if getattr(args, field) is not None
    }

    payload = build_oru_message(
        control_id=args.id,
        observation_time=args.time,
        bed=args.bed,
        mrn=args.mrn,
        visit_number=args.visit,
        patient_name=args.name,
        dob=args.dob,
        profile=args.profile,
        result_status=args.result_status,
        sender_application=args.sender_application,
        sender_facility=args.sender_facility,
        receiving_facility=args.receiving_facility,
        assigning_authority=args.assigning_authority,
        identifier_type=args.identifier_type,
        facility_code=args.facility_code,
        department_code=args.department_code,
        room_code=args.room_code,
        measurement_values=measurement_values,
    )

    print("\nOutgoing synthetic ORU:")

    print(payload.replace("\r", "\n"))

    ack = asyncio.run(
        send_oru(payload)
    )

    print("\nReceived acknowledgement:")

    print(ack.replace("\r", "\n"))

    msa_segments = [
        segment
        for segment in ack.split("\r")
        if segment.startswith("MSA|")
    ]

    if len(msa_segments) != 1:

        raise ValueError(
            "Expected exactly one MSA segment"
        )

    fields = msa_segments[0].split("|")

    if len(fields) < 3:

        raise ValueError(
            "Incomplete acknowledgement"
        )

    if fields[2] != args.id:

        raise ValueError(
            "Acknowledgement control ID mismatch"
        )

    print("ACK code:", fields[1])

    print("Correlated message ID:", fields[2])


if __name__ == "__main__":

    main()