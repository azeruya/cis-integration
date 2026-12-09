
from dataclasses import dataclass
from decimal import Decimal, localcontext
from types import MappingProxyType
from typing import Optional


# =========================================================
# Unit definitions
# Reference: Mindray eGateway HL7 Manual v35.0
# Units of Measure
# =========================================================

@dataclass(frozen=True)
class UnitDefinition:

    code: str

    text: str

    coding_system: str

    display_unit: str

    dimension: str


UNIT_DEFINITIONS = (

    UnitDefinition(
        code="264864",
        text="MDC_DIM_BEAT_PER_MIN",
        coding_system="MDC",
        display_unit="bpm",
        dimension="HEART_RATE",
    ),

    UnitDefinition(
        code="264928",
        text="MDC_DIM_RESP_PER_MIN",
        coding_system="MDC",
        display_unit="breaths/min",
        dimension="RESPIRATORY_RATE",
    ),

    UnitDefinition(
        code="262688",
        text="MDC_DIM_PERCENT",
        coding_system="MDC",
        display_unit="%",
        dimension="PERCENTAGE",
    ),

    UnitDefinition(
        code="266016",
        text="MDC_DIM_MMHG",
        coding_system="MDC",
        display_unit="mmHg",
        dimension="PRESSURE",
    ),

    UnitDefinition(
        code="268192",
        text="MDC_DIM_DEGC",
        coding_system="MDC",
        display_unit="Cel",
        dimension="TEMPERATURE",
    ),

    UnitDefinition(
        code="266560",
        text="MDC_DIM_FAHR",
        coding_system="MDC",
        display_unit="[degF]",
        dimension="TEMPERATURE",
    ),

    UnitDefinition(
        code="266048",
        text="MDC_DIM_CM_H2O",
        coding_system="MDC",
        display_unit="cmH2O",
        dimension="PRESSURE",
    ),

    UnitDefinition(
        code="262656",
        text="MDC_DIM_DIMLESS",
        coding_system="MDC",
        display_unit="1",
        dimension="DIMENSIONLESS",
    ),

)


# =========================================================
# Build immutable unit registry
# =========================================================

def build_unit_registry():

    registry = {}

    for definition in UNIT_DEFINITIONS:

        key = (
            definition.coding_system,
            definition.code,
        )

        if key in registry:

            raise ValueError(
                f"Duplicate unit definition: {key}"
            )

        registry[key] = definition

    return MappingProxyType(registry)


UNIT_REGISTRY = build_unit_registry()


# =========================================================
# Resolve unit identity
# =========================================================

def resolve_unit(
    coding_system,
    unit_code,
    unit_text=None,
) -> Optional[UnitDefinition]:

    if not isinstance(coding_system, str):
        return None

    if not isinstance(unit_code, str):
        return None

    definition = UNIT_REGISTRY.get(
        (coding_system, unit_code)
    )

    if definition is None:
        return None

    # Description is optional, but must match the
    # documented definition when supplied.

    if unit_text not in (
        None,
        "",
        definition.text,
    ):
        return None

    return definition


# =========================================================
# Normalized numeric value
# =========================================================

@dataclass(frozen=True)
class NormalizedNumericValue:

    original_value: Decimal

    original_unit: UnitDefinition

    value: Decimal

    unit: UnitDefinition

    converted: bool


# =========================================================
# Explicitly supported unit conversions
# =========================================================

CELSIUS_KEY = ("MDC", "268192")

FAHRENHEIT_KEY = ("MDC", "266560")


def fahrenheit_to_celsius(value):

    with localcontext() as context:

        context.prec = 34

        return (
            (value - Decimal("32"))
            * Decimal("5")
            / Decimal("9")
        )


UNIT_CONVERSIONS = MappingProxyType({

    (
        FAHRENHEIT_KEY,
        CELSIUS_KEY,
    ): fahrenheit_to_celsius,

})


# =========================================================
# Normalize numerical observations
# =========================================================

def normalize_numeric_value(
    value,
    *,
    coding_system,
    unit_code,
    unit_text=None,
    target_coding_system,
    target_unit_code,
    allow_conversion=False,
) -> Optional[NormalizedNumericValue]:

    """
    Validate an observation's unit and normalize
    to an explicitly requested target unit.

    Conversion must be explicitly enabled by
    the clinical parameter mapping.
    """

    if not isinstance(value, Decimal):
        return None

    if not value.is_finite():
        return None

    original_unit = resolve_unit(
        coding_system,
        unit_code,
        unit_text,
    )

    if original_unit is None:
        return None

    target_unit = resolve_unit(
        target_coding_system,
        target_unit_code,
    )

    if target_unit is None:
        return None

    original_key = (
        original_unit.coding_system,
        original_unit.code,
    )

    target_key = (
        target_unit.coding_system,
        target_unit.code,
    )

    # No conversion required.
    if original_key == target_key:

        return NormalizedNumericValue(
            original_value=value,
            original_unit=original_unit,
            value=value,
            unit=target_unit,
            converted=False,
        )

    # Dimensions must match.
    if (
        original_unit.dimension
        != target_unit.dimension
    ):
        return None

    # Conversion is opt-in.
    if allow_conversion is not True:
        return None

    converter = UNIT_CONVERSIONS.get(
        (original_key, target_key)
    )

    if converter is None:
        return None

    converted_value = converter(value)

    if not converted_value.is_finite():
        return None

    return NormalizedNumericValue(
        original_value=value,
        original_unit=original_unit,
        value=converted_value,
        unit=target_unit,
        converted=True,
    )
