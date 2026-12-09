
from pathlib import Path

from scripts.send_test_oru import (
    build_segment,
)


# =========================================================
# Fixture configuration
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

OBSERVED_AT = "20261209090000+0700"

EQUIPMENT_ID = "661000049B000205"

EQUIPMENT_IDENTIFIER = (
    f"{EQUIPMENT_ID}"
    f"^BIG_DIPPER^{EQUIPMENT_ID}"
    "^EUI-64"
)

SENDER_APPLICATION = (
    "MINDRAY_EGATEWAY"
    "^00A0370027E84537"
    "^EUI-64"
)

SENDER_FACILITY = "MINDRAY"


# =========================================================
# Structural OBX definitions
# Reference: Mindray v35.0, section 5.1
# and continuous parameter example, page 444.
# =========================================================

def structural_obx(
    set_id,
    code,
    text,
    path,
    *,
    equipment=None,
):

    fields = {

        1: set_id,

        3: f"{code}^{text}^MDC",

        4: path,

        11: "X",
    }

    if equipment is not None:

        fields[18] = equipment

    return build_segment(
        "OBX",
        fields,
    )


# =========================================================
# Clinical measurement OBX
# =========================================================

def measurement_obx(
    set_id,
    code,
    text,
    path,
    value,
    unit_code,
    unit_text,
    *,
    coding_system="MDC",
    result_status="R",
    observed_at=OBSERVED_AT,
    abnormal_flags=None,
    equipment=None,
    method=None,
):

    fields = {

        1: set_id,

        2: (
            "NM"
            if result_status != "X"
            else ""
        ),

        3: (
            f"{code}^{text}"
            f"^{coding_system}"
        ),

        4: path,

        5: (
            value
            if result_status != "X"
            else ""
        ),

        6: (
            f"{unit_code}"
            f"^{unit_text}^MDC"
        ),

        11: result_status,

        14: observed_at,
    }

    if abnormal_flags is not None:

        fields[8] = abnormal_flags

    if equipment is not None:

        fields[18] = equipment

    if method is not None:

        fields[17] = f"^{method}"

    return build_segment(
        "OBX",
        fields,
    )


# =========================================================
# Synthetic message envelope
# =========================================================

def build_message(
    control_id,
    observations,
):

    msh = "|".join([

        "MSH",

        "^~\\&",

        SENDER_APPLICATION,

        SENDER_FACILITY,

        "CIS",

        "HOSPITAL01",

        OBSERVED_AT,

        "",

        "ORU^R01^ORU_R01",

        control_id,

        "T",

        "2.6",
    ])

    pid = build_segment(

        "PID",

        {

            1: "1",

            3: (
                "FIXTURE-MRN"
                "^^^HOSPITAL01^PI"
            ),

            5: "Synthetic^Fixture",

            7: "20000520",

            8: "M",
        },
    )

    pv1 = build_segment(

        "PV1",

        {

            1: "1",

            2: "I",

            3: (
                "ICU^FIXTURE-ROOM"
                "^FIXTURE-BED^HOSPITAL01"
            ),

            19: "FIXTURE-VISIT",
        },
    )

    obr = build_segment(

        "OBR",

        {

            1: "1",

            2: (
                "1^MINDRAY_EGATEWAY"
                "^00A0370027E84537"
                "^EUI-64"
            ),

            3: (
                "1^MINDRAY_EGATEWAY"
                "^00A0370027E84537"
                "^EUI-64"
            ),

            4: (
                "182777000"
                "^monitoring of patient^SCT"
            ),

            7: OBSERVED_AT,
        },
    )

    # Files use one HL7 segment per line.
    # Replay converts line endings to HL7 CR.

    return "\n".join([

        msh,

        pid,

        pv1,

        obr,

        *observations,

    ]) + "\n"


# =========================================================
# Fixture 1 — One temperature probe
# =========================================================

