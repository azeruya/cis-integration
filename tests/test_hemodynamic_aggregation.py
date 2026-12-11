
from decimal import Decimal

import pytest

from app.mapping.clinical_parameter_mapper import (
    map_clinical_numeric_value,
)

from app.mapping.hemodynamic_parameter_mapper import (
    map_hemodynamic_numeric_value,
)

from app.mapping.hemodynamic_parameter_registry import (
    HEMODYNAMIC_PARAMETER_DEFINITIONS,
)

from app.observations.hemodynamic_eligibility import (
    evaluate_hemodynamic_observation,
)

from app.observations.hemodynamic_aggregation import (
    aggregate_hemodynamic_group,
)

from tests.test_clinical_aggregation import (
    make_measurement,
    make_nibp,
    aggregate as aggregate_basic,
)

from tests.test_clinical_eligibility import (
    ADMITTED_AT,
    DISCHARGED_AT,
    AS_OF,
)


# =========================================================
# Shared configuration
# =========================================================

CONTEXT = {

    "service_identifier": "182777000",

    "service_coding_system": "SCT",

    "admitted_at": ADMITTED_AT,

    "discharged_at": DISCHARGED_AT,

    "as_of": AS_OF,
}


DEFINITIONS = {

    definition.field_name: definition

    for definition in
    HEMODYNAMIC_PARAMETER_DEFINITIONS
}


def make_hemodynamic(
    field,
    value,
    channel=1,
    **overrides,
):

    definition = DEFINITIONS[field]

    if field == "etco2":

        path = "1.8.1"

    else:

        path = f"1.1.{channel}"

    return make_measurement(

        definition.observation_code,

        definition.observation_text,

        path,

        str(value),

        "266016",

        "MDC_DIM_MMHG",

        **overrides,
    )


def make_arterial_group(
    channel,
    systolic,
    diastolic,
    mean,
    **overrides,
):

    return [

        make_hemodynamic(
            "arterial_systolic",
            systolic,
            channel,
            **overrides,
        ),

        make_hemodynamic(
            "arterial_diastolic",
            diastolic,
            channel,
            **overrides,
        ),

        make_hemodynamic(
            "arterial_mean",
            mean,
            channel,
            **overrides,
        ),
    ]


def aggregate(observations, **overrides):

    context = dict(CONTEXT)

    context.update(overrides)

    return aggregate_hemodynamic_group(
        observations,
        **context,
    )


def evaluate(record, **overrides):

    context = dict(CONTEXT)

    context.update(overrides)

    return evaluate_hemodynamic_observation(
        record,
        **context,
    )


# =========================================================
# Numeric mapping
# =========================================================

@pytest.mark.parametrize(

    "field",

    tuple(DEFINITIONS),
)
def test_map_hemodynamic_parameters(field):

    record = make_hemodynamic(
        field,
        "35.5",
    )

    mapped = map_hemodynamic_numeric_value(
        record
    )

    assert mapped is not None

    assert mapped.field_name == field

    assert mapped.value == Decimal("35.5")

    assert mapped.unit == "mmHg"


def test_hemodynamic_not_mapped_by_basic_mapper():

    record = make_hemodynamic(
        "arterial_systolic",
        118,
    )

    assert map_clinical_numeric_value(
        record
    ) is None


def test_basic_nibp_not_mapped_as_hemodynamic():

    record = make_nibp(
        9,
        "120",
    )

    assert map_hemodynamic_numeric_value(
        record
    ) is None


def test_percentage_etco2_not_converted():

    record = make_hemodynamic(
        "etco2",
        "5.0",
        units_code="262688",
        units_text="MDC_DIM_PERCENT",
    )

    assert map_hemodynamic_numeric_value(
        record
    ) is None


# =========================================================
# Shared eligibility
# =========================================================

@pytest.mark.parametrize(

    "status,confirmed",

    [
        ("F", True),
        ("R", False),
    ],
)
def test_eligible_result_status(
    status,
    confirmed,
):

    record = make_hemodynamic(
        "arterial_systolic",
        118,
        result_status=status,
    )

    result = evaluate(record)

    assert result.eligible is True

    assert result.confirmed_by_user is (
        confirmed
    )


def test_invalid_result_status():

    record = make_hemodynamic(
        "etco2",
        36,
        result_status="X",
    )

    result = evaluate(record)

    assert result.eligible is False

    assert result.reason == (
        "invalid_result_status"
    )


@pytest.mark.parametrize(
    "flag",
    ["DEMO", "INV"],
)
def test_excluded_observation_flags(flag):

    record = make_hemodynamic(
        "etco2",
        36,
        abnormal_flags=flag,
    )

    assert evaluate(record).eligible is False


