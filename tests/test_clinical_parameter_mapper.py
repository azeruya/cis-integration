
from decimal import Decimal

import json

import pytest

from app.mapping.clinical_parameter_mapper import (
    map_clinical_numeric_value,
)


# =========================================================
# Synthetic observation record
# =========================================================

def make_record(**overrides):

    record = {

        "coding_system": "MDC",

        "observation_code": "147842",

        "observation_text": "MDC_ECG_HEART_RATE",

        "sub_id": "1.7.4.147842",

        "value_type": "NM",

        "value_raw": "80",

        "value_numeric": Decimal("80"),

        "value_decode_status": "decoded",

        "value_decoded": {
            "number": "80",
        },

        "units_coding_system": "MDC",

        "units_code": "264864",

        "units_text": "MDC_DIM_BEAT_PER_MIN",

        "equipment_instance_id": (
            "661000049B000205"
        ),
    }

    record.update(overrides)

    return record


# =========================================================
# Heart rate
# =========================================================

def test_map_ecg_heart_rate():

    result = map_clinical_numeric_value(
        make_record()
    )

    assert result is not None

    assert result.field_name == "heart_rate"

    assert result.value == Decimal("80")

    assert result.unit == "bpm"

    assert result.measurement_source == (
        "ECG_HEART_RATE"
    )

    assert result.normalized.converted is False


def test_reject_nibp_heart_rate():

    result = map_clinical_numeric_value(
        make_record(
            sub_id="1.1.9.147842",
        )
    )

    assert result is None


# =========================================================
# NIBP
# =========================================================

@pytest.mark.parametrize(
    "code,text,field_name,value",
    [
        (
            "150021",
            "MDC_PRESS_BLD_NONINV_SYS",
            "systolic_bp",
            "120",
        ),
        (
            "150022",
            "MDC_PRESS_BLD_NONINV_DIA",
            "diastolic_bp",
            "80",
        ),
        (
            "150023",
            "MDC_PRESS_BLD_NONINV_MEAN",
            "mean_arterial_pressure",
            "93",
        ),
    ],
)
def test_map_individual_nibp(
    code,
    text,
    field_name,
    value,
):

    result = map_clinical_numeric_value(
        make_record(

            observation_code=code,

            observation_text=text,

            sub_id=f"1.1.9.{code}",

            value_raw=value,

            value_numeric=Decimal(value),

            value_decoded={
                "number": value,
            },

            units_code="266016",

            units_text="MDC_DIM_MMHG",
        )
    )

    assert result is not None

    assert result.field_name == field_name

    assert result.value == Decimal(value)

    assert result.unit == "mmHg"


def test_reject_average_nibp():

    result = map_clinical_numeric_value(
        make_record(

            observation_code="150021",

            observation_text=(
                "MDC_PRESS_BLD_NONINV_SYS"
            ),

            sub_id="1.1.14.150021",

            units_code="266016",

            units_text="MDC_DIM_MMHG",
        )
    )

    assert result is None


# =========================================================
# Respiration
# =========================================================

def test_map_thoracic_respiration():

    result = map_clinical_numeric_value(
        make_record(

            observation_code="151578",

            observation_text=(
                "MDC_TTHOR_RESP_RATE"
            ),

            sub_id="1.7.1.151578",

            value_raw="20",

            value_numeric=Decimal("20"),

            value_decoded={
                "number": "20",
            },

            units_code="264928",

            units_text="MDC_DIM_RESP_PER_MIN",
        )
    )

    assert result is not None

    assert result.field_name == (
        "respiratory_rate"
    )

    assert result.value == Decimal("20")

    assert result.measurement_source == (
        "THORACIC_RESPIRATION"
    )


def test_reject_ventilator_rr_as_monitor_rr():

    result = map_clinical_numeric_value(
        make_record(

            observation_code="151562",

            observation_text="MDC_RESP_RATE",

            sub_id="1.14.1.151562",

            units_code="264928",

            units_text="MDC_DIM_RESP_PER_MIN",
        )
    )

    assert result is None


# =========================================================
# Temperature
# =========================================================

