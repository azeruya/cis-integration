
import asyncio

from datetime import datetime, timedelta
from uuid import uuid4

from scripts.verify_strict_retrieval import (
    api_request,
    latest,
    history,
    check_summary,
    WIB,
    FIELDS,
)

from scripts.replay_mindray_fixture import (
    prepare_replay_message,
    replay_message,
)


# =========================================================
# Fixture acceptance expectations
# =========================================================

SCENARIOS = (

    {
        "fixture": "continuous_single_probe",

        "status": "partial",

        "available": {
            "temperature": 37.0,
        },

        "invalid": (),

        "ambiguous": (),

        "sources": {
            "temperature": "TEMPERATURE_PROBE_1",
        },
    },

    {
        "fixture": "continuous_dual_probe",

        "status": "unavailable",

        "available": {},

        "invalid": (),

        "ambiguous": ("temperature",),

        "sources": {},
    },

    {
        "fixture": "continuous_extended_metrics",

        "status": "partial",

        "available": {
            "spo2": 98,
            "respiratory_rate": 20,
        },

        "invalid": (),

        "ambiguous": (),

        "sources": {
            "spo2": "PULSE_OXIMETRY",
            "respiratory_rate": "THORACIC_RESPIRATION",
        },
    },

    {
        "fixture": "invalid_metric",

        "status": "unavailable",

        "available": {},

        "invalid": ("spo2",),

        "ambiguous": (),

        "sources": {},
    },

    {
        "fixture": "missing_equipment",

        "status": "unavailable",

        "available": {},

        "invalid": ("spo2",),

        "ambiguous": (),

        "sources": {},
    },

    {
        "fixture": "multiple_equipment",

        "status": "partial",

        "available": {
            "spo2": 98,
            "respiratory_rate": 20,
        },

        "invalid": ("temperature",),

        "ambiguous": (),

        "sources": {
            "spo2": "PULSE_OXIMETRY",
            "respiratory_rate": "THORACIC_RESPIRATION",
        },
    },

    {
        "fixture": "missing_second_equipment",

        "status": "partial",

        "available": {
            "spo2": 98,
        },

        "invalid": ("temperature",),

        "ambiguous": (),

        "sources": {
            "spo2": "PULSE_OXIMETRY",
        },
    },

    {
        "fixture": "conflicting_equipment",

        "status": "unavailable",

        "available": {},

        "invalid": (
            "spo2",
            "respiratory_rate",
        ),

        "ambiguous": (),

        "sources": {},
    },

    {
        "fixture": "competing_sources",

        "status": "partial",

        "available": {
            "heart_rate": 80,
            "systolic_bp": 120,
            "diastolic_bp": 80,
            "mean_arterial_pressure": 93,
        },

        "invalid": (),

        "ambiguous": (),

        "sources": {
            "heart_rate": "ECG_HEART_RATE",
            "systolic_bp": "NIBP_INDIVIDUAL",
            "diastolic_bp": "NIBP_INDIVIDUAL",
            "mean_arterial_pressure": "NIBP_INDIVIDUAL",
        },
    },
)


# =========================================================
# Synthetic admission
# =========================================================

