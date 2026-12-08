import pytest

from decimal import Decimal

from scripts.send_test_oru import (
    build_oru_message,
)

from app.integration.parser import (
    parse_hl7_message,
)

from app.integration.observation_repository import (
    parse_numeric_value,
)

from app.integration.timestamp_utils import (
    parse_hl7_timestamp,
)

from app.mapping.observation_mapper import (
    map_observation,
    SUPPORTED_FIELDS,
)


def build_test_message(**kwargs):

    return build_oru_message(
        control_id="SYNTHETIC-PROFILE-001",
        observation_time="20261207090000+0700",
        bed="BED01",
        **kwargs,
    )


def test_default_profile_remains_unchanged():

    payload = build_test_message()

    parsed = parse_hl7_message(payload)

    assert parsed is not None

    assert len(
        parsed["observation_groups"]
    ) == 1

    observations = parsed["observations"]

    assert len(observations) == 3

    codes = {
        observation[
            "observation_id_components"
        ]["identifier"]

        for observation in observations
    }

    assert codes == {
        "147842",
        "150456",
        "151562",
    }


def test_icu_profile_contains_eight_measurements():

    payload = build_test_message(
        profile="icu"
    )

    parsed = parse_hl7_message(payload)

    assert parsed is not None

    assert len(
        parsed["observations"]
    ) == 8


def test_invalid_profile_rejected():

    with pytest.raises(
        ValueError,
        match="Unsupported synthetic",
    ):

        build_test_message(
            profile="unknown"
        )


def test_all_icu_measurements_can_be_mapped():

    payload = build_test_message(
        profile="icu"
    )

    parsed = parse_hl7_message(payload)

    mapped = {}

    for index, observation in enumerate(
        parsed["observations"],
        start=1,
    ):

        identifier = observation[
            "observation_id_components"
        ]

        units = observation[
            "unit_components"
        ]

        record = {

            "observation_id": index,

            "observation_code": (
                identifier["identifier"]
            ),

            "coding_system": (
                identifier["coding_system"]
            ),

            "value_type": (
                observation["value_type"]
            ),

            "value_numeric": parse_numeric_value(
                observation["value"],
                observation["value_type"],
            ),

            "units_code": units["identifier"],

            "units_text": units["text"],

            "result_status": observation["status"],

            "observed_at": parse_hl7_timestamp(
                observation["timestamp"]
            ),
        }

        result = map_observation(record)

        assert result is not None

        assert result.field_name not in mapped

        mapped[result.field_name] = (
            result.value
        )

    assert set(mapped) == set(
        SUPPORTED_FIELDS
    )

    assert mapped == {

        "heart_rate": Decimal("80"),

        "spo2": Decimal("98"),

        "respiratory_rate": Decimal("18"),

        "systolic_bp": Decimal("120"),

        "diastolic_bp": Decimal("78"),

        "mean_arterial_pressure": Decimal("92"),

        "temperature": Decimal("36.8"),

        "cvp": Decimal("8"),
    }

@pytest.mark.parametrize(
    "status",
    ["F", "R", "X"],
)
def test_synthetic_result_status_profile(status):

    payload = build_test_message(
        profile="icu",
        result_status=status,
    )

    parsed = parse_hl7_message(payload)

    assert parsed is not None

    assert len(parsed["observations"]) == 8

    for observation in parsed["observations"]:

        assert observation["status"] == status

        if status == "X":

            assert not observation["value"]


def test_invalid_synthetic_result_status_rejected():

    with pytest.raises(
        ValueError,
        match="Unsupported synthetic result status",
    ):

        build_test_message(
            profile="icu",
            result_status="INVALID",
        )