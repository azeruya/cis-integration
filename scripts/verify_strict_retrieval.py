
import asyncio
import json

from datetime import datetime, timedelta, timezone
from urllib.error import HTTPError
from urllib.request import Request, urlopen
from uuid import uuid4

from scripts.send_test_oru import (
    build_oru_message,
    send_oru,
)


# =========================================================
# Local synthetic test configuration
# =========================================================

BASE_URL = "http://127.0.0.1:8002/api/v1"

API_KEY = "local-strict-e2e-test-key"

FACILITY_CODE = "HOSPITAL01"

SOURCE_SYSTEM = "SIMRS"

SENDER_APPLICATION = "Mindray"

SENDER_FACILITY = "SYNTHETIC-EXTENDED"

WIB = timezone(timedelta(hours=7))

FIELDS = (
    "heart_rate",
    "spo2",
    "respiratory_rate",
    "systolic_bp",
    "diastolic_bp",
    "mean_arterial_pressure",
    "temperature",
    "cvp",
)


# =========================================================
# HTTP helper
# =========================================================

def api_request(
    path,
    *,
    method="GET",
    payload=None,
    authenticated=True,
    expected_status=200,
):

    headers = {
        "Accept": "application/json",
    }

    if authenticated:

        headers["X-API-Key"] = API_KEY

    body = None

    if payload is not None:

        body = json.dumps(payload).encode(
            "utf-8"
        )

        headers["Content-Type"] = (
            "application/json"
        )

    request = Request(
        BASE_URL + path,
        data=body,
        headers=headers,
        method=method,
    )

    try:

        with urlopen(
            request,
            timeout=10,
        ) as response:

            status = response.status

            raw = response.read()

    except HTTPError as error:

        status = error.code

        raw = error.read()

    assert status == expected_status, (
        f"{method} {path}: "
        f"expected HTTP {expected_status}, "
        f"received {status}. "
        f"Response: {raw.decode('utf-8')}"
    )

    return json.loads(raw)


# =========================================================
# Create a synthetic admission
# =========================================================

def create_admission(
    event_id,
    mrn,
    visit_number,
    bed_code,
    admitted_at,
):

    timestamp = admitted_at.isoformat()

    payload = {

        "event_id": event_id,

        "event_type": "ADMISSION",

        "occurred_at": timestamp,

        "source_system": SOURCE_SYSTEM,

        "facility_code": FACILITY_CODE,

        "data": {

            "patient": {

                "mrn": mrn,

                "name": "Synthetic Integration",

                "dob": "2000-05-20",

                "sex": "M",
            },

            "admission": {

                "visit_number": visit_number,

                "admitted_at": timestamp,
            },

            "location": {

                "department_code": "ICU",

                "department_name": (
                    "Intensive Care Unit"
                ),

                "room_code": "STRICT-ROOM",

                "room_name": "Synthetic Room",

                "bed_code": bed_code,

                "bed_name": "Synthetic Bed",
            },
        },
    }

    return api_request(
        "/adt/events",
        method="POST",
        payload=payload,
        expected_status=202,
    )


# =========================================================
# Build synthetic HL7 observation message
# =========================================================

def create_oru(
    control_id,
    observed_at,
    mrn,
    visit_number,
    bed_code,
    *,
    profile,
    result_status,
    measurement_values=None,
):

    return build_oru_message(

        control_id=control_id,

        observation_time=observed_at.strftime(
            "%Y%m%d%H%M%S%z"
        ),

        bed=bed_code,

        mrn=mrn,

        visit_number=visit_number,

        patient_name="Synthetic^Integration",

        dob="20000520",

        profile=profile,

        result_status=result_status,

        sender_application=(
            SENDER_APPLICATION
        ),

        sender_facility=SENDER_FACILITY,

        receiving_facility=FACILITY_CODE,

        assigning_authority=FACILITY_CODE,

        identifier_type="PI",

        facility_code=FACILITY_CODE,

        department_code="ICU",

        room_code="STRICT-ROOM",

        measurement_values=(
            measurement_values
        ),
    )


