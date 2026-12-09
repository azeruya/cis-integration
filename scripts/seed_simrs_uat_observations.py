import asyncio

from scripts.send_test_oru import (
    build_oru_message,
    send_oru,
)


# =========================================================
# Shared synthetic UAT configuration
# =========================================================

UAT_CONFIGURATION = {
    "sender_application": "Mindray",

    "sender_facility": "SYNTHETIC-UAT-GATEWAY",

    "receiving_facility": "1371010",

    "assigning_authority": "1371010",

    "identifier_type": "PI",

    "facility_code": "1371010",

    "department_code": "ICU",

    "room_code": "UAT-ROOM01",
}


# =========================================================
# Complete ICU observations
# =========================================================

ICU_RECORDS = [

    (
        "001",
        "080000",
        "R",
        {
            "heart_rate": 80,
            "spo2": 98,
            "respiratory_rate": 18,
            "systolic_bp": 120,
            "diastolic_bp": 78,
            "mean_arterial_pressure": 92,
            "temperature": "36.8",
            "cvp": 8,
        },
    ),

    (
        "002",
        "090000",
        "R",
        {
            "heart_rate": 85,
            "spo2": 97,
            "respiratory_rate": 20,
            "systolic_bp": 118,
            "diastolic_bp": 76,
            "mean_arterial_pressure": 90,
            "temperature": "37.0",
            "cvp": 9,
        },
    ),

    (
        "003",
        "100000",
        "R",
        {
            "heart_rate": 82,
            "spo2": 99,
            "respiratory_rate": 18,
            "systolic_bp": 122,
            "diastolic_bp": 80,
            "mean_arterial_pressure": 94,
            "temperature": "37.1",
            "cvp": 8,
        },
    ),

    (
        "004",
        "110000",
        "F",
        {
            "heart_rate": 88,
            "spo2": 98,
            "respiratory_rate": 21,
            "systolic_bp": 116,
            "diastolic_bp": 74,
            "mean_arterial_pressure": 88,
            "temperature": "37.2",
            "cvp": 10,
        },
    ),

    (
        "005",
        "120000",
        "R",
        {
            "heart_rate": 84,
            "spo2": 99,
            "respiratory_rate": 19,
            "systolic_bp": 124,
            "diastolic_bp": 82,
            "mean_arterial_pressure": 96,
            "temperature": "36.9",
            "cvp": 8,
        },
    ),
]


# =========================================================
# ACK verification
# =========================================================

def verify_ack(ack, control_id):

    msa = [
        segment.split("|")

        for segment in ack.split("\r")

        if segment.startswith("MSA|")
    ]

    if len(msa) != 1 or len(msa[0]) < 3:

        raise RuntimeError(
            "Invalid acknowledgement"
        )

    if msa[0][2] != control_id:

        raise RuntimeError(
            "Acknowledgement identity mismatch"
        )

    if msa[0][1] != "AA":

        raise RuntimeError(
            f"ORU rejected: {msa[0][1]}"
        )


# =========================================================
# Send one synthetic observation group
# =========================================================

async def send_record(
    patient_index,
    suffix,
    time,
    profile,
    result_status,
    values,
):

    patient_suffix = f"{patient_index:03d}"

    control_id = (
        f"UAT-ICU-ORU-{patient_suffix}-{suffix}"
    )

    payload = build_oru_message(

        control_id=control_id,

        observation_time=(
            f"20261208{time}+0700"
        ),

        bed=(
            f"UAT-ICU-BED{patient_index:02d}"
        ),

        mrn=(
            f"UAT-ICU-MRN-{patient_suffix}"
        ),

        visit_number=(
            f"UAT-ICU-REG-{patient_suffix}"
        ),

        patient_name=(
            f"Synthetic^UAT^Patient{patient_suffix}"
        ),

        dob="20000520",

        profile=profile,

        result_status=result_status,

        measurement_values=values,

        **UAT_CONFIGURATION,
    )

    ack = await send_oru(payload)

    verify_ack(
        ack,
        control_id,
    )

    print(
        "AA:",
        control_id,
        "| profile:", profile,
        "| status:", result_status,
    )


# =========================================================
# Main scenario
# =========================================================

async def main():

    confirmation = input(
        "Confirm the local listener uses "
        "cis_db_simrs_uat_v2. Type SEED UAT ORU: "
    )

    if confirmation != "SEED UAT ORU":

        print("Cancelled")

        return

    # Send the 09:00 record last to verify
    # delayed-message ordering.

    for index in (0, 2, 3, 4, 1):

        suffix, time, status, values = (
            ICU_RECORDS[index]
        )

        await send_record(
            patient_index=1,
            suffix=suffix,
            time=time,
            profile="icu",
            result_status=status,
            values=values,
        )

    # Patient B: partial vital-sign records.

    await send_record(
        patient_index=2,
        suffix="001",
        time="090000",
        profile="basic",
        result_status="R",
        values={
            "heart_rate": 75,
            "spo2": 98,
            "respiratory_rate": 17,
        },
    )

    await send_record(
        patient_index=2,
        suffix="002",
        time="110000",
        profile="basic",
        result_status="R",
        values={
            "heart_rate": 78,
            "spo2": 99,
            "respiratory_rate": 18,
        },
    )

    # Patient C intentionally receives no ORU.

    print()
    print("All seven synthetic ORU messages accepted")


if __name__ == "__main__":

    asyncio.run(main())