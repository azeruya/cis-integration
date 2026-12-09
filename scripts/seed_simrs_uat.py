import json
import os

from urllib.request import Request, urlopen


BASE_URL = "http://127.0.0.1:8001/api/v1"

FACILITY_CODE = "1371010"

ADMISSION_TIME = "2026-12-08T07:00:00+07:00"


def build_admission(index):

    suffix = f"{index:03d}"

    return {
        "event_id": f"UAT-ICU-ADT-{suffix}",

        "event_type": "ADMISSION",

        "occurred_at": ADMISSION_TIME,

        "source_system": "SIMRS",

        "facility_code": FACILITY_CODE,

        "data": {
            "patient": {
                "mrn": f"UAT-ICU-MRN-{suffix}",

                "name": (
                    f"Synthetic UAT ICU Patient {suffix}"
                ),

                "dob": "2000-05-20",

                "sex": "M",
            },

            "admission": {
                "visit_number": (
                    f"UAT-ICU-REG-{suffix}"
                ),

                "admitted_at": ADMISSION_TIME,
            },

            "location": {
                "department_code": "ICU",

                "department_name": (
                    "Intensive Care Unit"
                ),

                "room_code": "UAT-ROOM01",

                "room_name": "Synthetic UAT Room",

                "bed_code": (
                    f"UAT-ICU-BED{index:02d}"
                ),

                "bed_name": (
                    f"Synthetic UAT Bed {index:02d}"
                ),
            },
        },
    }


def main():

    api_key = os.environ.get("UAT_KEY")

    if not api_key:

        raise RuntimeError(
            "UAT_KEY is not configured"
        )

    confirmation = input(
        "Confirm the API on port 8001 uses "
        "cis_db_simrs_uat_v2. Type SEED UAT: "
    )

    if confirmation != "SEED UAT":

        print("Cancelled")

        return

    for index in range(1, 4):

        payload = build_admission(index)

        request = Request(
            BASE_URL + "/adt/events",

            data=json.dumps(payload).encode("utf-8"),

            headers={
                "Content-Type": "application/json",

                "X-API-Key": api_key,
            },

            method="POST",
        )

        with urlopen(
            request,
            timeout=10,
        ) as response:

            result = json.loads(
                response.read()
            )

            if response.status not in (200, 202):

                raise RuntimeError(
                    "Unexpected admission response"
                )

            print(
                "Visit:",
                payload["data"]["admission"][
                    "visit_number"
                ],
                "| HTTP:",
                response.status,
                "| status:",
                result.get("status"),
                "| delivery:",
                result.get("delivery_status"),
            )

    print("Synthetic UAT admissions submitted")


if __name__ == "__main__":

    main()