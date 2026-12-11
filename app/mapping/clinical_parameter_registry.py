
from dataclasses import dataclass
from types import MappingProxyType
from typing import Optional, Tuple

from app.mapping.unit_mapper import (
    UNIT_REGISTRY,
    UNIT_CONVERSIONS,
)

from app.mapping.observation_source_mapper import (
    OBSERVATION_SOURCE_REGISTRY,
)


# =========================================================
# Clinical parameter definition
# =========================================================

UnitKey = Tuple[str, str]


@dataclass(frozen=True)
class ClinicalParameterDefinition:

    field_name: str

    category: str

    observation_code: str

    observation_text: str

    coding_system: str

    accepted_value_types: Tuple[str, ...]

    accepted_sources: Tuple[str, ...]

    accepted_units: Tuple[UnitKey, ...]

    target_unit: Optional[UnitKey]

    allow_unit_conversion: bool = False


# =========================================================
# Measurement unit identifiers
# =========================================================

BPM = ("MDC", "264864")

RESP_PER_MIN = ("MDC", "264928")

PERCENT = ("MDC", "262688")

MMHG = ("MDC", "266016")

CELSIUS = ("MDC", "268192")

FAHRENHEIT = ("MDC", "266560")


# =========================================================
# Basic clinical parameter definitions
# =========================================================

CLINICAL_PARAMETER_DEFINITIONS = (

    ClinicalParameterDefinition(
        field_name="heart_rate",
        category="monitor",
        observation_code="147842",
        observation_text="MDC_ECG_HEART_RATE",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=("ECG_HEART_RATE",),
        accepted_units=(BPM,),
        target_unit=BPM,
    ),

    ClinicalParameterDefinition(
        field_name="spo2",
        category="monitor",
        observation_code="150456",
        observation_text="MDC_PULS_OXIM_SAT_O2",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=("PULSE_OXIMETRY",),
        accepted_units=(PERCENT,),
        target_unit=PERCENT,
    ),

    ClinicalParameterDefinition(
        field_name="respiratory_rate",
        category="monitor",
        observation_code="151578",
        observation_text="MDC_TTHOR_RESP_RATE",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=("THORACIC_RESPIRATION",),
        accepted_units=(RESP_PER_MIN,),
        target_unit=RESP_PER_MIN,
    ),

    ClinicalParameterDefinition(
        field_name="systolic_bp",
        category="monitor",
        observation_code="150021",
        observation_text="MDC_PRESS_BLD_NONINV_SYS",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=("NIBP_INDIVIDUAL",),
        accepted_units=(MMHG,),
        target_unit=MMHG,
    ),

    ClinicalParameterDefinition(
        field_name="diastolic_bp",
        category="monitor",
        observation_code="150022",
        observation_text="MDC_PRESS_BLD_NONINV_DIA",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=("NIBP_INDIVIDUAL",),
        accepted_units=(MMHG,),
        target_unit=MMHG,
    ),

    ClinicalParameterDefinition(
        field_name="mean_arterial_pressure",
        category="monitor",
        observation_code="150023",
        observation_text="MDC_PRESS_BLD_NONINV_MEAN",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=("NIBP_INDIVIDUAL",),
        accepted_units=(MMHG,),
        target_unit=MMHG,
    ),

    ClinicalParameterDefinition(
        field_name="temperature",
        category="monitor",
        observation_code="150344",
        observation_text="MDC_TEMP",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=(
            "TEMPERATURE_PROBE_1",
            "TEMPERATURE_PROBE_2",
            "TEMPERATURE_PROBE_3",
            "TEMPERATURE_PROBE_4",
            "TEMPERATURE_SPOT_CHECK",
        ),
        accepted_units=(
            CELSIUS,
            FAHRENHEIT,
        ),
        target_unit=CELSIUS,
        allow_unit_conversion=True,
    ),

    ClinicalParameterDefinition(
        field_name="cvp",
        category="monitor",
        observation_code="150087",
        observation_text="MDC_PRESS_BLD_VEN_CENT_MEAN",
        coding_system="MDC",
        accepted_value_types=("NM",),
        accepted_sources=("CVP_DIRECT",),
        accepted_units=(MMHG,),
        target_unit=MMHG,
    ),

)


# =========================================================
# Registry integrity validation
# =========================================================

def validate_parameter_definition(definition):

    if not definition.field_name:
        raise ValueError("Missing field name")

    if not definition.category:
        raise ValueError("Missing category")

    if not definition.accepted_value_types:
        raise ValueError("Missing value types")

    if not definition.accepted_sources:
        raise ValueError("Missing measurement sources")

    supported_types = {
        "NM",
        "ST",
        "CNE",
        "CWE",
        "SN",
    }

    if not set(
        definition.accepted_value_types
    ).issubset(supported_types):

        raise ValueError("Unsupported value type")

    registered_sources = {
        source.source

        for key, source
        in OBSERVATION_SOURCE_REGISTRY.items()

        if key[:2] == (
            definition.coding_system,
            definition.observation_code,
        )
    }

    if not set(
        definition.accepted_sources
    ).issubset(registered_sources):

        raise ValueError(
            f"Unregistered measurement source: "
            f"{definition.field_name}"
        )

    for unit in definition.accepted_units:

        if unit not in UNIT_REGISTRY:

            raise ValueError(
                f"Unknown accepted unit: {unit}"
            )

    if definition.target_unit is not None:

        if definition.target_unit not in UNIT_REGISTRY:

            raise ValueError(
                "Unknown target unit"
            )

        if (
            definition.target_unit
            not in definition.accepted_units
        ):

            raise ValueError(
                "Target unit must be an accepted unit"
            )

        for unit in definition.accepted_units:

            if unit == definition.target_unit:
                continue

            if not definition.allow_unit_conversion:

                raise ValueError(
                    "Alternative unit requires "
                    "explicit conversion permission"
                )

            conversion_key = (
                unit,
                definition.target_unit,
            )

            if conversion_key not in UNIT_CONVERSIONS:

                raise ValueError(
                    "Missing required unit conversion"
                )

    elif definition.accepted_units:

        raise ValueError(
            "Accepted units require a target unit"
        )

    if (
        "NM" in definition.accepted_value_types
        and definition.target_unit is None
    ):

        raise ValueError(
            "Numeric parameters require a target unit"
        )


# =========================================================
# Build immutable registry
# =========================================================

def build_parameter_registry(definitions):

    registry = {}

    for definition in definitions:

        validate_parameter_definition(
            definition
        )

        key = (
            definition.coding_system,
            definition.observation_code,
        )

        for source in definition.accepted_sources:

            source_key = (
                *key,
                source,
            )

            if source_key in registry:

                raise ValueError(
                    f"Duplicate parameter mapping: "
                    f"{source_key}"
                )

            registry[source_key] = definition

    return MappingProxyType(registry)


CLINICAL_PARAMETER_REGISTRY = (
    build_parameter_registry(
        CLINICAL_PARAMETER_DEFINITIONS
    )
)


# =========================================================
# Parameter lookup
# =========================================================

def resolve_clinical_parameter(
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

    return CLINICAL_PARAMETER_REGISTRY.get(
        (
            coding_system,
            observation_code,
            measurement_source,
        )
    )


def get_parameter_definitions(category=None):

    if category is None:

        return CLINICAL_PARAMETER_DEFINITIONS

    return tuple(

        definition

        for definition
        in CLINICAL_PARAMETER_DEFINITIONS

        if definition.category == category
    )
