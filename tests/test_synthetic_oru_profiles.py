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

from app.mapping.clinical_parameter_mapper import (
    map_clinical_numeric_value,
)

from app.observations.value_interpreter import (
    prepare_decoded_observation,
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
        "151578",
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

    assert parsed is not None

    mapped = {}

    delimiters = parsed[
        "metadata"
    ]["delimiters"]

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

        decoded_fields = prepare_decoded_observation(
            observation,
            delimiters,
        )

        record = {

            "observation_id": index,

            "observation_code": (
                identifier["identifier"]
            ),

            "observation_text": (
                identifier["text"]
            ),

            "coding_system": (
                identifier["coding_system"]
            ),

            "sub_id": observation["sub_id"],

            "value_type": observation["value_type"],

            "value_raw": observation["value"],

            "value_numeric": parse_numeric_value(
                observation["value"],
                observation["value_type"],
            ),

            "units_code": units["identifier"],

            "units_text": units["text"],

            "units_coding_system": (
                units["coding_system"]
            ),

            "result_status": observation["status"],

            "observed_at": parse_hl7_timestamp(
                observation["timestamp"]
            ),

            "equipment_instance_id": (
                observation.get(
                    "resolved_equipment_instance_id"
                )
            ),

            **decoded_fields,
        }

        result = map_clinical_numeric_value(
            record
        )

        assert result is not None, (
            f"Failed to map observation: "
            f"{identifier['identifier']}, "
            f"sub_id={record['sub_id']}"
        )

        mapped[result.field_name] = result

    assert set(mapped) == {
        "heart_rate",
        "spo2",
        "respiratory_rate",
        "systolic_bp",
        "diastolic_bp",
        "mean_arterial_pressure",
        "temperature",
        "cvp",
    }

    assert len(mapped) == 8

    assert (
        mapped["respiratory_rate"]
        .definition.observation_code
        == "151578"
    )

    assert (
        mapped["respiratory_rate"]
        .measurement_source
        == "THORACIC_RESPIRATION"
    )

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