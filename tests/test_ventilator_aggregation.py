
from decimal import Decimal

import pytest

from app.mapping.ventilator_parameter_registry import (
    VENTILATOR_PARAMETER_DEFINITIONS,
)

from app.mapping.ventilator_parameter_mapper import (
    map_ventilator_numeric_value,
)

from app.mapping.ventilation_mode_mapper import (
    map_ventilation_mode,
)

from app.observations.value_interpreter import (
    prepare_decoded_observation,
)

from app.observations.ventilator_aggregation import (
    aggregate_ventilator_group,
)

from app.observations.ventilator_eligibility import (
    evaluate_ventilator_observation,
)

from tests.test_clinical_aggregation import (
    make_measurement,
)

from tests.test_clinical_eligibility import (
    ADMITTED_AT,
    DISCHARGED_AT,
    AS_OF,
)


DEFINITIONS = {

    definition.field_name: definition

    for definition in
    VENTILATOR_PARAMETER_DEFINITIONS
}


UNIT_TEXTS = {

    "264928": "MDC_DIM_RESP_PER_MIN",

    "262688": "MDC_DIM_PERCENT",

    "266048": "MDC_DIM_CM_H2O",
}


CONTEXT = {

    "service_identifier": "182777000",

    "service_coding_system": "SCT",

    "admitted_at": ADMITTED_AT,

    "discharged_at": DISCHARGED_AT,

    "as_of": AS_OF,
}


# =========================================================
# Synthetic numerical observation
# =========================================================

def make_ventilator_numeric(
    field,
    value,
    **overrides,
):

    definition = DEFINITIONS[field]

    unit_code = definition.target_unit[1]

    return make_measurement(

        definition.observation_code,

        definition.observation_text,

        "1.13.1",

        str(value),

        unit_code,

        UNIT_TEXTS[unit_code],

        **overrides,
    )


# =========================================================
# Synthetic coded observation
# =========================================================

def make_mode(
    code="50005",
    text="MNDRY_VENT_MODE_VCV",
    *,
    coding_system="99MNDRY",
    result_status="R",
    **overrides,
):

    raw_value = (
        f"{code}^{text}^{coding_system}"
    )

    record = make_measurement(

        "184352",

        "MDC_VENT_MODE",

        "1.13.3",

        "0",

        "262656",

        "MDC_DIM_DIMLESS",
    )

    record.update({

        "value_type": "CNE",

        "value_raw": raw_value,

        "value_numeric": None,

        "result_status": result_status,
    })

    record.update(

        prepare_decoded_observation({

            "value_type": "CNE",

            "value": raw_value,

            "status": result_status,
        })
    )

    record.update(overrides)

    return record


def aggregate(observations):

    return aggregate_ventilator_group(

        observations,

        **CONTEXT,
    )


# =========================================================
# Numerical mapping
# =========================================================

@pytest.mark.parametrize(
    "field",
    tuple(DEFINITIONS),
)
def test_numeric_parameter_mapping(field):

    record = make_ventilator_numeric(
        field,
        "20",
    )

    mapped = map_ventilator_numeric_value(
        record
    )

    assert mapped is not None

    assert mapped.field_name == field

    assert mapped.value == Decimal("20")


# =========================================================
# Ventilation mode mapping
# =========================================================

def test_vcv_mode_mapping():

    mapped = map_ventilation_mode(
        make_mode()
    )

    assert mapped is not None

    assert mapped.value["code"] == "50005"

    assert mapped.value["label"] == (
        "Volume Control Ventilation"
    )


def test_cpap_mode_mapping():

    mapped = map_ventilation_mode(

        make_mode(
            "50064",
            "MNDRY_VENT_MODE_CPAP",
        )
    )

    assert mapped is not None

    assert mapped.value["label"] == "CPAP"


def test_unknown_mode_rejected():

    assert map_ventilation_mode(

        make_mode(
            "99999",
            "UNKNOWN_MODE",
        )

    ) is None


def test_conflicting_mode_text_rejected():

    assert map_ventilation_mode(

        make_mode(
            "50005",
            "MNDRY_VENT_MODE_PS",
        )

    ) is None


def test_wrong_mode_value_system():

    assert map_ventilation_mode(

        make_mode(
            coding_system="MDC",
        )

    ) is None


def test_mismatched_raw_mode_rejected():

    record = make_mode()

    record["value_raw"] = (
        "50006^MNDRY_VENT_MODE_PS^99MNDRY"
    )

    assert map_ventilation_mode(record) is None


@pytest.mark.parametrize(
    "status,confirmed",
    [
        ("R", False),
        ("F", True),
    ],
)
def test_mode_eligibility(status, confirmed):

    result = evaluate_ventilator_observation(

        make_mode(result_status=status),

        **CONTEXT,
    )

    assert result.eligible is True

    assert result.confirmed_by_user is confirmed


