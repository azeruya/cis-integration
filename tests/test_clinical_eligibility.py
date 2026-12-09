from decimal import Decimal
from datetime import (
    datetime,
    timedelta,
    timezone,
)

import pytest

from app.observations.clinical_eligibility import (
    evaluate_clinical_observation,
    validate_abnormal_flags,
)

from tests.test_clinical_parameter_mapper import (
    make_record,
)


# =========================================================
# Synthetic timestamps
# =========================================================

WIB = timezone(timedelta(hours=7))

ADMITTED_AT = datetime(
    2026, 12, 9, 8, 0,
    tzinfo=WIB,
)

OBSERVED_AT = datetime(
    2026, 12, 9, 9, 0,
    tzinfo=WIB,
)

DISCHARGED_AT = datetime(
    2026, 12, 9, 15, 0,
    tzinfo=WIB,
)

AS_OF = datetime(
    2026, 12, 9, 18, 0,
    tzinfo=WIB,
)


# =========================================================
# Fully populated synthetic observation
# =========================================================

def make_eligible_record(**overrides):

    record = make_record(

        result_status="R",

        abnormal_flags=None,

        observed_at=OBSERVED_AT,

        equipment_resolution_status="inherited",

        equipment_identifier_type="EUI-64",

        equipment_namespace=None,

        equipment_device_type_hint="BIG_DIPPER",

        containment_system_id="1",

        containment_virtual_device_id="7",

        containment_channel_id="4",

        containment_metric_id="147842",

        containment_extension_id=None,
    )

    record.update(overrides)

    return record


def evaluate(record, **overrides):

    arguments = {
        "service_identifier": "182777000",

        "service_coding_system": "SCT",

        "admitted_at": ADMITTED_AT,

        "discharged_at": DISCHARGED_AT,

        "as_of": AS_OF,
    }

    arguments.update(overrides)

    return evaluate_clinical_observation(
        record,
        **arguments,
    )


# =========================================================
# Valid result statuses
# =========================================================

@pytest.mark.parametrize(
    "status,confirmed",
    [
        ("F", True),
        ("R", False),
    ],
)
def test_eligible_observation(
    status,
    confirmed,
):

    result = evaluate(
        make_eligible_record(
            result_status=status
        )
    )

    assert result.eligible is True

    assert result.reason is None

    assert result.mapped is not None

    assert result.mapped.field_name == (
        "heart_rate"
    )

    assert result.confirmed_by_user is confirmed


@pytest.mark.parametrize(
    "status",
    [
        "X",
        "P",
        "",
        None,
        "f",
        "r",
    ],
)
def test_invalid_result_status(status):

    result = evaluate(
        make_eligible_record(
            result_status=status
        )
    )

    assert result.eligible is False

    assert result.reason == (
        "invalid_result_status"
    )

    assert result.mapped is None


# =========================================================
# Abnormal flags
# =========================================================

@pytest.mark.parametrize(
    "flags,reason",
    [
        ("DEMO", "demonstration_data"),

        ("INV", "invalid_observation_flag"),

        ("DEMO~INV", "demonstration_data"),

        ("INV~DEMO", "demonstration_data"),

        ("demo", "demonstration_data"),

        ("H", "unsupported_abnormal_flags"),

        ("UNKNOWN", "unsupported_abnormal_flags"),

        (123, "invalid_abnormal_flags"),
    ],
)
def test_rejected_abnormal_flags(
    flags,
    reason,
):

    result = evaluate(
        make_eligible_record(
            abnormal_flags=flags
        )
    )

    assert result.eligible is False

    assert result.reason == reason


@pytest.mark.parametrize(
    "flags",
    [None, ""],
)
def test_blank_abnormal_flags(flags):

    assert validate_abnormal_flags(
        flags
    ) is None

    result = evaluate(
        make_eligible_record(
            abnormal_flags=flags
        )
    )

    assert result.eligible is True


# =========================================================
# OBR data-block eligibility
# =========================================================