@pytest.mark.parametrize(
    "unit_code,unit_text,raw,expected",
    [
        (
            "268192",
            "MDC_DIM_DEGC",
            "37",
            "37",
        ),
        (
            "266560",
            "MDC_DIM_FAHR",
            "98.6",
            "37",
        ),
    ],
)
def test_map_temperature(
    unit_code,
    unit_text,
    raw,
    expected,
):

    result = map_clinical_numeric_value(
        make_record(

            observation_code="150344",

            observation_text="MDC_TEMP",

            sub_id="1.2.1.150344",

            value_raw=raw,

            value_numeric=Decimal(raw),

            value_decoded={
                "number": raw,
            },

            units_code=unit_code,

            units_text=unit_text,
        )
    )

    assert result is not None

    assert result.field_name == "temperature"

    assert result.value == Decimal(expected)

    assert result.unit == "Cel"

    assert result.normalized.original_value == (
        Decimal(raw)
    )

    assert result.normalized.converted == (
        unit_code == "266560"
    )


# =========================================================
# Additional basic measurements
# =========================================================

def test_map_spo2():

    result = map_clinical_numeric_value(
        make_record(

            observation_code="150456",

            observation_text=(
                "MDC_PULS_OXIM_SAT_O2"
            ),

            sub_id="1.3.1.150456",

            value_raw="98",

            value_numeric=Decimal("98"),

            value_decoded={
                "number": "98",
            },

            units_code="262688",

            units_text="MDC_DIM_PERCENT",
        )
    )

    assert result is not None

    assert result.field_name == "spo2"

    assert result.value == Decimal("98")

    assert result.unit == "%"


def test_map_direct_cvp():

    result = map_clinical_numeric_value(
        make_record(

            observation_code="150087",

            observation_text=(
                "MDC_PRESS_BLD_VEN_CENT_MEAN"
            ),

            sub_id="1.1.1.150087",

            value_raw="8",

            value_numeric=Decimal("8"),

            value_decoded={
                "number": "8",
            },

            units_code="266016",

            units_text="MDC_DIM_MMHG",
        )
    )

    assert result is not None

    assert result.field_name == "cvp"

    assert result.value == Decimal("8")

    assert result.unit == "mmHg"


# =========================================================
# Invalid and inconsistent observations
# =========================================================

@pytest.mark.parametrize(
    "overrides",
    [
        {
            "value_decode_status": "invalid",
        },
        {
            "value_decode_status": "unsupported",
        },
        {
            "value_decode_status": None,
        },
        {
            "value_decoded": None,
        },
        {
            "value_decoded": {},
        },
        {
            "value_decoded": "invalid JSON",
        },
        {
            "value_decoded": {
                "number": "NaN",
            },
        },
        {
            "value_decoded": {
                "number": "90",
            },
        },
        {
            "value_raw": "90",
        },
        {
            "value_numeric": Decimal("90"),
        },
        {
            "value_numeric": Decimal("NaN"),
        },
        {
            "value_type": "ST",
        },
        {
            "units_coding_system": None,
        },
        {
            "units_coding_system": "99MNDRY",
        },
        {
            "units_code": "264928",
        },
        {
            "units_text": "MDC_DIM_MMHG",
        },
        {
            "sub_id": "INVALID",
        },
        {
            "sub_id": "1.7.4.147842.2",
        },
        {
            "coding_system": "99MNDRY",
        },
        {
            "observation_text": "WRONG_DESCRIPTION",
        },
    ],
)
def test_reject_invalid_observation(overrides):

    assert map_clinical_numeric_value(
        make_record(**overrides)
    ) is None


# =========================================================
# JSONB representation compatibility
# =========================================================

def test_accept_serialized_jsonb():

    record = make_record(

        value_decoded=json.dumps({
            "number": "80",
        }),
    )

    result = map_clinical_numeric_value(record)

    assert result is not None

    assert result.value == Decimal("80")


def test_original_record_not_modified():

    record = make_record()

    original = record.copy()

    result = map_clinical_numeric_value(record)

    assert result is not None

    assert record == original