# =========================================================
# Validate HL7 acknowledgement
# =========================================================

def transmit_oru(payload, control_id):

    ack = asyncio.run(
        send_oru(payload)
    )

    msa = next(

        (
            segment.split("|")

            for segment in ack.split("\r")

            if segment.startswith("MSA|")
        ),

        None,
    )

    assert msa is not None, (
        "ACK does not contain an MSA segment"
    )

    assert msa[1] == "AA", (
        f"Expected AA, received {msa}"
    )

    assert msa[2] == control_id, (
        "ACK message control ID mismatch"
    )

    print(
        f"  ACK verified: {control_id} -> AA"
    )


# =========================================================
# Observation retrieval helpers
# =========================================================

def latest(visit_number):

    return api_request(
        f"/observations/{visit_number}/latest"
    )


def history(
    visit_number,
    start_date,
    end_date,
    *,
    limit=100,
    offset=0,
):

    return api_request(

        f"/observations/{visit_number}"

        f"?start_date={start_date}"

        f"&end_date={end_date}"

        f"&limit={limit}"

        f"&offset={offset}"
    )


# =========================================================
# Validate the API response
# =========================================================

def check_summary(
    record,
    *,
    status,
    available,
    missing,
    invalid,
    ambiguous=0,
):

    assert record["record_status"] == status

    assert record["summary"] == {

        "supported_parameters": 8,

        "available": available,

        "missing": missing,

        "invalid": invalid,

        "ambiguous": ambiguous,
    }, record["summary"]

    assert set(
        record["vital_signs"]
    ) == set(FIELDS)

    assert set(
        record["measurements"]
    ) == set(FIELDS)


def check_measurement(
    record,
    field,
    expected_value,
    expected_source,
    expected_status,
):

    assert record["vital_signs"][
        field
    ] == expected_value

    metadata = record[
        "measurements"
    ][field]

    assert metadata["status"] == (
        "available"
    )

    assert metadata[
        "measurement_source"
    ] == expected_source

    assert metadata[
        "result_status"
    ] == expected_status

    assert metadata[
        "confirmed_by_user"
    ] is (
        expected_status == "F"
    )

    assert metadata[
        "equipment_instance_id"
    ]

    assert metadata["sub_id"]

    assert metadata["observation_id"]

    assert metadata["candidate_count"] == 1


# =========================================================
# Main end-to-end test
# =========================================================

