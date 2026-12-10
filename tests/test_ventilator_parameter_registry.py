
import pytest

from app.mapping.observation_source_mapper import (
    resolve_observation_source,
)

from app.mapping.clinical_parameter_registry import (
    CLINICAL_PARAMETER_DEFINITIONS,
    resolve_clinical_parameter,
)

from app.mapping.hemodynamic_parameter_registry import (
    HEMODYNAMIC_PARAMETER_DEFINITIONS,
    resolve_hemodynamic_parameter,
)

from app.mapping.ventilator_parameter_registry import (
    VENTILATOR_PARAMETER_DEFINITIONS,
    VENTILATOR_PARAMETER_REGISTRY,
    VENTILATOR_FIELDS,
    VENTILATOR_MEASURED_FIELDS,
    VENTILATOR_SETTING_FIELDS,
    resolve_ventilator_parameter,
)

from app.mapping.ventilation_mode_registry import (
    VENTILATION_MODE_DEFINITIONS,
    VENTILATION_MODE_REGISTRY,
    resolve_ventilation_mode,
)


# =========================================================
# Registry integrity
# =========================================================

def test_registry_sizes():

    assert len(
        VENTILATOR_PARAMETER_DEFINITIONS
    ) == 7

    assert len(
        VENTILATOR_PARAMETER_REGISTRY
    ) == 7

    assert len(
        VENTILATOR_FIELDS
    ) == 8

    assert len(
        VENTILATION_MODE_DEFINITIONS
    ) == 43


def test_measured_and_setting_fields_are_distinct():

    measured = set(
        VENTILATOR_MEASURED_FIELDS
    )

    settings = set(
        VENTILATOR_SETTING_FIELDS
    )

    assert measured.isdisjoint(settings)

    assert len(measured) == 4

    assert len(settings) == 3

    assert measured | settings == {
        definition.field_name
        for definition in
        VENTILATOR_PARAMETER_DEFINITIONS
    }


# =========================================================
# Numerical parameter mappings
# =========================================================

@pytest.mark.parametrize(
    "code,source_name,field,unit_code",
    [
        (
            "152490",
            "VENTILATOR_MEASURED",
            "respiratory_rate_measured",
            "264928",
        ),
        (
            "16928802",
            "VENTILATOR_SETTING",
            "respiratory_rate_set",
            "264928",
        ),
        (
            "152196",
            "VENTILATOR_MEASURED",
            "fio2_measured",
            "262688",
        ),
        (
            "16930360",
            "VENTILATOR_SETTING",
            "fio2_set",
            "262688",
        ),
        (
            "151976",
            "VENTILATOR_MEASURED",
            "peep_measured",
            "266048",
        ),
        (
            "16929192",
            "VENTILATOR_SETTING",
            "peep_set",
            "266048",
        ),
        (
            "151817",
            "VENTILATOR_MEASURED",
            "peak_pressure",
            "266048",
        ),
    ],
)
def test_numeric_parameter_mapping(
    code,
    source_name,
    field,
    unit_code,
):

    source = resolve_observation_source(
        "MDC",
        code,
        f"1.13.1.{code}",
    )

    assert source is not None

    assert source.source == source_name

    definition = resolve_ventilator_parameter(
        "MDC",
        code,
        source_name,
    )

    assert definition is not None

    assert definition.field_name == field

    assert definition.target_unit == (
        "MDC",
        unit_code,
    )

    assert definition.accepted_value_types == (
        "NM",
    )

    assert definition.allow_unit_conversion is False


# =========================================================
# Prevent substitution between settings and measurements
# =========================================================

@pytest.mark.parametrize(
    "code,wrong_source",
    [
        ("152490", "VENTILATOR_SETTING"),
        ("16928802", "VENTILATOR_MEASURED"),
        ("152196", "VENTILATOR_SETTING"),
        ("16930360", "VENTILATOR_MEASURED"),
        ("151976", "VENTILATOR_SETTING"),
        ("16929192", "VENTILATOR_MEASURED"),
        ("151817", "VENTILATOR_SETTING"),
    ],
)
def test_wrong_source_rejected(
    code,
    wrong_source,
):

    assert resolve_ventilator_parameter(
        "MDC",
        code,
        wrong_source,
    ) is None


# =========================================================
# Unknown or unrelated containment paths
# =========================================================