@pytest.mark.parametrize(
    "identifier,coding_system",
    [
        ("100001", "99MNDRY"),

        ("BOUNDED WAVEFORM", None),

        ("196616", "MDC"),

        ("100000", "99MNDRY"),

        ("UNKNOWN", "MDC"),

        ("182777000", "MDC"),

        (None, None),
    ],
)
def test_non_parameter_blocks_rejected(
    identifier,
    coding_system,
):

    result = evaluate(
        make_eligible_record(),

        service_identifier=identifier,

        service_coding_system=coding_system,
    )

    assert result.eligible is False

    assert result.reason == (
        "ineligible_obr_block"
    )


def test_spot_parameter_block_passes_obr_gate():

    result = evaluate(
        make_eligible_record(),

        service_identifier="463890002",

        service_coding_system="SCT",
    )

    assert result.eligible is True


# =========================================================
# Observation timestamps
# =========================================================

@pytest.mark.parametrize(
    "observed_at,reason",
    [
        (
            ADMITTED_AT - timedelta(seconds=1),
            "observation_before_admission",
        ),

        (
            DISCHARGED_AT,
            "observation_after_discharge",
        ),

        (
            DISCHARGED_AT + timedelta(seconds=1),
            "observation_after_discharge",
        ),

        (
            None,
            "invalid_observation_timestamp",
        ),

        (
            OBSERVED_AT.replace(tzinfo=None),
            "invalid_observation_timestamp",
        ),
    ],
)
def test_invalid_observation_times(
    observed_at,
    reason,
):

    result = evaluate(
        make_eligible_record(
            observed_at=observed_at
        )
    )

    assert result.eligible is False

    assert result.reason == reason


def test_exact_admission_timestamp_is_eligible():

    result = evaluate(
        make_eligible_record(
            observed_at=ADMITTED_AT
        )
    )

    assert result.eligible is True


def test_timestamp_just_before_discharge():

    result = evaluate(
        make_eligible_record(

            observed_at=(
                DISCHARGED_AT
                - timedelta(microseconds=1)
            )
        )
    )

    assert result.eligible is True


def test_future_observation_rejected():

    result = evaluate(
        make_eligible_record(

            observed_at=(
                AS_OF + timedelta(seconds=1)
            )
        ),

        discharged_at=None,
    )

    assert result.eligible is False

    assert result.reason == (
        "observation_in_future"
    )


def test_active_admission():

    result = evaluate(
        make_eligible_record(),

        discharged_at=None,
    )

    assert result.eligible is True


def test_invalid_admission_interval():

    result = evaluate(
        make_eligible_record(),

        discharged_at=ADMITTED_AT,
    )

    assert result.eligible is False

    assert result.reason == (
        "invalid_admission_interval"
    )


def test_timezone_equivalent_observation():

    result = evaluate(
        make_eligible_record(

            observed_at=OBSERVED_AT.astimezone(
                timezone.utc
            )
        )
    )

    assert result.eligible is True


def test_invalid_admission_timestamp():

    result = evaluate(
        make_eligible_record(),

        admitted_at=None,
    )

    assert result.reason == (
        "invalid_admission_timestamp"
    )


def test_invalid_discharge_timestamp():

    result = evaluate(
        make_eligible_record(),

        discharged_at=(
            DISCHARGED_AT.replace(
                tzinfo=None
            )
        ),
    )

    assert result.reason == (
        "invalid_discharge_timestamp"
    )


def test_invalid_reference_timestamp():

    result = evaluate(
        make_eligible_record(),

        as_of=None,
    )

    assert result.reason == (
        "invalid_reference_timestamp"
    )


# =========================================================
# Equipment resolution
# =========================================================

@pytest.mark.parametrize(
    "status",
    [
        "missing",

        "invalid_identifier",

        "invalid_containment",

        "conflict",

        None,

        "UNKNOWN",
    ],
)
def test_unresolved_equipment_rejected(status):

    result = evaluate(
        make_eligible_record(

            equipment_resolution_status=status
        )
    )

    assert result.eligible is False

    assert result.reason == (
        "unresolved_equipment"
    )


def test_explicit_equipment_accepted():

    result = evaluate(
        make_eligible_record(

            equipment_resolution_status="explicit"
        )
    )

    assert result.eligible is True