def main():

    run_id = uuid4().hex[:12].upper()

    mrn = f"STRICT-MRN-{run_id}"

    visit_number = f"STRICT-REG-{run_id}"

    bed_code = f"STRICT-BED-{run_id}"

    event_id = f"STRICT-ADT-{run_id}"

    # Use dynamically generated historical timestamps.
    # All measurements precede the test execution time.

    reference_time = datetime.now(
        WIB
    ).replace(microsecond=0)

    admitted_at = (
        reference_time
        - timedelta(hours=2)
    )

    times = [

        admitted_at
        + timedelta(minutes=30),

        admitted_at
        + timedelta(minutes=45),

        admitted_at
        + timedelta(minutes=60),

        admitted_at
        + timedelta(minutes=75),
    ]

    start_date = admitted_at.date().isoformat()

    end_date = reference_time.date().isoformat()

    print("=" * 60)

    print("CIS STRICT RETRIEVAL E2E")

    print("=" * 60)

    print(f"Run ID: {run_id}")

    print(f"MRN: {mrn}")

    print(f"Visit: {visit_number}")

    print(f"Bed: {bed_code}")

    print(f"Admission: {admitted_at}")

    print()

    # -----------------------------------------------------
    # Admission
    # -----------------------------------------------------

    admission = create_admission(
        event_id,
        mrn,
        visit_number,
        bed_code,
        admitted_at,
    )

    assert admission["status"] == (
        "accepted"
    )

    assert admission["persisted"] is True

    assert admission[
        "delivery_status"
    ] == "pending"

    print("[PASS] Synthetic admission accepted")

    # -----------------------------------------------------
    # Before any observations exist
    # -----------------------------------------------------

    api_request(

        f"/observations/{visit_number}/latest",

        expected_status=404,
    )

    empty_history = history(

        visit_number,

        start_date,

        end_date,
    )

    assert empty_history["records"] == []

    print("[PASS] Empty observation retrieval")

    # -----------------------------------------------------
    # E2E-01: Complete confirmed ICU record
    # -----------------------------------------------------

    control_id = f"STRICT-ORU-{run_id}-01"

    message = create_oru(

        control_id,

        times[0],

        mrn,

        visit_number,

        bed_code,

        profile="icu",

        result_status="F",
    )

    transmit_oru(message, control_id)

    record_1 = latest(visit_number)

    check_summary(

        record_1,

        status="complete",

        available=8,

        missing=0,

        invalid=0,
    )

    check_measurement(

        record_1,

        "heart_rate",

        80,

        "ECG_HEART_RATE",

        "F",
    )

    check_measurement(

        record_1,

        "respiratory_rate",

        18,

        "THORACIC_RESPIRATION",

        "F",
    )

    assert record_1["measurements"][
        "respiratory_rate"
    ]["observation_code"] == "151578"

    assert record_1["location_status"] == (
        "resolved"
    )

    assert record_1["location"][
        "bed_code"
    ] == bed_code

    expected_values = {

        "heart_rate": 80,

        "spo2": 98,

        "respiratory_rate": 18,

        "systolic_bp": 120,

        "diastolic_bp": 78,

        "mean_arterial_pressure": 92,

        "temperature": 36.8,

        "cvp": 8,
    }

    assert record_1[
        "vital_signs"
    ] == expected_values

    print("[PASS] E2E-01: Complete record")

    # -----------------------------------------------------
    # E2E-02: Partial unconfirmed record
    # -----------------------------------------------------

    control_id = f"STRICT-ORU-{run_id}-02"

    message = create_oru(

        control_id,

        times[1],

        mrn,

        visit_number,

        bed_code,

        profile="basic",

        result_status="R",

        measurement_values={

            "heart_rate": "84",

            "spo2": "99",

            "respiratory_rate": "20",
        },
    )

    transmit_oru(message, control_id)

    record_2 = latest(visit_number)

    check_summary(

        record_2,

        status="partial",

        available=3,

        missing=5,

        invalid=0,
    )

    check_measurement(

        record_2,

        "heart_rate",

        84,

        "ECG_HEART_RATE",

        "R",
    )

    for field in FIELDS[3:]:

        assert record_2[
            "vital_signs"
        ][field] is None

    print("[PASS] E2E-02: Partial record")

    # -----------------------------------------------------
    # E2E-03: Invalid observations
    # -----------------------------------------------------

    control_id = f"STRICT-ORU-{run_id}-03"

    message = create_oru(

        control_id,

        times[2],

        mrn,

        visit_number,

        bed_code,

        profile="icu",

        result_status="X",
    )

    transmit_oru(message, control_id)

    record_3 = latest(visit_number)

    check_summary(

        record_3,

        status="unavailable",

        available=0,

        missing=0,

        invalid=8,
    )

    for field in FIELDS:

        assert record_3[
            "vital_signs"
        ][field] is None

        assert record_3[
            "measurements"
        ][field]["status"] == "invalid"

    print("[PASS] E2E-03: Invalid record")

    print("       No fallback to earlier measurements")

    # -----------------------------------------------------
    # E2E-04: Return to valid ICU measurements
    # -----------------------------------------------------

    control_id = f"STRICT-ORU-{run_id}-04"

    final_message = create_oru(

        control_id,

        times[3],

        mrn,

        visit_number,

        bed_code,

        profile="icu",

        result_status="R",

        measurement_values={

            "heart_rate": "88",

            "spo2": "99",

            "respiratory_rate": "22",

            "systolic_bp": "124",

            "diastolic_bp": "82",

            "mean_arterial_pressure": "96",

            "temperature": "37.1",

            "cvp": "9",
        },
    )

    transmit_oru(
        final_message,
        control_id,
    )

    record_4 = latest(visit_number)

    check_summary(

        record_4,

        status="complete",

        available=8,

        missing=0,

        invalid=0,
    )

    assert record_4["vital_signs"] == {

        "heart_rate": 88,

        "spo2": 99,

        "respiratory_rate": 22,

        "systolic_bp": 124,

        "diastolic_bp": 82,

        "mean_arterial_pressure": 96,

        "temperature": 37.1,

        "cvp": 9,
    }

    print("[PASS] E2E-04: Valid record restored")

    # -----------------------------------------------------
    # E2E-05: Exact duplicate replay
    # -----------------------------------------------------

    # Reuse the exact original message string.
    # Do not rebuild it because MSH-7 may change.

    transmit_oru(
        final_message,
        control_id,
    )

    duplicate_result = latest(
        visit_number
    )

    assert duplicate_result[
        "observation_group_id"
    ] == record_4[
        "observation_group_id"
    ]

    print("[PASS] E2E-05: Duplicate replay")

    # -----------------------------------------------------
    # E2E-06: Historical retrieval
    # -----------------------------------------------------

    historical = history(

        visit_number,

        start_date,

        end_date,
    )

    records = historical["records"]

    assert len(records) == 4

    assert [

        record["record_status"]

        for record in records

    ] == [

        "complete",

        "partial",

        "unavailable",

        "complete",
    ]

    assert [

        record["vital_signs"]["heart_rate"]

        for record in records

    ] == [
        80,
        84,
        None,
        88,
    ]

    assert [

        record["observation_group_id"]

        for record in records

    ] == [

        record_1["observation_group_id"],

        record_2["observation_group_id"],

        record_3["observation_group_id"],

        record_4["observation_group_id"],
    ]

    assert historical[
        "pagination"
    ]["returned"] == 4

    assert historical[
        "pagination"
    ]["has_more"] is False

    print("[PASS] E2E-06: Historical retrieval")

    # -----------------------------------------------------
    # Additional pagination verification
    # -----------------------------------------------------

    page_1 = history(

        visit_number,

        start_date,

        end_date,

        limit=2,
    )

    assert len(page_1["records"]) == 2

    assert page_1[
        "pagination"
    ]["has_more"] is True

    assert page_1[
        "pagination"
    ]["next_offset"] == 2

    page_2 = history(

        visit_number,

        start_date,

        end_date,

        limit=2,

        offset=2,
    )

    assert len(page_2["records"]) == 2

    assert page_2[
        "pagination"
    ]["has_more"] is False

    assert (

        page_1["records"]

        + page_2["records"]

    ) == records

    print("[PASS] Historical pagination")

    # -----------------------------------------------------
    # Authentication verification
    # -----------------------------------------------------

    api_request(

        f"/observations/{visit_number}/latest",

        authenticated=False,

        expected_status=401,
    )

    print("[PASS] API authentication")

    # -----------------------------------------------------
    # Final report
    # -----------------------------------------------------

    print()

    print("=" * 60)

    print("ALL STRICT RETRIEVAL E2E CHECKS PASSED")

    print("=" * 60)

    print(f"MRN: {mrn}")

    print(f"Visit number: {visit_number}")

    print(f"Run ID: {run_id}")

    print("Expected observation groups: 4")

    print("Expected individual observations: 27")

    print("Expected ADT events: 1")

    print("Expected pending outbox entries: 1")


if __name__ == "__main__":

    main()