def continuous_single_probe():

    return build_message(

        "FIXTURE-CONT-001",

        [

            structural_obx(
                1,
                "69965",
                "MDC_DEV_MON_PHYSIO_MULTI_PARAM_MDS",
                "1.0.0.0",
                equipment=EQUIPMENT_IDENTIFIER,
            ),

            structural_obx(
                2,
                "69902",
                "MDC_DEV_METER_TEMP_VMD",
                "1.2.0.0",
            ),

            structural_obx(
                3,
                "69903",
                "MDC_DEV_METER_TEMP_CHAN",
                "1.2.1.0",
            ),

            measurement_obx(
                4,
                "150344",
                "MDC_TEMP",
                "1.2.1.150344",
                "98.6",
                "266560",
                "MDC_DIM_FAHR",
            ),
        ],
    )


# =========================================================
# Fixture 2 — Two temperature probes
# =========================================================

def continuous_dual_probe():

    return build_message(

        "FIXTURE-CONT-002",

        [

            structural_obx(
                1,
                "69965",
                "MDC_DEV_MON_PHYSIO_MULTI_PARAM_MDS",
                "1.0.0.0",
                equipment=EQUIPMENT_IDENTIFIER,
            ),

            structural_obx(
                2,
                "69902",
                "MDC_DEV_METER_TEMP_VMD",
                "1.2.0.0",
            ),

            structural_obx(
                3,
                "69903",
                "MDC_DEV_METER_TEMP_CHAN",
                "1.2.1.0",
            ),

            measurement_obx(
                4,
                "150344",
                "MDC_TEMP",
                "1.2.1.150344",
                "98.6",
                "266560",
                "MDC_DIM_FAHR",
            ),

            structural_obx(
                5,
                "69903",
                "MDC_DEV_METER_TEMP_CHAN",
                "1.2.2.0",
            ),

            measurement_obx(
                6,
                "150344",
                "MDC_TEMP",
                "1.2.2.150344",
                "99.0",
                "266560",
                "MDC_DIM_FAHR",
            ),
        ],
    )


# =========================================================
# Fixture 3 — Supported and unsupported metrics
# =========================================================

def continuous_extended_metrics():

    return build_message(

        "FIXTURE-CONT-003",

        [

            structural_obx(
                1,
                "69965",
                "MDC_DEV_MON_PHYSIO_MULTI_PARAM_MDS",
                "1.0.0.0",
                equipment=EQUIPMENT_IDENTIFIER,
            ),

            structural_obx(
                2,
                "69642",
                "MDC_DEV_ANALY_SAT_O2_VMD",
                "1.3.0.0",
            ),

            structural_obx(
                3,
                "69643",
                "MDC_DEV_ANALY_SAT_O2_CHAN",
                "1.3.1.0",
            ),

            measurement_obx(
                4,
                "150456",
                "MDC_PULS_OXIM_SAT_O2",
                "1.3.1.150456",
                "98",
                "262688",
                "MDC_DIM_PERCENT",
            ),

            # Pulse rate from pulse oximeter.
            # Not ECG heart rate.

            measurement_obx(
                5,
                "149530",
                "MDC_PULS_OXIM_PULS_RATE",
                "1.3.1.149530",
                "60",
                "264864",
                "MDC_DIM_BEAT_PER_MIN",
            ),

            # Perfusion index.
            # Not supported by the current basic API.

            measurement_obx(
                6,
                "150488",
                "MDC_BLD_PERF_INDEX",
                "1.3.1.150488",
                "12.00",
                "262688",
                "MDC_DIM_PERCENT",
            ),

            structural_obx(
                7,
                "69798",
                "MDC_DEV_ECG_VMD",
                "1.7.0.0",
            ),

            structural_obx(
                8,
                "70667",
                "MDC_DEV_ECG_RESP_CHAN",
                "1.7.1.0",
            ),

            measurement_obx(
                9,
                "151578",
                "MDC_TTHOR_RESP_RATE",
                "1.7.1.151578",
                "20",
                "264928",
                "MDC_DIM_RESP_PER_MIN",
            ),
        ],
    )


# =========================================================
# Fixture 4 — Invalid clinical measurement
# Constructed negative test.
# =========================================================

