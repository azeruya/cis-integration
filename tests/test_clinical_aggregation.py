
from decimal import Decimal

import pytest

from app.observations.clinical_aggregation import (
    aggregate_clinical_group,
    CLINICAL_FIELDS,
)

from tests.test_clinical_eligibility import (
    make_eligible_record,
    ADMITTED_AT,
    DISCHARGED_AT,
    AS_OF,
)


# =========================================================
# Synthetic observation helpers
# =========================================================

def make_measurement(
    code,
    text,
    channel_path,
    value,
    unit_code,
    unit_text,
    **overrides,
):

    system, virtual_device, channel = (
        channel_path.split(".")
    )

    record = make_eligible_record(

        observation_code=code,

        observation_text=text,

        sub_id=f"{channel_path}.{code}",

        containment_system_id=system,

        containment_virtual_device_id=(
            virtual_device
        ),

        containment_channel_id=channel,

        containment_metric_id=code,

        containment_extension_id=None,

        value_raw=value,

        value_numeric=Decimal(value),

        value_decoded={
            "number": value,
        },

        units_code=unit_code,

        units_text=unit_text,
    )

    record.update(overrides)

    return record


def make_temperature(
    channel,
    value,
    **overrides,
):

    return make_measurement(

        "150344",

        "MDC_TEMP",

        f"1.2.{channel}",

        value,

        "268192",

        "MDC_DIM_DEGC",

        **overrides,
    )


def make_nibp(
    channel,
    value,
    **overrides,
):

    return make_measurement(

        "150021",

        "MDC_PRESS_BLD_NONINV_SYS",

        f"1.1.{channel}",

        value,

        "266016",

        "MDC_DIM_MMHG",

        **overrides,
    )


def aggregate(observations, **overrides):

    arguments = {

        "service_identifier": "182777000",

        "service_coding_system": "SCT",

        "admitted_at": ADMITTED_AT,

        "discharged_at": DISCHARGED_AT,

        "as_of": AS_OF,
    }

    arguments.update(overrides)

    return aggregate_clinical_group(
        observations,
        **arguments,
    )


# =========================================================
# Basic aggregation
# =========================================================

def test_empty_group():

    result = aggregate([])

    assert result["record_status"] == (
        "unavailable"
    )

    assert len(result["vital_signs"]) == 8

    assert all(
        value is None

        for value
        in result["vital_signs"].values()
    )

    assert result["summary"] == {

        "supported_parameters": 8,

        "available_parameters": 0,

        "missing_parameters": 8,

        "invalid_parameters": 0,

        "ambiguous_parameters": 0,
    }


def test_single_eligible_heart_rate():

    result = aggregate([
        make_eligible_record(),
    ])

    measurement = result[
        "measurements"
    ]["heart_rate"]

    assert measurement.status == "available"

    assert measurement.candidate_count == 1

    assert measurement.value == Decimal("80")

    assert result["record_status"] == "partial"


# =========================================================
# Source-aware heart rate aggregation
# =========================================================

def test_ecg_hr_selected_over_nibp_hr():

    ecg_hr = make_eligible_record()

    nibp_hr = make_measurement(

        "147842",

        "MDC_ECG_HEART_RATE",

        "1.1.9",

        "82",

        "264864",

        "MDC_DIM_BEAT_PER_MIN",
    )

    result = aggregate([
        ecg_hr,
        nibp_hr,
    ])

    measurement = result[
        "measurements"
    ]["heart_rate"]

    assert measurement.status == "available"

    assert measurement.candidate_count == 1

    assert measurement.value == Decimal("80")


def test_nibp_hr_alone_is_not_ecg_hr():

    nibp_hr = make_measurement(

        "147842",

        "MDC_ECG_HEART_RATE",

        "1.1.9",

        "82",

        "264864",

        "MDC_DIM_BEAT_PER_MIN",
    )

    result = aggregate([
        nibp_hr,
    ])

    measurement = result[
        "measurements"
    ]["heart_rate"]

    assert measurement.status == "missing"

    assert measurement.candidate_count == 0


# =========================================================
# Individual versus averaged NIBP
# =========================================================

def test_individual_nibp_selected():

    result = aggregate([

        make_nibp("9", "120"),

        make_nibp("14", "125"),

        make_nibp("15", "130"),
    ])

    measurement = result[
        "measurements"
    ]["systolic_bp"]

    assert measurement.status == "available"

    assert measurement.candidate_count == 1

    assert measurement.value == Decimal("120")


def test_average_nibp_alone_is_not_individual():

    result = aggregate([
        make_nibp("14", "125"),
    ])

    measurement = result[
        "measurements"
    ]["systolic_bp"]

    assert measurement.status == "missing"


# =========================================================
# Competing temperature measurements
# =========================================================

def test_multiple_temperature_probes():

    result = aggregate([

        make_temperature("1", "36.8"),

        make_temperature("2", "37.2"),
    ])

    measurement = result[
        "measurements"
    ]["temperature"]

    assert measurement.status == "ambiguous"

    assert measurement.candidate_count == 2

    assert measurement.value is None


def test_probe_and_spot_temperature():

    result = aggregate([

        make_temperature("1", "36.8"),

        make_temperature("5", "37.2"),
    ])

    measurement = result[
        "measurements"
    ]["temperature"]

    assert measurement.status == "ambiguous"

    assert measurement.value is None


