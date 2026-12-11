
from copy import deepcopy
from datetime import timedelta
from decimal import Decimal
from uuid import uuid4

import pytest

from app.services.observation_service import (
    aggregate_strict_observation_group,
)

from app.api.schemas.observations import (
    ObservationRecord,
)

from tests.test_clinical_eligibility import (
    make_eligible_record,
    ADMITTED_AT,
    OBSERVED_AT,
    DISCHARGED_AT,
    AS_OF,
)

from tests.test_clinical_aggregation import (
    make_measurement,
    make_temperature,
    make_nibp,
)


# =========================================================
# Synthetic repository group
# =========================================================

def make_group(
    observations=None,
    **overrides,
):

    if observations is None:

        observations = [
            make_eligible_record(),
        ]

    location_id = uuid4()

    prepared_observations = []

    for index, observation in enumerate(
        observations,
        start=1,
    ):

        record = {

            "observation_id": index,

            "resolved_admission_location_id":
                location_id,
        }

        record.update(observation)

        prepared_observations.append(record)

    group = {

        "observation_group_id": uuid4(),

        "visit_number": "SYNTHETIC-VISIT-001",

        "group_observed_at": OBSERVED_AT,

        "message_received_at": (
            OBSERVED_AT + timedelta(seconds=2)
        ),

        "service_identifier": "182777000",

        "service_text": "monitoring of patient",

        "service_coding_system": "SCT",

        "admitted_at": ADMITTED_AT,

        "discharged_at": DISCHARGED_AT,

        "location": {

            "admission_location_id":
                location_id,

            "facility_code": "HOSPITAL01",

            "department_code": "ICU",

            "department_name":
                "Intensive Care Unit",

            "room_code": "ROOM01",

            "room_name": "Synthetic Room",

            "bed_code": "BED01",

            "bed_name": "Synthetic Bed",
        },

        "observations": prepared_observations,
    }

    group.update(overrides)

    return group


def aggregate(group):

    return aggregate_strict_observation_group(
        group,
        as_of=AS_OF,
    )


# =========================================================
# Basic response compatibility
# =========================================================

def test_strict_response_matches_api_schema():

    result = aggregate(
        make_group()
    )

    validated = ObservationRecord.model_validate(
        result
    )

    assert validated.record_status == (
        "partial"
    )

    assert validated.vital_signs.heart_rate == (
        Decimal("80")
    )

    assert validated.summary.available == 1

    assert validated.summary.missing == 7


def test_numeric_values_serialize_as_json_numbers():

    result = aggregate(
        make_group()
    )

    validated = ObservationRecord.model_validate(
        result
    )

    payload = validated.model_dump(
        mode="json"
    )

    assert payload["vital_signs"][
        "heart_rate"
    ] == 80.0

    assert isinstance(
        payload["vital_signs"]["heart_rate"],
        float,
    )


def test_expected_top_level_response_fields():

    result = aggregate(
        make_group()
    )

    assert set(result) == {

        "observation_group_id",

        "visit_number",

        "observed_at",

        "received_at",

        "record_status",

        "location",

        "location_status",

        "vital_signs",

        "units",

        "measurements",

        "summary",
    }


def test_summary_uses_public_api_keys():

    result = aggregate(
        make_group()
    )

    assert result["summary"] == {

        "supported_parameters": 8,

        "available": 1,

        "missing": 7,

        "invalid": 0,

        "ambiguous": 0,
    }


# =========================================================
# Measurement provenance
# =========================================================

@pytest.mark.parametrize(
    "status,confirmed",
    [
        ("F", True),
        ("R", False),
    ],
)
def test_available_measurement_metadata(
    status,
    confirmed,
):

    group = make_group([

        make_eligible_record(
            result_status=status
        ),

    ])

    result = aggregate(group)

    metadata = result[
        "measurements"
    ]["heart_rate"]

    assert metadata["status"] == "available"

    assert metadata[
        "measurement_source"
    ] == "ECG_HEART_RATE"

    assert metadata[
        "observation_code"
    ] == "147842"

    assert metadata["coding_system"] == "MDC"

    assert metadata["candidate_count"] == 1

    assert metadata["observation_id"] == 1

    assert metadata[
        "observed_at"
    ] == OBSERVED_AT

    assert metadata[
        "equipment_instance_id"
    ] == "661000049B000205"

    assert metadata[
        "sub_id"
    ] == "1.7.4.147842"

    assert metadata[
        "resolved_admission_location_id"
    ] == str(
        group["location"][
            "admission_location_id"
        ]
    )

    assert metadata[
        "result_status"
    ] == status

    assert metadata[
        "confirmed_by_user"
    ] is confirmed