def invalid_metric():

    return build_message(

        "FIXTURE-INVALID-001",

        [

            structural_obx(
                1,
                "69965",
                "MDC_DEV_MON_PHYSIO_MULTI_PARAM_MDS",
                "1.0.0.0",
                equipment=EQUIPMENT_IDENTIFIER,
            ),

            structural_obx(
                2,
                "69642",
                "MDC_DEV_ANALY_SAT_O2_VMD",
                "1.3.0.0",
            ),

            structural_obx(
                3,
                "69643",
                "MDC_DEV_ANALY_SAT_O2_CHAN",
                "1.3.1.0",
            ),

            measurement_obx(
                4,
                "150456",
                "MDC_PULS_OXIM_SAT_O2",
                "1.3.1.150456",
                "",
                "262688",
                "MDC_DIM_PERCENT",
                result_status="X",
            ),
        ],
    )


# =========================================================
# Fixture 5 — Missing equipment identity
# Constructed negative test.
# =========================================================

def missing_equipment():

    return build_message(

        "FIXTURE-EQUIPMENT-001",

        [

            structural_obx(
                1,
                "69965",
                "MDC_DEV_MON_PHYSIO_MULTI_PARAM_MDS",
                "1.0.0.0",
            ),

            structural_obx(
                2,
                "69642",
                "MDC_DEV_ANALY_SAT_O2_VMD",
                "1.3.0.0",
            ),

            structural_obx(
                3,
                "69643",
                "MDC_DEV_ANALY_SAT_O2_CHAN",
                "1.3.1.0",
            ),

            measurement_obx(
                4,
                "150456",
                "MDC_PULS_OXIM_SAT_O2",
                "1.3.1.150456",
                "98",
                "262688",
                "MDC_DIM_PERCENT",
            ),
        ],
    )


# =========================================================
# Additional synthetic equipment identity
# =========================================================

SECOND_EQUIPMENT_ID = "661000049B000206"

SECOND_EQUIPMENT_IDENTIFIER = (
    f"{SECOND_EQUIPMENT_ID}"
    f"^BIG_DIPPER^{SECOND_EQUIPMENT_ID}"
    "^EUI-64"
)


def monitor_root(set_id, system, equipment=None):

    return structural_obx(
        set_id,
        "69965",
        "MDC_DEV_MON_PHYSIO_MULTI_PARAM_MDS",
        f"{system}.0.0.0",
        equipment=equipment,
    )


# =========================================================
# Fixture 6 — Independent equipment systems
# =========================================================

def multiple_equipment():

    return build_message(

        "FIXTURE-MULTI-001",

        [
            monitor_root(
                1,
                "1",
                EQUIPMENT_IDENTIFIER,
            ),

            measurement_obx(
                2,
                "150456",
                "MDC_PULS_OXIM_SAT_O2",
                "1.3.1.150456",
                "98",
                "262688",
                "MDC_DIM_PERCENT",
            ),

            monitor_root(
                3,
                "2",
                SECOND_EQUIPMENT_IDENTIFIER,
            ),

            measurement_obx(
                4,
                "150344",
                "MDC_TEMP",
                "2.2.1.150344",
                "37.2",
                "268192",
                "MDC_DIM_DEGC",
            ),

            # Return to the first system.
            # Its original equipment context must remain.

            measurement_obx(
                5,
                "151578",
                "MDC_TTHOR_RESP_RATE",
                "1.7.1.151578",
                "20",
                "264928",
                "MDC_DIM_RESP_PER_MIN",
            ),
        ],
    )


# =========================================================
# Fixture 7 — Missing identity in second system
# =========================================================

def missing_second_equipment():

    return build_message(

        "FIXTURE-MULTI-002",

        [
            monitor_root(
                1,
                "1",
                EQUIPMENT_IDENTIFIER,
            ),

            measurement_obx(
                2,
                "150456",
                "MDC_PULS_OXIM_SAT_O2",
                "1.3.1.150456",
                "98",
                "262688",
                "MDC_DIM_PERCENT",
            ),

            monitor_root(
                3,
                "2",
            ),

            measurement_obx(
                4,
                "150344",
                "MDC_TEMP",
                "2.2.1.150344",
                "37.2",
                "268192",
                "MDC_DIM_DEGC",
            ),
        ],
    )