def test_missing_equipment_rejected():

    record = make_hemodynamic(
        "arterial_mean",
        90,
        equipment_resolution_status="missing",
        equipment_instance_id=None,
    )

    result = evaluate(record)

    assert result.eligible is False

    assert result.reason == (
        "unresolved_equipment"
    )


# =========================================================
# Complete arterial group
# =========================================================

def test_complete_arterial_pressure_group():

    result = aggregate(

        make_arterial_group(
            1,
            118,
            76,
            90,
        )
    )

    assert result["record_status"] == (
        "complete"
    )

    assert len(result["groups"]) == 1

    group = result["groups"][0]

    assert group["identity"].measurement_source == (
        "ART_CHANNEL_1"
    )

    assert group["identity"].channel_path == (
        "1.1.1"
    )

    assert group["values"] == {

        "arterial_systolic": Decimal("118"),

        "arterial_diastolic": Decimal("76"),

        "arterial_mean": Decimal("90"),
    }

    assert result["summary"][
        "available_parameters"
    ] == 3


# =========================================================
# Multiple channels
# =========================================================

def test_two_arterial_channels_remain_independent():

    observations = (

        make_arterial_group(
            1,
            118,
            76,
            90,
        )

        + make_arterial_group(
            2,
            125,
            82,
            96,
        )
    )

    result = aggregate(observations)

    assert len(result["groups"]) == 2

    first, second = result["groups"]

    assert first["identity"].measurement_source == (
        "ART_CHANNEL_1"
    )

    assert second["identity"].measurement_source == (
        "ART_CHANNEL_2"
    )

    assert first["values"][
        "arterial_systolic"
    ] == Decimal("118")

    assert second["values"][
        "arterial_systolic"
    ] == Decimal("125")

    assert result["summary"][
        "available_parameters"
    ] == 6

    assert result["summary"][
        "ambiguous_parameters"
    ] == 0


def test_no_cross_channel_measurement_combination():

    result = aggregate([

        make_hemodynamic(
            "arterial_systolic",
            118,
            channel=1,
        ),

        make_hemodynamic(
            "arterial_diastolic",
            82,
            channel=2,
        ),
    ])

    assert len(result["groups"]) == 2

    first, second = result["groups"]

    assert first["record_status"] == "partial"

    assert second["record_status"] == "partial"

    assert first["values"][
        "arterial_diastolic"
    ] is None

    assert second["values"][
        "arterial_systolic"
    ] is None

    assert result["summary"][
        "available_parameters"
    ] == 2

    assert result["summary"][
        "missing_parameters"
    ] == 4


# =========================================================
# Equipment grouping
# =========================================================

def test_distinct_equipment_not_combined():

    result = aggregate([

        make_hemodynamic(
            "arterial_systolic",
            118,
            equipment_instance_id=(
                "661000049B000205"
            ),
        ),

        make_hemodynamic(
            "arterial_systolic",
            125,
            equipment_instance_id=(
                "661000049B000206"
            ),
        ),
    ])

    assert len(result["groups"]) == 2

    assert result["summary"][
        "available_parameters"
    ] == 2

    assert result["summary"][
        "ambiguous_parameters"
    ] == 0


def test_eui64_model_hint_not_identity():

    result = aggregate([

        make_hemodynamic(
            "arterial_systolic",
            118,
            equipment_device_type_hint="MODEL_A",
        ),

        make_hemodynamic(
            "arterial_diastolic",
            76,
            equipment_device_type_hint="MODEL_B",
        ),
    ])

    assert len(result["groups"]) == 1

    assert result["summary"][
        "available_parameters"
    ] == 2


def test_dns_namespaces_do_not_replace_identity():

    observations = [

        make_hemodynamic(
            "arterial_systolic",
            118,
            equipment_identifier_type="DNS",
            equipment_instance_id="DEVICE-001",
            equipment_namespace="mindray.com",
            equipment_device_type_hint="MONITOR-A",
        ),

        make_hemodynamic(
            "arterial_systolic",
            125,
            equipment_identifier_type="DNS",
            equipment_instance_id="DEVICE-001",
            equipment_namespace="mindray.com",
            equipment_device_type_hint="MONITOR-B",
        ),
    ]

    result = aggregate(observations)

    assert len(result["groups"]) == 2

    assert result["summary"][
        "ambiguous_parameters"
    ] == 0


# =========================================================
# Generic IBP and ART distinction
# =========================================================

def test_generic_ibp_and_art_remain_separate():

    result = aggregate([

        make_hemodynamic(
            "ibp_systolic",
            35,
        ),

        make_hemodynamic(
            "arterial_systolic",
            118,
        ),
    ])

    assert len(result["groups"]) == 2

    groups = {

        group["identity"].measurement_source:
        group

        for group in result["groups"]
    }

    assert groups["IBP_CHANNEL_1"]["values"][
        "ibp_systolic"
    ] == Decimal("35")

    assert groups["ART_CHANNEL_1"]["values"][
        "arterial_systolic"
    ] == Decimal("118")