def test_missing_equipment_identifier():

    result = evaluate(
        make_eligible_record(

            equipment_instance_id=None
        )
    )

    assert result.reason == (
        "missing_equipment_identifier"
    )


def test_invalid_eui64_identifier():

    result = evaluate(
        make_eligible_record(

            equipment_instance_id="INVALID"
        )
    )

    assert result.reason == (
        "invalid_equipment_identity"
    )


def test_custom_mindray_equipment_identity():

    result = evaluate(
        make_eligible_record(

            equipment_instance_id="DEVICE001",

            equipment_identifier_type="DNS",

            equipment_namespace="mindray.com",

            equipment_device_type_hint="SV300",
        )
    )

    assert result.eligible is True


def test_invalid_equipment_namespace():

    result = evaluate(
        make_eligible_record(

            equipment_instance_id="DEVICE001",

            equipment_identifier_type="DNS",

            equipment_namespace="unknown.example",

            equipment_device_type_hint="SV300",
        )
    )

    assert result.reason == (
        "invalid_equipment_identity"
    )


# =========================================================
# Containment consistency
# =========================================================

@pytest.mark.parametrize(
    "field,value",
    [
        ("containment_system_id", "4"),

        ("containment_virtual_device_id", "2"),

        ("containment_channel_id", "5"),

        ("containment_metric_id", "150344"),

        ("containment_extension_id", "1"),

        ("containment_system_id", None),
    ],
)
def test_inconsistent_containment(
    field,
    value,
):

    result = evaluate(
        make_eligible_record(
            **{field: value}
        )
    )

    assert result.eligible is False

    assert result.reason == (
        "inconsistent_containment"
    )


def test_malformed_containment():

    result = evaluate(
        make_eligible_record(
            sub_id="INVALID"
        )
    )

    assert result.reason == (
        "invalid_containment"
    )


# =========================================================
# Value decoding and clinical mapping
# =========================================================

@pytest.mark.parametrize(
    "status",
    [
        "invalid",

        "missing",

        "unsupported",

        None,
    ],
)
def test_undecoded_value_rejected(status):

    result = evaluate(
        make_eligible_record(

            value_decode_status=status
        )
    )

    assert result.eligible is False

    assert result.reason == (
        "value_not_decoded"
    )


@pytest.mark.parametrize(
    "overrides",
    [
        {
            "units_code": "264928",
        },

        {
            "units_coding_system": None,
        },

        {
            "units_coding_system": "99MNDRY",
        },

        {
            "value_decoded": {
                "number": "90",
            },
        },

        {
            "observation_text": "WRONG_DESCRIPTION",
        },
    ],
)
def test_clinical_mapping_failure(overrides):

    result = evaluate(
        make_eligible_record(
            **overrides
        )
    )

    assert result.eligible is False

    assert result.reason == (
        "clinical_mapping_failed"
    )

    assert result.mapped is None


def test_reject_nibp_associated_heart_rate():

    result = evaluate(
        make_eligible_record(

            sub_id="1.1.9.147842",

            containment_virtual_device_id="1",

            containment_channel_id="9",
        )
    )

    assert result.reason == (
        "clinical_mapping_failed"
    )


def test_original_record_not_modified():

    record = make_eligible_record()

    original = record.copy()

    result = evaluate(record)

    assert result.eligible is True

    assert record == original


# =========================================================
# JSON numeric representation safety
# =========================================================

@pytest.mark.parametrize(
    "raw_value",
    [
        "1" + "0" * 309,

        "0." + "0" * 400 + "1",

        "-1" + "0" * 309,
    ],
)
def test_unsafe_json_numeric_value(raw_value):

    record = make_eligible_record(

        value_raw=raw_value,

        value_numeric=Decimal(raw_value),

        value_decoded={
            "number": raw_value,
        },
    )

    result = evaluate(record)

    assert result.eligible is False

    assert result.reason == (
        "numeric_serialization_unsafe"
    )

    assert result.mapped is None


def test_zero_remains_eligible():

    record = make_eligible_record(

        value_raw="0",

        value_numeric=Decimal("0"),

        value_decoded={
            "number": "0",
        },
    )

    result = evaluate(record)

    assert result.eligible is True

    assert result.mapped.value == Decimal("0")