# =========================================================
# Fixture 8 — Conflicting equipment identities
# =========================================================

def conflicting_equipment():

    return build_message(

        "FIXTURE-CONFLICT-001",

        [
            monitor_root(
                1,
                "1",
                EQUIPMENT_IDENTIFIER,
            ),

            measurement_obx(
                2,
                "150456",
                "MDC_PULS_OXIM_SAT_O2",
                "1.3.1.150456",
                "98",
                "262688",
                "MDC_DIM_PERCENT",
            ),

            # A second identity is reported for
            # the same containment system.

            monitor_root(
                3,
                "1",
                SECOND_EQUIPMENT_IDENTIFIER,
            ),

            measurement_obx(
                4,
                "151578",
                "MDC_TTHOR_RESP_RATE",
                "1.7.1.151578",
                "20",
                "264928",
                "MDC_DIM_RESP_PER_MIN",
            ),
        ],
    )


# =========================================================
# Fixture 9 — Competing measurement sources
# =========================================================

def competing_sources():

    observations = [

        monitor_root(
            1,
            "1",
            EQUIPMENT_IDENTIFIER,
        ),

        # ECG heart rate.

        measurement_obx(
            2,
            "147842",
            "MDC_ECG_HEART_RATE",
            "1.7.4.147842",
            "80",
            "264864",
            "MDC_DIM_BEAT_PER_MIN",
        ),

        # Alternative HR source from NIBP.

        measurement_obx(
            3,
            "147842",
            "MDC_ECG_HEART_RATE",
            "1.1.9.147842",
            "92",
            "264864",
            "MDC_DIM_BEAT_PER_MIN",
            method="APERIODIC",
        ),
    ]

    pressure_parameters = (

        (
            "150021",
            "MDC_PRESS_BLD_NONINV_SYS",
            "120",
            "135",
        ),

        (
            "150022",
            "MDC_PRESS_BLD_NONINV_DIA",
            "80",
            "90",
        ),

        (
            "150023",
            "MDC_PRESS_BLD_NONINV_MEAN",
            "93",
            "105",
        ),
    )

    # Individual cuff measurement: channel 9.

    for code, text, individual, average in (
        pressure_parameters
    ):

        observations.append(

            measurement_obx(
                len(observations) + 1,
                code,
                text,
                f"1.1.9.{code}",
                individual,
                "266016",
                "MDC_DIM_MMHG",
                method="APERIODIC",
            )
        )

    # Averaged cuff measurement: channel 14.

    for code, text, individual, average in (
        pressure_parameters
    ):

        observations.append(

            measurement_obx(
                len(observations) + 1,
                code,
                text,
                f"1.1.14.{code}",
                average,
                "266016",
                "MDC_DIM_MMHG",
            )
        )

    return build_message(
        "FIXTURE-SOURCES-001",
        observations,
    )

# =========================================================
# Generate reviewable fixture files
# =========================================================

FIXTURES = {

    "continuous_single_probe.hl7":
        continuous_single_probe,

    "continuous_dual_probe.hl7":
        continuous_dual_probe,

    "continuous_extended_metrics.hl7":
        continuous_extended_metrics,

    "invalid_metric.hl7":
        invalid_metric,

    "missing_equipment.hl7":
        missing_equipment,

    "multiple_equipment.hl7":
        multiple_equipment,

    "missing_second_equipment.hl7":
        missing_second_equipment,

    "conflicting_equipment.hl7":
        conflicting_equipment,

    "competing_sources.hl7":
        competing_sources,
}


def main():

    FIXTURE_DIRECTORY.mkdir(
        parents=True,
        exist_ok=True,
    )

    for filename, builder in FIXTURES.items():

        path = (
            FIXTURE_DIRECTORY
            / filename
        )

        path.write_text(

            builder(),

            encoding="utf-8",
        )

        print(
            f"Created {path.relative_to(PROJECT_ROOT)}"
        )

    print()

    print(
        f"Generated {len(FIXTURES)} Mindray fixtures"
    )


if __name__ == "__main__":

    main()