# =========================================================
# Ambiguous measurements
# =========================================================

def test_duplicate_measurement_within_same_channel():

    result = aggregate([

        make_hemodynamic(
            "arterial_systolic",
            118,
        ),

        make_hemodynamic(
            "arterial_systolic",
            125,
        ),
    ])

    assert len(result["groups"]) == 1

    group = result["groups"][0]

    measurement = group["measurements"][
        "arterial_systolic"
    ]

    assert measurement.status == "ambiguous"

    assert measurement.candidate_count == 2

    assert measurement.value is None


def test_valid_and_invalid_competing_measurements():

    result = aggregate([

        make_hemodynamic(
            "arterial_systolic",
            118,
            result_status="R",
        ),

        make_hemodynamic(
            "arterial_systolic",
            125,
            result_status="X",
        ),
    ])

    group = result["groups"][0]

    assert group["measurements"][
        "arterial_systolic"
    ].status == "ambiguous"


# =========================================================
# EtCO2
# =========================================================

def test_etco2_complete_source_group():

    result = aggregate([

        make_hemodynamic(
            "etco2",
            36,
        ),
    ])

    group = result["groups"][0]

    assert group["record_status"] == "complete"

    assert group["identity"].measurement_source == (
        "CAPNOGRAPHY_ETCO2"
    )

    assert group["values"] == {
        "etco2": Decimal("36"),
    }


def test_percentage_etco2_remains_invalid():

    result = aggregate([

        make_hemodynamic(
            "etco2",
            "5.0",
            units_code="262688",
            units_text="MDC_DIM_PERCENT",
        ),
    ])

    group = result["groups"][0]

    assert group["values"]["etco2"] is None

    assert group["measurements"][
        "etco2"
    ].status == "invalid"

    assert result["record_status"] == (
        "unavailable"
    )


# =========================================================
# Unresolved source or equipment
# =========================================================

def test_unverified_pressure_channel():

    result = aggregate([

        make_hemodynamic(
            "arterial_systolic",
            118,
            channel=3,
        ),
    ])

    assert result["groups"] == []

    assert len(result["unresolved"]) == 1

    assert result["unresolved"][0].reason == (
        "unresolved_measurement_source"
    )


@pytest.mark.parametrize(
    "status",
    ["missing", "conflict"],
)
def test_unresolved_equipment_not_grouped(status):

    result = aggregate([

        make_hemodynamic(
            "arterial_mean",
            90,
            equipment_resolution_status=status,
            equipment_instance_id=None,
        ),
    ])

    assert result["groups"] == []

    assert len(result["unresolved"]) == 1

    assert result["record_status"] == (
        "unavailable"
    )


def test_unresolved_observation_prevents_complete_record():

    observations = (

        make_arterial_group(
            1,
            118,
            76,
            90,
        )

        + [

            make_hemodynamic(
                "arterial_systolic",
                125,
                channel=3,
            ),
        ]
    )

    result = aggregate(observations)

    assert result["groups"][0][
        "record_status"
    ] == "complete"

    assert result["record_status"] == "partial"

    assert result["summary"][
        "unresolved_observations"
    ] == 1


# =========================================================
# Basic observation regression
# =========================================================

def test_basic_and_hemodynamic_data_remain_separate():

    observations = [

        make_nibp(
            9,
            "120",
        ),

        make_hemodynamic(
            "arterial_systolic",
            118,
        ),

        make_measurement(
            "150087",
            "MDC_PRESS_BLD_VEN_CENT_MEAN",
            "1.1.1",
            "8",
            "266016",
            "MDC_DIM_MMHG",
        ),
    ]

    basic = aggregate_basic(observations)

    hemodynamic = aggregate(observations)

    assert len(basic["vital_signs"]) == 8

    assert basic["vital_signs"][
        "systolic_bp"
    ] == Decimal("120")

    assert basic["vital_signs"][
        "cvp"
    ] == Decimal("8")

    assert len(hemodynamic["groups"]) == 1

    assert hemodynamic["groups"][0]["values"][
        "arterial_systolic"
    ] == Decimal("118")

    assert hemodynamic["summary"][
        "recognized_observations"
    ] == 1


def test_empty_hemodynamic_group():

    result = aggregate([])

    assert result["record_status"] == (
        "unavailable"
    )

    assert result["groups"] == []

    assert result["unresolved"] == []

    assert result["summary"][
        "recognized_observations"
    ] == 0


def test_non_parameter_obr_rejected():

    with pytest.raises(
        ValueError,
        match="Ineligible observation group",
    ):

        aggregate(

            [],

            service_identifier="100001",

            service_coding_system="99MNDRY",
        )
