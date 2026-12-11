
from app.mapping.clinical_parameter_registry import (
    ClinicalParameterDefinition,
    build_parameter_registry,
)


# =========================================================
# Supported unit identities
# =========================================================

RESPIRATIONS_PER_MINUTE = (
    "MDC",
    "264928",
)

PERCENT = (
    "MDC",
    "262688",
)

CMH2O = (
    "MDC",
    "266048",
)


# =========================================================
# Ventilator numerical parameter definitions
#
# Mindray eGateway HL7 Reference Manual v35.0
# Section 5.1, Ventilator parameter definitions
# =========================================================

VENTILATOR_PARAMETER_DEFINITIONS = (

    # -----------------------------------------------------
    # Measured total respiratory frequency
    # -----------------------------------------------------

    ClinicalParameterDefinition(
        field_name="respiratory_rate_measured",
        category="ventilator",
        observation_code="152490",
        observation_text="MDC_VENT_RESP_BTSD_PSAZC_RATE",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=("VENTILATOR_MEASURED",),
        accepted_units=(RESPIRATIONS_PER_MINUTE,),
        target_unit=RESPIRATIONS_PER_MINUTE,
    ),

    # -----------------------------------------------------
    # Configured respiratory frequency
    # -----------------------------------------------------

    ClinicalParameterDefinition(
        field_name="respiratory_rate_set",
        category="ventilator",
        observation_code="16928802",
        observation_text="MDC_VENT_RESP_RATE_SETTING",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=("VENTILATOR_SETTING",),
        accepted_units=(RESPIRATIONS_PER_MINUTE,),
        target_unit=RESPIRATIONS_PER_MINUTE,
    ),

    # -----------------------------------------------------
    # Measured inspired oxygen
    # Percentage representation only.
    # -----------------------------------------------------

    ClinicalParameterDefinition(
        field_name="fio2_measured",
        category="ventilator",
        observation_code="152196",
        observation_text="MDC_CONC_AWAY_O2_INSP",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=("VENTILATOR_MEASURED",),
        accepted_units=(PERCENT,),
        target_unit=PERCENT,
    ),

    # -----------------------------------------------------
    # Configured inspired oxygen concentration
    # -----------------------------------------------------

    ClinicalParameterDefinition(
        field_name="fio2_set",
        category="ventilator",
        observation_code="16930360",
        observation_text="MDC_CONC_GASDLV_O2_INSP_SETTING",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=("VENTILATOR_SETTING",),
        accepted_units=(PERCENT,),
        target_unit=PERCENT,
    ),

    # -----------------------------------------------------
    # Measured PEEP
    # -----------------------------------------------------

    ClinicalParameterDefinition(
        field_name="peep_measured",
        category="ventilator",
        observation_code="151976",
        observation_text="MDC_VENT_PRESS_AWAY_END_EXP_POS",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=("VENTILATOR_MEASURED",),
        accepted_units=(CMH2O,),
        target_unit=CMH2O,
    ),

    # -----------------------------------------------------
    # Configured PEEP
    # -----------------------------------------------------

    ClinicalParameterDefinition(
        field_name="peep_set",
        category="ventilator",
        observation_code="16929192",
        observation_text="MDC_VENT_PRESS_AWAY_END_EXP_POS_SETTING",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=("VENTILATOR_SETTING",),
        accepted_units=(CMH2O,),
        target_unit=CMH2O,
    ),

    # -----------------------------------------------------
    # Measured peak airway pressure
    # -----------------------------------------------------

    ClinicalParameterDefinition(
        field_name="peak_pressure",
        category="ventilator",
        observation_code="151817",
        observation_text="MDC_PRESS_AWAY_INSP_PEAK",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=("VENTILATOR_MEASURED",),
        accepted_units=(CMH2O,),
        target_unit=CMH2O,
    ),
)


# =========================================================
# Immutable numeric parameter registry
# =========================================================

VENTILATOR_PARAMETER_REGISTRY = (
    build_parameter_registry(
        VENTILATOR_PARAMETER_DEFINITIONS
    )
)


VENTILATOR_NUMERIC_FIELDS = tuple(
    definition.field_name
    for definition in VENTILATOR_PARAMETER_DEFINITIONS
)


# =========================================================
# Measured and configured field classification
# =========================================================

VENTILATOR_MEASURED_FIELDS = (
    "respiratory_rate_measured",
    "fio2_measured",
    "peep_measured",
    "peak_pressure",
)


VENTILATOR_SETTING_FIELDS = (
    "respiratory_rate_set",
    "fio2_set",
    "peep_set",
)


VENTILATOR_FIELDS = (
    "ventilation_mode",
    *VENTILATOR_NUMERIC_FIELDS,
)


# =========================================================
# Numeric parameter lookup
# =========================================================

def resolve_ventilator_parameter(
    coding_system,
    observation_code,
    measurement_source,
):

    if not all(
        isinstance(value, str)
        for value in (
            coding_system,
            observation_code,
            measurement_source,
        )
    ):

        return None

    return VENTILATOR_PARAMETER_REGISTRY.get(
        (
            coding_system,
            observation_code,
            measurement_source,
        )
    )