def test_missing_measurement_metadata():

    result = aggregate(
        make_group()
    )

    metadata = result[
        "measurements"
    ]["spo2"]

    assert metadata["status"] == "missing"

    assert metadata["candidate_count"] == 0

    assert metadata["observation_id"] is None

    assert metadata["observed_at"] is None

    assert metadata[
        "equipment_instance_id"
    ] is None

    assert metadata[
        "confirmed_by_user"
    ] is None


def test_invalid_measurement_has_no_selected_provenance():

    result = aggregate(

        make_group([

            make_eligible_record(
                result_status="X"
            ),

        ])
    )

    metadata = result[
        "measurements"
    ]["heart_rate"]

    assert metadata["status"] == "invalid"

    assert metadata["candidate_count"] == 1

    assert metadata["observation_id"] is None

    assert metadata["observed_at"] is None

    assert metadata["result_status"] is None

    assert result[
        "vital_signs"
    ]["heart_rate"] is None

    ObservationRecord.model_validate(result)


# =========================================================
# Source-aware aggregation
# =========================================================

def test_ecg_hr_selected_over_nibp_hr():

    nibp_hr = make_measurement(

        "147842",

        "MDC_ECG_HEART_RATE",

        "1.1.9",

        "82",

        "264864",

        "MDC_DIM_BEAT_PER_MIN",
    )

    result = aggregate(

        make_group([

            make_eligible_record(),

            nibp_hr,
        ])
    )

    assert result[
        "vital_signs"
    ]["heart_rate"] == Decimal("80")

    metadata = result[
        "measurements"
    ]["heart_rate"]

    assert metadata["candidate_count"] == 1

    assert metadata[
        "measurement_source"
    ] == "ECG_HEART_RATE"


def test_competing_temperature_probes():

    result = aggregate(

        make_group([

            make_temperature("1", "36.8"),

            make_temperature("2", "37.2"),
        ])
    )

    metadata = result[
        "measurements"
    ]["temperature"]

    assert metadata["status"] == "ambiguous"

    assert metadata["candidate_count"] == 2

    assert metadata[
        "measurement_source"
    ] == "UNRESOLVED"

    assert metadata["observation_id"] is None

    assert result[
        "vital_signs"
    ]["temperature"] is None

    ObservationRecord.model_validate(result)


def test_selected_temperature_source_preserved():

    result = aggregate(

        make_group([

            make_temperature("2", "37.2"),

        ])
    )

    metadata = result[
        "measurements"
    ]["temperature"]

    assert metadata[
        "measurement_source"
    ] == "TEMPERATURE_PROBE_2"

    assert result[
        "vital_signs"
    ]["temperature"] == Decimal("37.2")


# =========================================================
# Unit normalization
# =========================================================

def test_fahrenheit_normalized_to_celsius():

    temperature = make_measurement(

        "150344",

        "MDC_TEMP",

        "1.2.1",

        "98.6",

        "266560",

        "MDC_DIM_FAHR",
    )

    result = aggregate(
        make_group([temperature])
    )

    assert result[
        "vital_signs"
    ]["temperature"] == Decimal("37")

    assert result[
        "units"
    ]["temperature"] == "Cel"

    assert result[
        "measurements"
    ]["temperature"]["unit"] == "Cel"

    assert temperature[
        "value_raw"
    ] == "98.6"

    ObservationRecord.model_validate(result)


# =========================================================
# Respiratory-rate mapping
# =========================================================

def test_updated_thoracic_rr_identifier():

    respiration = make_measurement(

        "151578",

        "MDC_TTHOR_RESP_RATE",

        "1.7.1",

        "20",

        "264928",

        "MDC_DIM_RESP_PER_MIN",
    )

    result = aggregate(
        make_group([respiration])
    )

    assert result[
        "vital_signs"
    ]["respiratory_rate"] == Decimal("20")

    metadata = result[
        "measurements"
    ]["respiratory_rate"]

    assert metadata[
        "observation_code"
    ] == "151578"

    assert metadata[
        "measurement_source"
    ] == "THORACIC_RESPIRATION"


