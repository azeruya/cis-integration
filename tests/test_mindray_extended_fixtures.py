
import pytest

from app.mapping.observation_source_mapper import (
    resolve_observation_source,
)

from tests.test_mindray_message_fixtures import (
    get_observations,
    get_metrics,
    observation_code,
)


FIRST_EQUIPMENT_ID = "661000049B000205"

SECOND_EQUIPMENT_ID = "661000049B000206"


# =========================================================
# Helpers
# =========================================================

def resolve_source(observation):

    identifier = observation[
        "observation_id_components"
    ]

    return resolve_observation_source(

        identifier["coding_system"],

        identifier["identifier"],

        observation["sub_id"],
    )


# =========================================================
# Fixture observation counts
# =========================================================

@pytest.mark.parametrize(
    "filename,count",
    [
        ("multiple_equipment.hl7", 5),
        ("missing_second_equipment.hl7", 4),
        ("conflicting_equipment.hl7", 4),
        ("competing_sources.hl7", 9),
    ],
)
def test_extended_fixture_counts(filename, count):

    assert len(
        get_observations(filename)
    ) == count


# =========================================================
# Independent equipment systems
# =========================================================

def test_multiple_equipment_identities():

    observations = get_observations(
        "multiple_equipment.hl7"
    )

    assert [

        observation[
            "resolved_equipment_instance_id"
        ]

        for observation in observations

    ] == [

        FIRST_EQUIPMENT_ID,

        FIRST_EQUIPMENT_ID,

        SECOND_EQUIPMENT_ID,

        SECOND_EQUIPMENT_ID,

        FIRST_EQUIPMENT_ID,
    ]


def test_multiple_equipment_resolution_statuses():

    observations = get_observations(
        "multiple_equipment.hl7"
    )

    assert [

        observation[
            "equipment_resolution_status"
        ]

        for observation in observations

    ] == [

        "explicit",

        "inherited",

        "explicit",

        "inherited",

        "inherited",
    ]


def test_equipment_system_paths_preserved():

    observations = get_observations(
        "multiple_equipment.hl7"
    )

    assert [

        observation[
            "containment_components"
        ]["system_id"]

        for observation in observations

    ] == ["1", "1", "2", "2", "1"]


def test_return_to_first_system_preserves_context():

    observations = get_observations(
        "multiple_equipment.hl7"
    )

    respiration = observations[-1]

    assert observation_code(
        respiration
    ) == "151578"

    assert respiration[
        "resolved_equipment_instance_id"
    ] == FIRST_EQUIPMENT_ID

    assert resolve_source(
        respiration
    ).source == "THORACIC_RESPIRATION"


def test_second_system_source_not_assumed():

    observations = get_observations(
        "multiple_equipment.hl7"
    )

    temperature = observations[3]

    assert temperature[
        "resolved_equipment_instance_id"
    ] == SECOND_EQUIPMENT_ID

    # Equipment is resolved, but this exact
    # clinical source path is not registered.

    assert resolve_source(
        temperature
    ) is None


# =========================================================
# No equipment inheritance across systems
# =========================================================

def test_missing_second_identity():

    observations = get_observations(
        "missing_second_equipment.hl7"
    )

    assert [

        observation[
            "equipment_resolution_status"
        ]

        for observation in observations

    ] == [

        "explicit",

        "inherited",

        "missing",

        "missing",
    ]

    assert observations[1][
        "resolved_equipment_instance_id"
    ] == FIRST_EQUIPMENT_ID

    for observation in observations[2:]:

        assert observation[
            "resolved_equipment_instance_id"
        ] is None

        assert observation[
            "resolved_equipment_identity"
        ] is None


# =========================================================
# Conflicting equipment identities
# =========================================================

def test_conflicting_equipment_invalidates_system():

    observations = get_observations(
        "conflicting_equipment.hl7"
    )

    for observation in observations:

        assert observation[
            "equipment_resolution_status"
        ] == "conflict"

        assert observation[
            "resolved_equipment_instance_id"
        ] is None

        assert observation[
            "resolved_equipment_identity"
        ] is None


def test_earlier_measurements_invalidated_by_conflict():

    observations = get_observations(
        "conflicting_equipment.hl7"
    )

    spo2 = observations[1]

    assert observation_code(spo2) == "150456"

    # The original measurement is preserved.

    assert spo2["value"] == "98"

    # But its resolved equipment context
    # is invalidated retroactively.

    assert spo2[
        "equipment_resolution_status"
    ] == "conflict"

    assert spo2[
        "resolved_equipment_instance_id"
    ] is None


# =========================================================
# Competing heart-rate sources
# =========================================================

def test_ecg_and_nibp_hr_sources_distinguished():

    metrics = get_metrics(

        get_observations(
            "competing_sources.hl7"
        )
    )

    heart_rates = [

        observation

        for observation in metrics

        if observation_code(
            observation
        ) == "147842"
    ]

    assert len(heart_rates) == 2

    assert [

        resolve_source(
            observation
        ).source

        for observation in heart_rates

    ] == [

        "ECG_HEART_RATE",

        "NIBP_HEART_RATE",
    ]

    assert [

        observation["value"]

        for observation in heart_rates

    ] == ["80", "92"]


# =========================================================
# Individual vs averaged NIBP
# =========================================================

@pytest.mark.parametrize(

    "code,individual,average",

    [
        ("150021", "120", "135"),
        ("150022", "80", "90"),
        ("150023", "93", "105"),
    ],
)
def test_nibp_sources_distinguished(
    code,
    individual,
    average,
):

    metrics = get_metrics(

        get_observations(
            "competing_sources.hl7"
        )
    )

    candidates = [

        observation

        for observation in metrics

        if observation_code(
            observation
        ) == code
    ]

    assert len(candidates) == 2

    assert [

        resolve_source(
            observation
        ).source

        for observation in candidates

    ] == [

        "NIBP_INDIVIDUAL",

        "NIBP_AVERAGE_1",
    ]

    assert candidates[0]["value"] == individual

    assert candidates[1]["value"] == average


# =========================================================
# All competing measurements belong to one device
# =========================================================

def test_competing_sources_equipment_context():

    observations = get_observations(
        "competing_sources.hl7"
    )

    assert observations[0][
        "equipment_resolution_status"
    ] == "explicit"

    for observation in observations[1:]:

        assert observation[
            "equipment_resolution_status"
        ] == "inherited"

        assert observation[
            "resolved_equipment_instance_id"
        ] == FIRST_EQUIPMENT_ID
