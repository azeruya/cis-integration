
from dataclasses import replace

import pytest

from app.mapping.clinical_parameter_registry import (
    CLINICAL_PARAMETER_DEFINITIONS,
    CLINICAL_PARAMETER_REGISTRY,
    build_parameter_registry,
    resolve_clinical_parameter,
    get_parameter_definitions,
    validate_parameter_definition,
)


@pytest.mark.parametrize(
    "code,source,expected_field",
    [
        (
            "147842",
            "ECG_HEART_RATE",
            "heart_rate",
        ),
        (
            "150456",
            "PULSE_OXIMETRY",
            "spo2",
        ),
        (
            "151578",
            "THORACIC_RESPIRATION",
            "respiratory_rate",
        ),
        (
            "150021",
            "NIBP_INDIVIDUAL",
            "systolic_bp",
        ),
        (
            "150022",
            "NIBP_INDIVIDUAL",
            "diastolic_bp",
        ),
        (
            "150023",
            "NIBP_INDIVIDUAL",
            "mean_arterial_pressure",
        ),
        (
            "150344",
            "TEMPERATURE_PROBE_1",
            "temperature",
        ),
        (
            "150344",
            "TEMPERATURE_PROBE_2",
            "temperature",
        ),
        (
            "150344",
            "TEMPERATURE_PROBE_3",
            "temperature",
        ),
        (
            "150344",
            "TEMPERATURE_PROBE_4",
            "temperature",
        ),
        (
            "150344",
            "TEMPERATURE_SPOT_CHECK",
            "temperature",
        ),
        (
            "150087",
            "CVP_DIRECT",
            "cvp",
        ),
    ],
)
def test_registered_parameters(
    code,
    source,
    expected_field,
):

    result = resolve_clinical_parameter(
        "MDC",
        code,
        source,
    )

    assert result is not None

    assert result.field_name == expected_field


@pytest.mark.parametrize(
    "code,source",
    [
        ("147842", "NIBP_HEART_RATE"),
        ("150021", "NIBP_AVERAGE_1"),
        ("150022", "NIBP_AVERAGE_6"),
        ("151562", "VENTILATOR_RESPIRATORY_RATE"),
        ("151562", "SPOT_RESPIRATORY_RATE"),
        ("150087", "CVP_PICCO"),
        ("150344", "UNKNOWN"),
        ("999999", "UNKNOWN"),
    ],
)
def test_unregistered_sources(code, source):

    assert resolve_clinical_parameter(
        "MDC",
        code,
        source,
    ) is None


def test_wrong_coding_system():

    assert resolve_clinical_parameter(
        "99MNDRY",
        "147842",
        "ECG_HEART_RATE",
    ) is None


def test_registry_integrity():

    for definition in (
        CLINICAL_PARAMETER_DEFINITIONS
    ):

        validate_parameter_definition(
            definition
        )


def test_registry_size():

    assert len(
        CLINICAL_PARAMETER_DEFINITIONS
    ) == 8

    assert len(
        CLINICAL_PARAMETER_REGISTRY
    ) == 12


def test_registry_is_immutable():

    with pytest.raises(TypeError):

        CLINICAL_PARAMETER_REGISTRY[
            ("MDC", "TEST", "TEST")
        ] = None


def test_duplicate_mapping_rejected():

    definition = (
        CLINICAL_PARAMETER_DEFINITIONS[0]
    )

    with pytest.raises(
        ValueError,
        match="Duplicate parameter mapping",
    ):

        build_parameter_registry((
            definition,
            definition,
        ))


def test_unregistered_source_rejected():

    definition = replace(

        CLINICAL_PARAMETER_DEFINITIONS[0],

        accepted_sources=("UNKNOWN",),
    )

    with pytest.raises(
        ValueError,
        match="Unregistered measurement source",
    ):

        validate_parameter_definition(
            definition
        )


def test_unknown_unit_rejected():

    definition = replace(

        CLINICAL_PARAMETER_DEFINITIONS[0],

        accepted_units=(
            ("MDC", "999999"),
        ),
    )

    with pytest.raises(
        ValueError,
        match="Unknown accepted unit",
    ):

        validate_parameter_definition(
            definition
        )


def test_conversion_permission_required():

    temperature = next(

        definition

        for definition
        in CLINICAL_PARAMETER_DEFINITIONS

        if definition.field_name == "temperature"
    )

    invalid = replace(
        temperature,
        allow_unit_conversion=False,
    )

    with pytest.raises(
        ValueError,
        match="explicit conversion permission",
    ):

        validate_parameter_definition(
            invalid
        )


def test_filter_by_category():

    definitions = get_parameter_definitions(
        "monitor"
    )

    assert len(definitions) == 8

    assert all(
        definition.category == "monitor"
        for definition in definitions
    )


def test_unknown_category():

    assert get_parameter_definitions(
        "UNKNOWN"
    ) == ()