# =========================================================
# Legacy records
# =========================================================

def test_legacy_undecoded_observation_is_invalid():

    record = make_eligible_record(

        value_decode_status=None,

        value_decoded=None,
    )

    result = aggregate(
        make_group([record])
    )

    assert result[
        "vital_signs"
    ]["heart_rate"] is None

    assert result[
        "measurements"
    ]["heart_rate"]["status"] == "invalid"

    assert result[
        "record_status"
    ] == "unavailable"


# =========================================================
# Location serialization
# =========================================================

def test_resolved_group_location():

    group = make_group()

    result = aggregate(group)

    assert result[
        "location_status"
    ] == "resolved"

    assert result[
        "location"
    ]["admission_location_id"] == str(
        group["location"][
            "admission_location_id"
        ]
    )


def test_unresolved_group_location():

    result = aggregate(

        make_group(

            [
                make_eligible_record(
                    resolved_admission_location_id=None
                ),
            ],

            location=None,
        )
    )

    assert result["location"] is None

    assert result[
        "location_status"
    ] == "unresolved"

    ObservationRecord.model_validate(result)


# =========================================================
# Availability summary
# =========================================================

def test_empty_group_is_unavailable():

    result = aggregate(
        make_group([])
    )

    assert result[
        "record_status"
    ] == "unavailable"

    assert result["summary"] == {

        "supported_parameters": 8,

        "available": 0,

        "missing": 8,

        "invalid": 0,

        "ambiguous": 0,
    }

    ObservationRecord.model_validate(result)


def test_complete_record_matches_api_schema():

    observations = [

        make_eligible_record(),

        make_measurement(
            "150456",
            "MDC_PULS_OXIM_SAT_O2",
            "1.3.1",
            "98",
            "262688",
            "MDC_DIM_PERCENT",
        ),

        make_measurement(
            "151578",
            "MDC_TTHOR_RESP_RATE",
            "1.7.1",
            "20",
            "264928",
            "MDC_DIM_RESP_PER_MIN",
        ),

        make_nibp("9", "120"),

        make_measurement(
            "150022",
            "MDC_PRESS_BLD_NONINV_DIA",
            "1.1.9",
            "80",
            "266016",
            "MDC_DIM_MMHG",
        ),

        make_measurement(
            "150023",
            "MDC_PRESS_BLD_NONINV_MEAN",
            "1.1.9",
            "93",
            "266016",
            "MDC_DIM_MMHG",
        ),

        make_temperature("1", "37"),

        make_measurement(
            "150087",
            "MDC_PRESS_BLD_VEN_CENT_MEAN",
            "1.1.1",
            "8",
            "266016",
            "MDC_DIM_MMHG",
        ),
    ]

    result = aggregate(
        make_group(observations)
    )

    validated = ObservationRecord.model_validate(
        result
    )

    assert validated.record_status == "complete"

    assert validated.summary.available == 8

    assert validated.summary.missing == 0

    assert validated.summary.invalid == 0

    assert validated.summary.ambiguous == 0


def test_original_group_is_not_modified():

    group = make_group()

    original = deepcopy(group)

    aggregate(group)

    assert group == original


def test_unsafe_numeric_does_not_break_response():

    raw_value = "1" + "0" * 309

    unsafe_hr = make_eligible_record(

        value_raw=raw_value,

        value_numeric=Decimal(raw_value),

        value_decoded={
            "number": raw_value,
        },
    )

    spo2 = make_measurement(

        "150456",

        "MDC_PULS_OXIM_SAT_O2",

        "1.3.1",

        "98",

        "262688",

        "MDC_DIM_PERCENT",
    )

    result = aggregate(
        make_group([
            unsafe_hr,
            spo2,
        ])
    )

    validated = ObservationRecord.model_validate(
        result
    )

    payload = validated.model_dump(
        mode="json"
    )

    assert payload["vital_signs"][
        "heart_rate"
    ] is None

    assert payload["measurements"][
        "heart_rate"
    ]["status"] == "invalid"

    assert payload["vital_signs"][
        "spo2"
    ] == 98.0

    assert payload["record_status"] == "partial"

    assert payload["summary"]["available"] == 1

    assert payload["summary"]["invalid"] == 1