def test_same_temperature_values_still_ambiguous():

    result = aggregate([

        make_temperature("1", "37"),

        make_temperature("2", "37"),
    ])

    measurement = result[
        "measurements"
    ]["temperature"]

    assert measurement.status == "ambiguous"


def test_invalid_temperature_competes_with_valid():

    result = aggregate([

        make_temperature("1", "36.8"),

        make_temperature(
            "2",
            "37.2",
            result_status="X",
        ),
    ])

    measurement = result[
        "measurements"
    ]["temperature"]

    assert measurement.status == "ambiguous"

    assert measurement.candidate_count == 2

    assert measurement.value is None


# =========================================================
# Invalid measurements
# =========================================================

@pytest.mark.parametrize(
    "overrides,expected_reason",
    [
        (
            {"result_status": "X"},
            "invalid_result_status",
        ),

        (
            {"abnormal_flags": "DEMO"},
            "demonstration_data",
        ),

        (
            {"equipment_resolution_status": "conflict"},
            "unresolved_equipment",
        ),

        (
            {"value_decode_status": "invalid"},
            "value_not_decoded",
        ),

        (
            {"units_coding_system": None},
            "clinical_mapping_failed",
        ),
    ],
)
def test_single_invalid_measurement(
    overrides,
    expected_reason,
):

    result = aggregate([

        make_eligible_record(
            **overrides
        ),

    ])

    measurement = result[
        "measurements"
    ]["heart_rate"]

    assert measurement.status == "invalid"

    assert measurement.reason == expected_reason

    assert measurement.candidate_count == 1

    assert measurement.value is None


def test_multiple_competing_hr_values():

    result = aggregate([

        make_eligible_record(),

        make_eligible_record(),
    ])

    measurement = result[
        "measurements"
    ]["heart_rate"]

    assert measurement.status == "ambiguous"

    assert measurement.candidate_count == 2


# =========================================================
# Unknown measurement sources
# =========================================================

def test_unknown_same_code_source_is_invalid():

    record = make_eligible_record(

        sub_id="1.99.1.147842",
    )

    result = aggregate([
        record,
    ])

    measurement = result[
        "measurements"
    ]["heart_rate"]

    assert measurement.status == "invalid"

    assert measurement.reason == (
        "unresolved_measurement_source"
    )


def test_unknown_source_competes_with_valid():

    result = aggregate([

        make_eligible_record(),

        make_eligible_record(
            sub_id="1.99.1.147842",
        ),
    ])

    measurement = result[
        "measurements"
    ]["heart_rate"]

    assert measurement.status == "ambiguous"

    assert measurement.candidate_count == 2

    assert measurement.value is None


# =========================================================
# Structural versus invalid clinical observations
# =========================================================

def test_structural_obx_does_not_count():

    structural_record = {

        "coding_system": "MDC",

        "observation_code": "69965",

        "sub_id": "1.0.0.0",

        "result_status": "X",

        "value_type": None,

        "value_raw": None,
    }

    result = aggregate([

        structural_record,

        make_eligible_record(),
    ])

    measurement = result[
        "measurements"
    ]["heart_rate"]

    assert measurement.status == "available"

    assert measurement.candidate_count == 1


def test_empty_invalid_clinical_obx_is_not_structural():

    record = make_eligible_record(

        result_status="X",

        value_type=None,

        value_raw=None,

        value_numeric=None,

        value_decode_status="invalid",

        value_decoded=None,
    )

    result = aggregate([
        record,
    ])

    measurement = result[
        "measurements"
    ]["heart_rate"]

    assert measurement.status == "invalid"

    assert measurement.candidate_count == 1

    assert measurement.reason == (
        "invalid_result_status"
    )


# =========================================================
# Group classification
# =========================================================

def test_waveform_group_cannot_be_aggregated():

    with pytest.raises(
        ValueError,
        match="Ineligible observation group",
    ):

        aggregate(

            [make_eligible_record()],

            service_identifier="100001",

            service_coding_system="99MNDRY",
        )


# =========================================================
# Group summary
# =========================================================

def test_mixed_measurement_statuses():

    result = aggregate([

        make_eligible_record(),

        make_nibp(
            "9",
            "120",
            result_status="X",
        ),

        make_temperature("1", "36.8"),

        make_temperature("2", "37.2"),
    ])

    assert result["record_status"] == "partial"

    assert result["summary"] == {

        "supported_parameters": 8,

        "available_parameters": 1,

        "missing_parameters": 5,

        "invalid_parameters": 1,

        "ambiguous_parameters": 1,
    }


def test_all_eight_fields_present():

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

    result = aggregate(observations)

    assert result["record_status"] == "complete"

    assert result["summary"][
        "available_parameters"
    ] == 8

    assert set(
        result["vital_signs"]
    ) == set(CLINICAL_FIELDS)

    assert result["vital_signs"][
        "respiratory_rate"
    ] == Decimal("20")

    assert result["vital_signs"][
        "temperature"
    ] == Decimal("37")


def test_original_records_not_modified():

    observations = [
        make_eligible_record(),
    ]

    original = [
        record.copy()
        for record in observations
    ]

    aggregate(observations)

    assert observations == original
