import json

from datetime import datetime
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zoneinfo import ZoneInfo


BASE_URL = "http://127.0.0.1:8002/api/v1"

API_KEY = "local-synthetic-test-key"

VISIT_NUMBER = "ICU-DEMO-REG-001"

TEST_DATE = "2026-12-08"

HOSPITAL_TIMEZONE = ZoneInfo("Asia/Jakarta")


EXPECTED_VALUES = {
    "heart_rate": 80,
    "spo2": 98,
    "respiratory_rate": 18,
    "systolic_bp": 120,
    "diastolic_bp": 78,
    "mean_arterial_pressure": 92,
    "temperature": 36.8,
    "cvp": 8,
}


EXPECTED_UNITS = {
    "heart_rate": "bpm",
    "spo2": "%",
    "respiratory_rate": "breaths/min",
    "systolic_bp": "mmHg",
    "diastolic_bp": "mmHg",
    "mean_arterial_pressure": "mmHg",
    "temperature": "Cel",
    "cvp": "mmHg",
}


def request_json(path, params=None, api_key=API_KEY):

    url = BASE_URL + path

    if params:
        url += "?" + urlencode(params)

    headers = {}

    if api_key is not None:
        headers["X-API-Key"] = api_key

    request = Request(
        url,
        headers=headers,
        method="GET",
    )

    try:

        with urlopen(request, timeout=10) as response:

            return (
                response.status,
                json.loads(response.read()),
                response.headers,
            )

    except HTTPError as exc:

        return (
            exc.code,
            json.loads(exc.read()),
            exc.headers,
        )


def local_timestamp(value):

    return datetime.fromisoformat(
        value.replace("Z", "+00:00")
    ).astimezone(HOSPITAL_TIMEZONE)


def verify_record(record):

    assert record["visit_number"] == VISIT_NUMBER

    assert record["record_status"] == "complete"

    assert record["location_status"] == "resolved"

    assert record["location"]["bed_code"] == (
        "DEMO-BED01"
    )

    assert record["location"]["bed_name"] == (
        "Synthetic ICU Bed 01"
    )

    assert record["location"]["room_name"] == (
        "Synthetic ICU Room"
    )

    assert record["vital_signs"] == EXPECTED_VALUES

    assert record["units"] == EXPECTED_UNITS

    assert record["summary"] == {
        "supported_parameters": 8,
        "available": 8,
        "missing": 0,
        "invalid": 0,
        "ambiguous": 0,
    }

    for field, value in record["vital_signs"].items():

        assert type(value) in (int, float)

        metadata = record["measurements"][field]

        assert metadata["status"] == "available"

        assert metadata["candidate_count"] == 1

        assert metadata["observed_at"] is not None

        assert metadata["unit"] == (
            EXPECTED_UNITS[field]
        )

        assert metadata[
            "resolved_admission_location_id"
        ] == record["location"][
            "admission_location_id"
        ]

        assert metadata["result_status"] in ("F", "R")

        assert metadata["confirmed_by_user"] is (
            metadata["result_status"] == "F"
        )


def main():

    latest_path = (
        f"/observations/{VISIT_NUMBER}/latest"
    )

    history_path = (
        f"/observations/{VISIT_NUMBER}"
    )

    history_params = {
        "start_date": TEST_DATE,
        "end_date": TEST_DATE,
    }

    # -----------------------------------------------------
    # 1. Latest complete observation
    # -----------------------------------------------------

    status, latest, headers = request_json(
        latest_path
    )

    assert status == 200

    assert headers["Cache-Control"] == "no-store"

    verify_record(latest)

    assert local_timestamp(
        latest["observed_at"]
    ).strftime("%H:%M") == "12:00"

    for metadata in latest["measurements"].values():

        assert metadata["result_status"] == "R"

        assert metadata["confirmed_by_user"] is False

    print("PASS: Latest complete ICU observation")

    # -----------------------------------------------------
    # 2. Historical records and ordering
    # -----------------------------------------------------

    status, history, headers = request_json(
        history_path,
        params=history_params,
    )

    assert status == 200

    assert headers["Cache-Control"] == "no-store"

    records = history["records"]

    assert len(records) == 5

    assert history["pagination"]["returned"] == 5

    times = [
        local_timestamp(
            record["observed_at"]
        ).strftime("%H:%M")

        for record in records
    ]

    assert times == [
        "09:00",
        "09:30",
        "10:00",
        "11:00",
        "12:00",
    ]

    assert records[-1] == latest

    for record in records:

        verify_record(record)

    print("PASS: Historical retrieval and delayed ordering")

    # -----------------------------------------------------
    # 3. Mindray F/R confirmation metadata
    # -----------------------------------------------------

    for record in records:

        time = local_timestamp(
            record["observed_at"]
        ).strftime("%H:%M")

        expected_status = (
            "F" if time == "11:00" else "R"
        )

        for metadata in record["measurements"].values():

            assert metadata["result_status"] == (
                expected_status
            )

            assert metadata["confirmed_by_user"] is (
                expected_status == "F"
            )

    print("PASS: Mindray confirmation metadata")

    # -----------------------------------------------------
    # 4. Pagination
    # -----------------------------------------------------

    paginated = []

    offset = 0

    for page_index in range(3):

        status, page, _ = request_json(
            history_path,
            params={
                **history_params,
                "limit": 2,
                "offset": offset,
            },
        )

        assert status == 200

        pagination = page["pagination"]

        assert len(page["records"]) == (
            2 if page_index < 2 else 1
        )

        paginated.extend(page["records"])

        if page_index < 2:

            assert pagination["has_more"] is True

            offset = pagination["next_offset"]

            assert offset == (page_index + 1) * 2

        else:

            assert pagination["has_more"] is False

            assert pagination["next_offset"] is None

    assert paginated == records

    print("PASS: Pagination without missing or duplicate groups")

    # -----------------------------------------------------
    # 5. Authentication
    # -----------------------------------------------------

    for key in (None, "", "incorrect-test-key"):

        status, _, _ = request_json(
            latest_path,
            api_key=key,
        )

        assert status == 401

    print("PASS: API authentication")

    # -----------------------------------------------------
    # 6. Unknown visit
    # -----------------------------------------------------

    status, _, _ = request_json(
        "/observations/UNKNOWN-ICU-VISIT/latest"
    )

    assert status == 404

    print("PASS: Unknown visit rejected")

    # -----------------------------------------------------
    # 7. Empty date range
    # -----------------------------------------------------

    status, empty, _ = request_json(
        history_path,
        params={
            "start_date": "2026-12-07",
            "end_date": "2026-12-07",
        },
    )

    assert status == 200

    assert empty["records"] == []

    print("PASS: Empty historical result")

    # -----------------------------------------------------
    # 8. Invalid date range
    # -----------------------------------------------------

    status, _, _ = request_json(
        history_path,
        params={
            "start_date": "2026-12-09",
            "end_date": "2026-12-08",
        },
    )

    assert status == 422

    print("PASS: Invalid date range rejected")

    # -----------------------------------------------------
    # 9. Existing integrity-conflicted observation
    # -----------------------------------------------------

    status, body, _ = request_json(
        "/observations/E2E-REG-003/latest"
    )

    assert status == 404

    assert body["detail"] == (
        "No eligible observations found"
    )

    print("PASS: Integrity-conflicted observation excluded")

    print()
    print("All 9 ICU retrieval verification scenarios passed.")


if __name__ == "__main__":

    main()