def create_fixture_admission(
    run_id,
    mrn,
    visit_number,
    bed_code,
    admitted_at,
):

    timestamp = admitted_at.isoformat()

    payload = {
        "event_id": f"FIXTURE-ADT-{run_id}",

        "event_type": "ADMISSION",

        "occurred_at": timestamp,

        "source_system": "SIMRS",

        "facility_code": "HOSPITAL01",

        "data": {
            "patient": {
                "mrn": mrn,
                "name": "Synthetic Fixture",
                "dob": "2000-05-20",
                "sex": "M",
            },

            "admission": {
                "visit_number": visit_number,
                "admitted_at": timestamp,
            },

            "location": {
                "department_code": "ICU",
                "department_name": "Intensive Care Unit",
                "room_code": "FIXTURE-ROOM",
                "room_name": "Synthetic Fixture Room",
                "bed_code": bed_code,
                "bed_name": "Synthetic Fixture Bed",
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
# Verify clinical interpretation
# =========================================================

def verify_scenario(
    record,
    scenario,
    visit_number,
    bed_code,
):

    available = scenario["available"]

    invalid = scenario["invalid"]

    ambiguous = scenario["ambiguous"]

    expected_missing = (
        len(FIELDS)
        - len(available)
        - len(invalid)
        - len(ambiguous)
    )

    check_summary(
        record,

        status=scenario["status"],

        available=len(available),

        missing=expected_missing,

        invalid=len(invalid),

        ambiguous=len(ambiguous),
    )

    assert record["visit_number"] == visit_number

    assert record["location_status"] == "resolved"

    assert record["location"]["bed_code"] == bed_code

    assert record["location"]["room_code"] == (
        "FIXTURE-ROOM"
    )

    for field in FIELDS:

        value = record["vital_signs"][field]

        metadata = record["measurements"][field]

        if field in available:

            assert value == available[field], (
                f"{field}: unexpected value {value}"
            )

            assert metadata["status"] == "available"

            assert metadata["candidate_count"] == 1

            assert metadata["result_status"] == "R"

            assert metadata["confirmed_by_user"] is False

            assert metadata["equipment_instance_id"] == (
                "661000049B000205"
            )

            assert metadata["observation_id"] is not None

            assert metadata["measurement_source"] == (
                scenario["sources"][field]
            )

        else:

            assert value is None, (
                f"{field}: unexpected available value"
            )

            assert metadata["observation_id"] is None

            if field in invalid:

                assert metadata["status"] == "invalid"

                assert metadata["candidate_count"] == 1

            elif field in ambiguous:

                assert metadata["status"] == "ambiguous"

                assert metadata["candidate_count"] == 2

            else:

                assert metadata["status"] == "missing"

                assert metadata["candidate_count"] == 0


# =========================================================
# Main acceptance workflow
# =========================================================

def main():

    run_id = uuid4().hex[:12].upper()

    mrn = f"FIXTURE-MRN-{run_id}"

    visit_number = f"FIXTURE-REG-{run_id}"

    bed_code = f"FIXTURE-BED-{run_id}"

    now = datetime.now(WIB).replace(microsecond=0)

    admitted_at = now - timedelta(hours=2)

    start_date = admitted_at.date().isoformat()

    end_date = now.date().isoformat()

    print("=" * 60)
    print("MINDRAY FIXTURE ACCEPTANCE")
    print("=" * 60)

    print(f"Run ID: {run_id}")
    print(f"MRN: {mrn}")
    print(f"Visit: {visit_number}")
    print(f"Bed: {bed_code}")
    print()

    # -----------------------------------------------------
    # Create the synthetic admission
    # -----------------------------------------------------

    admission = create_fixture_admission(
        run_id,
        mrn,
        visit_number,
        bed_code,
        admitted_at,
    )

    assert admission["status"] == "accepted"

    assert admission["persisted"] is True

    assert admission["delivery_status"] == "pending"

    print("[PASS] Synthetic admission accepted")

    # -----------------------------------------------------
    # Verify initial empty retrieval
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

    print("[PASS] Initial empty retrieval")

    # -----------------------------------------------------
    # Replay all nine fixtures
    # -----------------------------------------------------

    expected_records = []

    final_payload = None

    final_control_id = None

    for index, scenario in enumerate(
        SCENARIOS,
        start=1,
    ):

        fixture = scenario["fixture"]

        observed_at = (
            admitted_at
            + timedelta(minutes=index * 5)
        )

        requested_control_id = (
            f"FIXTURE-ORU-{run_id}-{index:02d}"
        )

        payload, control_id = prepare_replay_message(
            fixture,

            mrn=mrn,

            visit_number=visit_number,

            bed_code=bed_code,

            observed_at=observed_at.strftime(
                "%Y%m%d%H%M%S%z"
            ),

            control_id=requested_control_id,
        )

        asyncio.run(
            replay_message(payload, control_id)
        )

        record = latest(visit_number)

        try:

            verify_scenario(
                record,
                scenario,
                visit_number,
                bed_code,
            )

            actual_time = datetime.fromisoformat(
                record["observed_at"].replace(
                    "Z", "+00:00"
                )
            )

            assert actual_time == observed_at, (
                "Latest response does not belong "
                "to the newly transmitted fixture"
            )

        except AssertionError:

            print()
            print(f"[FAIL] Fixture: {fixture}")
            print(f"Actual record: {record}")

            raise

        expected_records.append(record)

        final_payload = payload

        final_control_id = control_id

        print(
            f"[PASS] {index:02d} "
            f"{fixture}: {record['record_status']}"
        )

    # -----------------------------------------------------
    # Exact duplicate replay
    # -----------------------------------------------------

    asyncio.run(
        replay_message(
            final_payload,
            final_control_id,
        )
    )

    duplicate_result = latest(visit_number)

    assert duplicate_result == expected_records[-1]

    print("[PASS] Duplicate fixture replay")

    # -----------------------------------------------------
    # Historical retrieval
    # -----------------------------------------------------

    historical = history(
        visit_number,
        start_date,
        end_date,
    )

    records = historical["records"]

    assert len(records) == len(SCENARIOS)

    assert records == expected_records

    assert historical["pagination"]["returned"] == 9

    assert historical["pagination"]["has_more"] is False

    print("[PASS] All nine historical records")

    # -----------------------------------------------------
    # Pagination
    # -----------------------------------------------------

    retrieved_records = []

    for offset in (0, 3, 6):

        page = history(
            visit_number,
            start_date,
            end_date,
            limit=3,
            offset=offset,
        )

        assert len(page["records"]) == 3

        retrieved_records.extend(page["records"])

        assert page["pagination"]["has_more"] is (
            offset < 6
        )

    assert retrieved_records == expected_records

    print("[PASS] Historical pagination")

    # -----------------------------------------------------
    # Final acceptance report
    # -----------------------------------------------------

    print()
    print("=" * 60)
    print("ALL MINDRAY FIXTURE ACCEPTANCE CHECKS PASSED")
    print("=" * 60)

    print(f"Visit number: {visit_number}")
    print(f"Run ID: {run_id}")
    print("Expected observation groups: 9")
    print("Expected OBX records: 49")
    print("Expected pending outbound ADT: 1")


if __name__ == "__main__":

    main()
