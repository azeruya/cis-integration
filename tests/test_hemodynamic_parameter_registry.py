
import pytest

from app.mapping.observation_source_mapper import (
    resolve_observation_source,
)

from app.mapping.clinical_parameter_registry import (
    CLINICAL_PARAMETER_DEFINITIONS,
    CLINICAL_PARAMETER_REGISTRY,
    resolve_clinical_parameter,
    validate_parameter_definition,
    MMHG,
)

from app.mapping.hemodynamic_parameter_registry import (
    HEMODYNAMIC_PARAMETER_DEFINITIONS,
    HEMODYNAMIC_PARAMETER_REGISTRY,
    HEMODYNAMIC_FIELDS,
    resolve_hemodynamic_parameter,
)


# =========================================================
# Registry integrity
# =========================================================

def test_hemodynamic_registry_size():

    assert len(
        HEMODYNAMIC_PARAMETER_DEFINITIONS
    ) == 7

    assert len(
        HEMODYNAMIC_PARAMETER_REGISTRY
    ) == 13


def test_hemodynamic_fields():

    assert set(HEMODYNAMIC_FIELDS) == {

        "ibp_systolic",
        "ibp_diastolic",
        "ibp_mean",
        "arterial_systolic",
        "arterial_diastolic",
        "arterial_mean",
        "etco2",
    }


def test_all_definitions_are_valid():

    for definition in (
        HEMODYNAMIC_PARAMETER_DEFINITIONS
    ):

        validate_parameter_definition(
            definition
        )

        assert definition.category == (
            "hemodynamics"
        )

        assert definition.coding_system == (
            "MDC"
        )

        assert definition.accepted_value_types == (
            "NM",
        )

        assert definition.accepted_units == (
            MMHG,
        )

        assert definition.target_unit == MMHG

        assert (
            definition.allow_unit_conversion
            is False
        )


def test_registry_is_immutable():

    with pytest.raises(TypeError):

        HEMODYNAMIC_PARAMETER_REGISTRY[
            ("MDC", "TEST", "TEST")
        ] = None


# =========================================================
# Generic invasive pressure
# =========================================================

@pytest.mark.parametrize(
    "channel",
    [1, 2],
)
@pytest.mark.parametrize(
    "code,field",
    [
        ("150017", "ibp_systolic"),
        ("150018", "ibp_diastolic"),
        ("150019", "ibp_mean"),
    ],
)
def test_generic_ibp_mapping(
    channel,
    code,
    field,
):

    source = resolve_observation_source(
        "MDC",
        code,
        f"1.1.{channel}.{code}",
    )

    assert source is not None

    assert source.source == (
        f"IBP_CHANNEL_{channel}"
    )

    definition = resolve_hemodynamic_parameter(
        "MDC",
        code,
        source.source,
    )

    assert definition is not None

    assert definition.field_name == field


# =========================================================
# Specifically identified arterial pressure
# =========================================================

@pytest.mark.parametrize(
    "channel",
    [1, 2],
)
@pytest.mark.parametrize(
    "code,field",
    [
        ("150037", "arterial_systolic"),
        ("150038", "arterial_diastolic"),
        ("150039", "arterial_mean"),
    ],
)
def test_arterial_mapping(
    channel,
    code,
    field,
):

    source = resolve_observation_source(
        "MDC",
        code,
        f"1.1.{channel}.{code}",
    )

    assert source is not None

    assert source.source == (
        f"ART_CHANNEL_{channel}"
    )

    definition = resolve_hemodynamic_parameter(
        "MDC",
        code,
        source.source,
    )

    assert definition is not None

    assert definition.field_name == field


# =========================================================
# End-tidal carbon dioxide
# =========================================================

def test_etco2_mapping():

    source = resolve_observation_source(
        "MDC",
        "151708",
        "1.8.1.151708",
    )

    assert source is not None

    assert source.source == (
        "CAPNOGRAPHY_ETCO2"
    )

    definition = resolve_hemodynamic_parameter(
        "MDC",
        "151708",
        source.source,
    )

    assert definition is not None

    assert definition.field_name == "etco2"

    assert definition.accepted_units == (
        MMHG,
    )


def test_percentage_etco2_not_yet_supported():

    definition = resolve_hemodynamic_parameter(
        "MDC",
        "151708",
        "CAPNOGRAPHY_ETCO2",
    )

    percent = (
        "MDC",
        "262688",
    )

    assert percent not in (
        definition.accepted_units
    )


# =========================================================
# Unknown or unverified sources
# =========================================================

@pytest.mark.parametrize(
    "code,path",
    [
        ("150017", "1.1.3.150017"),
        ("150037", "1.1.8.150037"),
        ("150017", "1.1.9.150017"),
        ("150037", "1.1.11.150037"),
        ("150037", "2.1.1.150037"),
        ("150037", "1.1.1.150017"),
        ("151708", "1.8.2.151708"),
        ("151708", "1.8.1.151708.1"),
    ],
)
def test_unverified_paths_not_assumed(
    code,
    path,
):

    assert resolve_observation_source(
        "MDC",
        code,
        path,
    ) is None


def test_wrong_coding_system():

    assert resolve_observation_source(
        "99MNDRY",
        "150037",
        "1.1.1.150037",
    ) is None

    assert resolve_hemodynamic_parameter(
        "99MNDRY",
        "150037",
        "ART_CHANNEL_1",
    ) is None


# =========================================================
# Pressure categories are not interchangeable
# =========================================================

@pytest.mark.parametrize(
    "code,source",
    [
        ("150017", "ART_CHANNEL_1"),
        ("150037", "IBP_CHANNEL_1"),
        ("150021", "IBP_CHANNEL_1"),
        ("150087", "ART_CHANNEL_1"),
        ("150087", "CVP_DIRECT"),
        ("150021", "NIBP_INDIVIDUAL"),
        ("151708", "THORACIC_RESPIRATION"),
    ],
)
def test_unrelated_pressure_sources_rejected(
    code,
    source,
):

    assert resolve_hemodynamic_parameter(
        "MDC",
        code,
        source,
    ) is None


# =========================================================
# Existing basic observation compatibility
# =========================================================

def test_basic_registry_size_unchanged():

    assert len(
        CLINICAL_PARAMETER_DEFINITIONS
    ) == 8

    assert len(
        CLINICAL_PARAMETER_REGISTRY
    ) == 12


def test_basic_cvp_mapping_preserved():

    source = resolve_observation_source(
        "MDC",
        "150087",
        "1.1.1.150087",
    )

    assert source is not None

    assert source.source == "CVP_DIRECT"

    definition = resolve_clinical_parameter(
        "MDC",
        "150087",
        source.source,
    )

    assert definition is not None

    assert definition.field_name == "cvp"


def test_basic_nibp_mapping_preserved():

    source = resolve_observation_source(
        "MDC",
        "150021",
        "1.1.9.150021",
    )

    assert source is not None

    assert source.source == (
        "NIBP_INDIVIDUAL"
    )

    definition = resolve_clinical_parameter(
        "MDC",
        "150021",
        source.source,
    )

    assert definition is not None

    assert definition.field_name == (
        "systolic_bp"
    )


@pytest.mark.parametrize(
    "definition",
    HEMODYNAMIC_PARAMETER_DEFINITIONS,
)
def test_hemodynamic_fields_do_not_enter_basic_registry(
    definition,
):

    for source in definition.accepted_sources:

        assert resolve_clinical_parameter(
            definition.coding_system,
            definition.observation_code,
            source,
        ) is None
