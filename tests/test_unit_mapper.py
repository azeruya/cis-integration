
from decimal import Decimal

import pytest

from app.mapping.unit_mapper import (
    UNIT_REGISTRY,
    UNIT_CONVERSIONS,
    resolve_unit,
    normalize_numeric_value,
)


# =========================================================
# Unit registry
# =========================================================

@pytest.mark.parametrize(
    "code,text,display",
    [
        (
            "264864",
            "MDC_DIM_BEAT_PER_MIN",
            "bpm",
        ),
        (
            "264928",
            "MDC_DIM_RESP_PER_MIN",
            "breaths/min",
        ),
        (
            "262688",
            "MDC_DIM_PERCENT",
            "%",
        ),
        (
            "266016",
            "MDC_DIM_MMHG",
            "mmHg",
        ),
        (
            "268192",
            "MDC_DIM_DEGC",
            "Cel",
        ),
        (
            "266560",
            "MDC_DIM_FAHR",
            "[degF]",
        ),
        (
            "266048",
            "MDC_DIM_CM_H2O",
            "cmH2O",
        ),
        (
            "262656",
            "MDC_DIM_DIMLESS",
            "1",
        ),
    ],
)
def test_recognized_units(
    code,
    text,
    display,
):

    result = resolve_unit(
        "MDC",
        code,
        text,
    )

    assert result is not None

    assert result.code == code

    assert result.text == text

    assert result.display_unit == display


@pytest.mark.parametrize(
    "text",
    [None, ""],
)
def test_missing_unit_description(text):

    result = resolve_unit(
        "MDC",
        "266016",
        text,
    )

    assert result is not None

    assert result.display_unit == "mmHg"


@pytest.mark.parametrize(
    "system,code,text",
    [
        ("99MNDRY", "266016", "MDC_DIM_MMHG"),

        ("MDC", "999999", None),

        (None, "266016", "MDC_DIM_MMHG"),

        ("", "266016", "MDC_DIM_MMHG"),

        ("MDC", None, "MDC_DIM_MMHG"),

        ("MDC", "", "MDC_DIM_MMHG"),

        ("MDC", 266016, "MDC_DIM_MMHG"),

        ("mdc", "266016", "MDC_DIM_MMHG"),

        ("MDC", "266016 ", "MDC_DIM_MMHG"),

        ("MDC", "266016", "MDC_DIM_CM_H2O"),

        ("MDC", "266016", "mmHg"),

        ("MDC", "266016", " MDC_DIM_MMHG"),

        ("MDC", "266016", " "),
    ],
)
def test_unrecognized_units(
    system,
    code,
    text,
):

    assert resolve_unit(
        system,
        code,
        text,
    ) is None


# =========================================================
# Numeric values requiring no conversion
# =========================================================

@pytest.mark.parametrize(
    "code,value",
    [
        ("264864", "80"),

        ("264928", "20"),

        ("262688", "98"),

        ("266016", "120"),

        ("268192", "36.8"),

        ("266560", "98.6"),

        ("266048", "5"),

        ("262656", "1"),
    ],
)
def test_same_unit_normalization(
    code,
    value,
):

    result = normalize_numeric_value(
        Decimal(value),

        coding_system="MDC",

        unit_code=code,

        target_coding_system="MDC",

        target_unit_code=code,
    )

    assert result is not None

    assert result.value == Decimal(value)

    assert result.original_value == (
        Decimal(value)
    )

    assert result.converted is False

    assert result.original_unit == result.unit


# =========================================================
# Temperature conversion
# =========================================================

@pytest.mark.parametrize(
    "fahrenheit,celsius",
    [
        ("98.6", "37"),

        ("32", "0"),

        ("212", "100"),

        ("104", "40"),

        ("95", "35"),

        ("-40", "-40"),

        ("100.4", "38"),
    ],
)
def test_fahrenheit_to_celsius(
    fahrenheit,
    celsius,
):

    result = normalize_numeric_value(
        Decimal(fahrenheit),

        coding_system="MDC",

        unit_code="266560",

        unit_text="MDC_DIM_FAHR",

        target_coding_system="MDC",

        target_unit_code="268192",

        allow_conversion=True,
    )

    assert result is not None

    assert result.converted is True

    assert result.value == Decimal(celsius)

    assert result.original_value == (
        Decimal(fahrenheit)
    )

    assert result.original_unit.code == (
        "266560"
    )

    assert result.unit.code == "268192"


def test_fractional_temperature_conversion():

    result = normalize_numeric_value(
        Decimal("99"),

        coding_system="MDC",

        unit_code="266560",

        target_coding_system="MDC",

        target_unit_code="268192",

        allow_conversion=True,
    )

    assert result is not None

    assert result.converted is True

    assert result.value.quantize(
        Decimal("0.0001")
    ) == Decimal("37.2222")


