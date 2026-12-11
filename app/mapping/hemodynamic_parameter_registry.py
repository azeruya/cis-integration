
from typing import Optional

from app.mapping.clinical_parameter_registry import (
    ClinicalParameterDefinition,
    build_parameter_registry,
    MMHG,
)


# =========================================================
# Hemodynamic parameter definitions
#
# Separate from the basic monitor parameter registry.
#
# References:
# Mindray eGateway HL7 Reference Manual v35.0
# Section 5.1 — Parameters
# =========================================================

HEMODYNAMIC_PARAMETER_DEFINITIONS = (

    # -----------------------------------------------------
    # Generic invasive blood pressure
    # -----------------------------------------------------

    ClinicalParameterDefinition(
        field_name="ibp_systolic",
        category="hemodynamics",
        observation_code="150017",
        observation_text="MDC_PRESS_BLD_SYS",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=(
            "IBP_CHANNEL_1",
            "IBP_CHANNEL_2",
        ),
        accepted_units=(MMHG,),
        target_unit=MMHG,
    ),

    ClinicalParameterDefinition(
        field_name="ibp_diastolic",
        category="hemodynamics",
        observation_code="150018",
        observation_text="MDC_PRESS_BLD_DIA",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=(
            "IBP_CHANNEL_1",
            "IBP_CHANNEL_2",
        ),
        accepted_units=(MMHG,),
        target_unit=MMHG,
    ),

    ClinicalParameterDefinition(
        field_name="ibp_mean",
        category="hemodynamics",
        observation_code="150019",
        observation_text="MDC_PRESS_BLD_MEAN",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=(
            "IBP_CHANNEL_1",
            "IBP_CHANNEL_2",
        ),
        accepted_units=(MMHG,),
        target_unit=MMHG,
    ),

    # -----------------------------------------------------
    # Specifically identified arterial blood pressure
    # -----------------------------------------------------

    ClinicalParameterDefinition(
        field_name="arterial_systolic",
        category="hemodynamics",
        observation_code="150037",
        observation_text="MDC_PRESS_BLD_ART_ABP_SYS",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=(
            "ART_CHANNEL_1",
            "ART_CHANNEL_2",
        ),
        accepted_units=(MMHG,),
        target_unit=MMHG,
    ),

    ClinicalParameterDefinition(
        field_name="arterial_diastolic",
        category="hemodynamics",
        observation_code="150038",
        observation_text="MDC_PRESS_BLD_ART_ABP_DIA",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=(
            "ART_CHANNEL_1",
            "ART_CHANNEL_2",
        ),
        accepted_units=(MMHG,),
        target_unit=MMHG,
    ),

    ClinicalParameterDefinition(
        field_name="arterial_mean",
        category="hemodynamics",
        observation_code="150039",
        observation_text="MDC_PRESS_BLD_ART_ABP_MEAN",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=(
            "ART_CHANNEL_1",
            "ART_CHANNEL_2",
        ),
        accepted_units=(MMHG,),
        target_unit=MMHG,
    ),

    # -----------------------------------------------------
    # End-tidal carbon dioxide
    #
    # Initial normalized representation: mmHg.
    #
    # Percentage-based measurements are preserved
    # by ingestion but are not converted implicitly.
    # -----------------------------------------------------

    ClinicalParameterDefinition(
        field_name="etco2",
        category="hemodynamics",
        observation_code="151708",
        observation_text="MDC_CONC_AWAY_CO2_ET",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=(
            "CAPNOGRAPHY_ETCO2",
        ),
        accepted_units=(MMHG,),
        target_unit=MMHG,
    ),
)


# =========================================================
# Immutable hemodynamic registry
# =========================================================

HEMODYNAMIC_PARAMETER_REGISTRY = (
    build_parameter_registry(
        HEMODYNAMIC_PARAMETER_DEFINITIONS
    )
)


HEMODYNAMIC_FIELDS = tuple(

    definition.field_name

    for definition in
    HEMODYNAMIC_PARAMETER_DEFINITIONS
)


# =========================================================
# Hemodynamic parameter lookup
# =========================================================

def resolve_hemodynamic_parameter(
    coding_system,
    observation_code,
    measurement_source,
) -> Optional[ClinicalParameterDefinition]:

    if not all(
        isinstance(value, str)

        for value in (
            coding_system,
            observation_code,
            measurement_source,
        )
    ):

        return None

    return HEMODYNAMIC_PARAMETER_REGISTRY.get(
        (
            coding_system,
            observation_code,
            measurement_source,
        )
    )