@pytest.mark.parametrize(
    "code,path",
    [
        ("152490", "1.14.1.152490"),
        ("152196", "1.8.1.152196"),
        ("151817", "1.11.1.151817"),
        ("151976", "1.14.1.151976"),
        ("16929192", "2.13.1.16929192"),
        ("184352", "1.14.3.184352"),
        ("184352", "1.13.1.184352"),
    ],
)
def test_unverified_ventilator_paths(
    code,
    path,
):

    source = resolve_observation_source(
        "MDC",
        code,
        path,
    )

    if source is not None:

        assert source.source not in {
            "VENTILATOR_MEASURED",
            "VENTILATOR_SETTING",
            "VENTILATOR_MODE",
        }


def test_anesthesia_rr_source_corrected():

    source = resolve_observation_source(
        "MDC",
        "151562",
        "1.14.1.151562",
    )

    assert source is not None

    assert source.source == (
        "ANESTHESIA_RESPIRATORY_RATE"
    )

    assert resolve_ventilator_parameter(
        "MDC",
        "151562",
        source.source,
    ) is None


# =========================================================
# FiO2 unit restrictions
# =========================================================

def test_fio2_percentage_only():

    definition = resolve_ventilator_parameter(
        "MDC",
        "152196",
        "VENTILATOR_MEASURED",
    )

    assert definition.accepted_units == (
        ("MDC", "262688"),
    )

    assert (
        "MDC",
        "266016",
    ) not in definition.accepted_units


# =========================================================
# Ventilation mode observation identity
# =========================================================

def test_mode_source():

    source = resolve_observation_source(
        "MDC",
        "184352",
        "1.13.3.184352",
    )

    assert source is not None

    assert source.source == (
        "VENTILATOR_MODE"
    )


def test_mode_not_in_numeric_registry():

    assert resolve_ventilator_parameter(
        "MDC",
        "184352",
        "VENTILATOR_MODE",
    ) is None


# =========================================================
# Ventilation mode values
# =========================================================

@pytest.mark.parametrize(
    "definition",
    VENTILATION_MODE_DEFINITIONS,
)
def test_registered_mode_values(definition):

    assert resolve_ventilation_mode(
        definition.coding_system,
        definition.code,
        definition.text,
    ) == definition


def test_vcv_mode():

    mode = resolve_ventilation_mode(
        "99MNDRY",
        "50005",
        "MNDRY_VENT_MODE_VCV",
    )

    assert mode is not None

    assert mode.label == (
        "Volume Control Ventilation"
    )


def test_unknown_mode_rejected():

    assert resolve_ventilation_mode(
        "99MNDRY",
        "99999",
    ) is None


def test_incorrect_mode_coding_system():

    assert resolve_ventilation_mode(
        "MDC",
        "50005",
    ) is None


def test_conflicting_mode_text():

    assert resolve_ventilation_mode(
        "99MNDRY",
        "50005",
        "MNDRY_VENT_MODE_PS",
    ) is None


def test_mode_text_can_be_omitted():

    assert resolve_ventilation_mode(
        "99MNDRY",
        "50005",
    ) is not None


def test_mode_registry_immutable():

    with pytest.raises(TypeError):

        VENTILATION_MODE_REGISTRY[
            ("99MNDRY", "TEST")
        ] = None


# =========================================================
# Existing API registry compatibility
# =========================================================

def test_existing_registries_unchanged():

    assert len(
        CLINICAL_PARAMETER_DEFINITIONS
    ) == 8

    assert len(
        HEMODYNAMIC_PARAMETER_DEFINITIONS
    ) == 7


@pytest.mark.parametrize(
    "definition",
    VENTILATOR_PARAMETER_DEFINITIONS,
)
def test_ventilator_fields_not_in_existing_registries(
    definition,
):

    for source in definition.accepted_sources:

        arguments = (
            definition.coding_system,
            definition.observation_code,
            source,
        )

        assert resolve_clinical_parameter(
            *arguments
        ) is None

        assert resolve_hemodynamic_parameter(
            *arguments
        ) is None

def test_ventilator_cpap_code():
    mode = resolve_ventilation_mode(
        "99MNDRY",
        "50064",
        "MNDRY_VENT_MODE_CPAP",
    )

    assert mode is not None
    assert mode.label == "CPAP"

def test_anesthesia_cpap_code_excluded():

    assert resolve_ventilation_mode(
        "99MNDRY",
        "50014",
        "MNDRY_VENT_MODE_CPAP",
    ) is None