def test_invalid_mode_status():

    result = evaluate_ventilator_observation(

        make_mode(result_status="X"),

        **CONTEXT,
    )

    assert result.eligible is False


# =========================================================
# Complete ventilator record
# =========================================================

def test_complete_ventilator_record():

    observations = [

        make_mode(),

        make_ventilator_numeric(
            "respiratory_rate_measured", 22
        ),

        make_ventilator_numeric(
            "respiratory_rate_set", 16
        ),

        make_ventilator_numeric(
            "fio2_measured", 39
        ),

        make_ventilator_numeric(
            "fio2_set", 40
        ),

        make_ventilator_numeric(
            "peep_measured", "5.2"
        ),

        make_ventilator_numeric(
            "peep_set", 5
        ),

        make_ventilator_numeric(
            "peak_pressure", 22
        ),
    ]

    result = aggregate(observations)

    assert result["record_status"] == "complete"

    assert len(result["groups"]) == 1

    group = result["groups"][0]

    assert group["identity"].module_path == "1.13"

    assert group["ventilation_mode"]["code"] == (
        "50005"
    )

    assert group["measured"][
        "respiratory_rate_measured"
    ] == Decimal("22")

    assert group["settings"][
        "respiratory_rate_set"
    ] == Decimal("16")

    assert group["measured"][
        "peep_measured"
    ] == Decimal("5.2")

    assert group["settings"][
        "peep_set"
    ] == Decimal("5")

    assert result["summary"][
        "available_parameters"
    ] == 8


# =========================================================
# Measured and configured separation
# =========================================================

def test_setting_does_not_replace_measurement():

    result = aggregate([

        make_ventilator_numeric(
            "respiratory_rate_set",
            16,
        ),
    ])

    group = result["groups"][0]

    assert group["settings"][
        "respiratory_rate_set"
    ] == Decimal("16")

    assert group["measured"][
        "respiratory_rate_measured"
    ] is None

    assert group["ventilation_mode"] is None

    assert group["record_status"] == "partial"


def test_measurement_does_not_replace_setting():

    result = aggregate([

        make_ventilator_numeric(
            "fio2_measured",
            39,
        ),
    ])

    group = result["groups"][0]

    assert group["measured"][
        "fio2_measured"
    ] == Decimal("39")

    assert group["settings"][
        "fio2_set"
    ] is None


# =========================================================
# Equipment separation
# =========================================================

def test_mode_not_combined_across_equipment():

    result = aggregate([

        make_mode(

            equipment_instance_id=(
                "661000049B000205"
            ),
        ),

        make_ventilator_numeric(

            "respiratory_rate_measured",

            22,

            equipment_instance_id=(
                "661000049B000206"
            ),
        ),
    ])

    assert len(result["groups"]) == 2

    first, second = result["groups"]

    assert first["ventilation_mode"] is not None

    assert first["measured"][
        "respiratory_rate_measured"
    ] is None

    assert second["ventilation_mode"] is None

    assert second["measured"][
        "respiratory_rate_measured"
    ] == Decimal("22")


# =========================================================
# Competing mode values
# =========================================================

def test_duplicate_modes_are_ambiguous():

    result = aggregate([

        make_mode(),

        make_mode(
            "50011",
            "MNDRY_VENT_MODE_PCV",
        ),
    ])

    group = result["groups"][0]

    assert group["ventilation_mode"] is None

    measurement = group["measurements"][
        "ventilation_mode"
    ]

    assert measurement.status == "ambiguous"

    assert measurement.candidate_count == 2


def test_unknown_mode_is_invalid():

    result = aggregate([

        make_mode(
            "99999",
            "UNKNOWN_MODE",
        ),
    ])

    group = result["groups"][0]

    assert group["ventilation_mode"] is None

    assert group["measurements"][
        "ventilation_mode"
    ].status == "invalid"


# =========================================================
# Invalid units and equipment
# =========================================================

def test_fio2_mmhg_not_converted():

    record = make_ventilator_numeric(

        "fio2_measured",

        300,

        units_code="266016",

        units_text="MDC_DIM_MMHG",
    )

    result = aggregate([record])

    assert result["groups"][0]["measurements"][
        "fio2_measured"
    ].status == "invalid"


def test_missing_equipment_not_grouped():

    result = aggregate([

        make_mode(

            equipment_resolution_status="missing",

            equipment_instance_id=None,
        ),
    ])

    assert result["groups"] == []

    assert len(result["unresolved"]) == 1

    assert result["record_status"] == "unavailable"


def test_empty_ventilator_group():

    result = aggregate([])

    assert result["groups"] == []

    assert result["record_status"] == "unavailable"
