
import pytest

from app.mapping.observation_source_mapper import (
    resolve_observation_source,
    resolve_record_source,
    OBSERVATION_SOURCE_REGISTRY,
)


# =========================================================
# Heart rate sources
# =========================================================

@pytest.mark.parametrize(
    "sub_id,expected_source",
    [
        (
            "1.7.4.147842",
            "ECG_HEART_RATE",
        ),
        (
            "1.1.9.147842",
            "NIBP_HEART_RATE",
        ),
    ],
)
def test_heart_rate_sources(
    sub_id,
    expected_source,
):

    result = resolve_observation_source(
        "MDC",
        "147842",
        sub_id,
    )

    assert result is not None

    assert result.source == expected_source


# =========================================================
# Individual and averaged NIBP
# =========================================================

@pytest.mark.parametrize(
    "code",
    [
        "150021",
        "150022",
        "150023",
    ],
)
def test_individual_nibp(code):

    result = resolve_observation_source(
        "MDC",
        code,
        f"1.1.9.{code}",
    )

    assert result is not None

    assert result.source == "NIBP_INDIVIDUAL"

    assert result.category == "NIBP"


@pytest.mark.parametrize(
    "code",
    [
        "150021",
        "150022",
        "150023",
    ],
)
@pytest.mark.parametrize(
    "channel",
    range(14, 20),
)
def test_average_nibp(
    code,
    channel,
):

    result = resolve_observation_source(
        "MDC",
        code,
        f"1.1.{channel}.{code}",
    )

    assert result is not None

    assert result.source == (
        f"NIBP_AVERAGE_{channel - 13}"
    )

    assert result.category == "NIBP_AVERAGE"


# =========================================================
# Temperature channels
# =========================================================

@pytest.mark.parametrize(
    "channel,expected_source",
    [
        ("1", "TEMPERATURE_PROBE_1"),
        ("2", "TEMPERATURE_PROBE_2"),
        ("3", "TEMPERATURE_PROBE_3"),
        ("5", "TEMPERATURE_SPOT_CHECK"),
        ("6", "TEMPERATURE_PROBE_4"),
    ],
)
def test_temperature_sources(
    channel,
    expected_source,
):

    result = resolve_observation_source(
        "MDC",
        "150344",
        f"1.2.{channel}.150344",
    )

    assert result is not None

    assert result.source == expected_source

    assert result.category == "TEMPERATURE"


# =========================================================
# Oxygenation and respiration
# =========================================================

@pytest.mark.parametrize(
    "code,sub_id,expected_source",
    [
        (
            "150456",
            "1.3.1.150456",
            "PULSE_OXIMETRY",
        ),
        (
            "151578",
            "1.7.1.151578",
            "THORACIC_RESPIRATION",
        ),
        (
            "151562",
            "1.14.1.151562",
            "ANESTHESIA_RESPIRATORY_RATE",
        ),
        (
            "151562",
            "1.33.1.151562",
            "SPOT_RESPIRATORY_RATE",
        ),
    ],
)
def test_respiratory_sources(
    code,
    sub_id,
    expected_source,
):

    result = resolve_observation_source(
        "MDC",
        code,
        sub_id,
    )

    assert result is not None

    assert result.source == expected_source


# =========================================================
# Unsupported or ambiguous source combinations
# =========================================================