def test_conversion_requires_explicit_permission():

    result = normalize_numeric_value(
        Decimal("98.6"),

        coding_system="MDC",

        unit_code="266560",

        target_coding_system="MDC",

        target_unit_code="268192",
    )

    assert result is None


# =========================================================
# Unsupported conversions
# =========================================================

@pytest.mark.parametrize(
    "source_code,target_code",
    [
        # Different measurement dimensions.
        ("264864", "264928"),

        ("262688", "262656"),

        ("266016", "268192"),

        ("268192", "264864"),

        # Same dimension, but conversion is
        # not explicitly implemented.
        ("266016", "266048"),

        ("266048", "266016"),

        ("268192", "266560"),
    ],
)
def test_unsupported_conversions(
    source_code,
    target_code,
):

    result = normalize_numeric_value(
        Decimal("80"),

        coding_system="MDC",

        unit_code=source_code,

        target_coding_system="MDC",

        target_unit_code=target_code,

        allow_conversion=True,
    )

    assert result is None


# =========================================================
# Invalid numeric representations
# =========================================================

@pytest.mark.parametrize(
    "value",
    [
        None,

        80,

        80.0,

        "80",

        Decimal("NaN"),

        Decimal("Infinity"),

        Decimal("-Infinity"),
    ],
)
def test_invalid_numeric_values(value):

    result = normalize_numeric_value(
        value,

        coding_system="MDC",

        unit_code="266016",

        target_coding_system="MDC",

        target_unit_code="266016",
    )

    assert result is None


# =========================================================
# Invalid source and target identities
# =========================================================

def test_invalid_source_unit():

    result = normalize_numeric_value(
        Decimal("80"),

        coding_system="99MNDRY",

        unit_code="266016",

        target_coding_system="MDC",

        target_unit_code="266016",
    )

    assert result is None


def test_invalid_target_unit():

    result = normalize_numeric_value(
        Decimal("80"),

        coding_system="MDC",

        unit_code="266016",

        target_coding_system="99MNDRY",

        target_unit_code="266016",
    )

    assert result is None


def test_conflicting_unit_description():

    result = normalize_numeric_value(
        Decimal("80"),

        coding_system="MDC",

        unit_code="266016",

        unit_text="MDC_DIM_DEGC",

        target_coding_system="MDC",

        target_unit_code="266016",
    )

    assert result is None


# =========================================================
# Registry integrity
# =========================================================

def test_unit_registry_size():

    assert len(UNIT_REGISTRY) == 8


def test_unit_registry_is_immutable():

    with pytest.raises(TypeError):

        UNIT_REGISTRY[
            ("MDC", "999999")
        ] = None


def test_conversion_registry_is_immutable():

    with pytest.raises(TypeError):

        UNIT_CONVERSIONS[
            (
                ("MDC", "999999"),
                ("MDC", "999998"),
            )
        ] = None


def test_normalize_temperature_from_parsed_hl7():

    from app.integration.parser import (
        parse_hl7_message,
    )

    from app.observations.value_interpreter import (
        interpret_observation_value,
    )

    message = "\r".join([

        (
            "MSH|^~\\&|Mindray|HOSPITAL01"
            "|CIS|HOSPITAL01|20261209090000+0700"
            "||ORU^R01^ORU_R01|UNIT001|T|2.6"
        ),

        "PID|||TEST001^^^HOSPITAL01^PI||Synthetic^Patient",

        "PV1||I|ICU^ROOM01^BED01",

        (
            "OBR|1|||182777000^monitoring of patient"
            "^SCT|||20261209090000+0700"
        ),

        (
            "OBX|1|NM|150344^MDC_TEMP^MDC"
            "|1.2.1.150344"
            "|98.6"
            "|266560^MDC_DIM_FAHR^MDC"
            "|||||R|||20261209090000+0700"
        ),

    ]) + "\r"

    parsed = parse_hl7_message(message)

    assert parsed is not None

    observation = parsed[
        "observation_groups"
    ][0]["observations"][0]

    decoded = interpret_observation_value(
        observation,

        parsed["metadata"]["delimiters"],
    )

    assert decoded.status == "decoded"

    assert decoded.value == Decimal("98.6")

    units = observation["unit_components"]

    result = normalize_numeric_value(
        decoded.value,

        coding_system=units["coding_system"],

        unit_code=units["identifier"],

        unit_text=units["text"],

        target_coding_system="MDC",

        target_unit_code="268192",

        allow_conversion=True,
    )

    assert result is not None

    assert result.value == Decimal("37")

    assert result.converted is True

    assert result.original_unit.code == (
        "266560"
    )

    assert result.unit.code == "268192"

    # The original parsed observation remains intact.

    assert observation["value"] == "98.6"

    assert observation[
        "unit_components"
    ]["identifier"] == "266560"