@pytest.mark.parametrize(
    "coding_system,code,sub_id",
    [
        # Incorrect coding system
        (
            "99MNDRY",
            "147842",
            "1.7.4.147842",
        ),

        # Unknown channel
        (
            "MDC",
            "147842",
            "1.99.99.147842",
        ),

        # Missing containment
        (
            "MDC",
            "147842",
            None,
        ),

        # Malformed containment
        (
            "MDC",
            "147842",
            "INVALID",
        ),

        # Metric mismatch
        (
            "MDC",
            "147842",
            "1.7.4.150344",
        ),

        # Additional facet
        (
            "MDC",
            "147842",
            "1.7.4.147842.2",
        ),

        # Unknown equipment-system profile
        (
            "MDC",
            "147842",
            "4.7.4.147842",
        ),

        # Temperature difference is a separate metric
        (
            "MDC",
            "150344",
            "1.2.4.150344",
        ),

        # Missing coding system
        (
            None,
            "147842",
            "1.7.4.147842",
        ),

        # Incorrect case
        (
            "mdc",
            "147842",
            "1.7.4.147842",
        ),

        # Unsupported code
        (
            "MDC",
            "999999",
            "1.7.4.999999",
        ),

        # Structural containment
        (
            "MDC",
            "147842",
            "1.7.4.0",
        ),
    ],
)
def test_unknown_source_remains_unresolved(
    coding_system,
    code,
    sub_id,
):

    assert resolve_observation_source(
        coding_system,
        code,
        sub_id,
    ) is None


# =========================================================
# Database-record compatibility
# =========================================================

def test_resolve_source_from_record():

    record = {
        "coding_system": "MDC",
        "observation_code": "150021",
        "sub_id": "1.1.14.150021",
    }

    result = resolve_record_source(record)

    assert result is not None

    assert result.source == "NIBP_AVERAGE_1"


def test_resolve_source_from_incomplete_record():

    assert resolve_record_source({
        "observation_code": "150021",
    }) is None


def test_registry_size():

    assert len(
        OBSERVATION_SOURCE_REGISTRY
    ) == 54


def test_registry_is_immutable():

    with pytest.raises(TypeError):

        OBSERVATION_SOURCE_REGISTRY[
            ("MDC", "TEST", "1.1.1")
        ] = None


def test_source_mapping_from_parsed_hl7():

    from app.integration.parser import (
        parse_hl7_message,
    )

    from tests.test_equipment_resolver import (
        build_obx,
    )

    message = "\r".join([
        (
            "MSH|^~\\&|Mindray|HOSPITAL01"
            "|CIS|HOSPITAL01|20261209090000+0700"
            "||ORU^R01^ORU_R01|SOURCE001|T|2.6"
        ),

        "PID|||TEST001^^^HOSPITAL01^PI||Synthetic^Patient",

        "PV1||I|ICU^ROOM01^BED01",

        (
            "OBR|1|||182777000^monitoring of patient"
            "^SCT|||20261209090000+0700"
        ),

        build_obx(
            1,
            "1.7.4.147842",
            "147842^MDC_ECG_HEART_RATE^MDC",
            value="80",
            value_type="NM",
        ),

        build_obx(
            2,
            "1.1.9.147842",
            "147842^MDC_ECG_HEART_RATE^MDC",
            value="82",
            value_type="NM",
        ),

        build_obx(
            3,
            "1.1.9.150021",
            "150021^MDC_PRESS_BLD_NONINV_SYS^MDC",
            value="120",
            value_type="NM",
        ),

        build_obx(
            4,
            "1.1.14.150021",
            "150021^MDC_PRESS_BLD_NONINV_SYS^MDC",
            value="125",
            value_type="NM",
        ),

    ]) + "\r"

    parsed = parse_hl7_message(message)

    assert parsed is not None

    observations = parsed[
        "observation_groups"
    ][0]["observations"]

    sources = []

    for observation in observations:

        identifier = observation[
            "observation_id_components"
        ]

        result = resolve_observation_source(
            identifier["coding_system"],
            identifier["identifier"],
            observation["sub_id"],
        )

        assert result is not None

        sources.append(result.source)

    assert sources == [
        "ECG_HEART_RATE",
        "NIBP_HEART_RATE",
        "NIBP_INDIVIDUAL",
        "NIBP_AVERAGE_1",
    ]

def test_direct_cvp_source():

    result = resolve_observation_source(
        "MDC",
        "150087",
        "1.1.1.150087",
    )

    assert result is not None

    assert result.source == "CVP_DIRECT"

    assert result.category == (
        "INVASIVE_PRESSURE"
    )


def test_picco_cvp_is_not_direct_cvp():

    result = resolve_observation_source(
        "MDC",
        "150087",
        "1.1.12.150087",
    )

    assert result is None