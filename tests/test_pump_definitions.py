
import pytest

from app.mapping.pump_containment import (
    resolve_pump_containment,
)

from app.mapping.pump_status_registry import (
    PUMP_STATUS_DEFINITIONS,
    PUMP_STATUS_REGISTRY,
    resolve_pump_status,
)

from app.integration.obr_classifier import (
    classify_obr_block,
    is_parameter_block,
    PUMP_EVENT,
)


# =========================================================
# Pump message service
# =========================================================

def test_pump_event_service():

    assert classify_obr_block(
        "100000",
        "99MNDRY",
    ) == PUMP_EVENT


def test_pump_event_not_standard_parameter_block():

    assert not is_parameter_block(
        "100000",
        "99MNDRY",
    )


# =========================================================
# Legacy containment
# =========================================================

def test_legacy_delivery_channel():

    result = resolve_pump_containment(

        "1.37.1.157784",

        "157784",
    )

    assert result is not None

    assert result.profile == "legacy"

    assert result.system_id == "1"

    assert result.pump_index is None

    assert result.channel_path == "1.37.1"

    assert result.channel_role == (
        "legacy_delivery"
    )


# =========================================================
# Dedicated pump containment
# =========================================================

@pytest.mark.parametrize(
    "pump_index",
    range(1, 25),
)
def test_primary_delivery_channel(pump_index):

    result = resolve_pump_containment(

        f"4.{pump_index}.1.157784",

        "157784",
    )

    assert result is not None

    assert result.profile == "dedicated"

    assert result.pump_index == pump_index

    assert result.channel_role == (
        "primary_delivery"
    )


def test_clinician_dose_channel():

    result = resolve_pump_containment(

        "4.3.5.158008",

        "158008",
    )

    assert result is not None

    assert result.pump_index == 3

    assert result.channel_role == (
        "clinician_dose"
    )


def test_same_metric_different_delivery_channels():

    primary = resolve_pump_containment(

        "4.3.1.157993",

        "157993",
    )

    clinician = resolve_pump_containment(

        "4.3.5.157993",

        "157993",
    )

    assert primary is not None

    assert clinician is not None

    assert primary.pump_index == (
        clinician.pump_index
    )

    assert primary.channel_path != (
        clinician.channel_path
    )

    assert primary.channel_role != (
        clinician.channel_role
    )


def test_equipment_delivery_information():

    result = resolve_pump_containment(

        "4.0.1.184519",

        "184519",
    )

    assert result is not None

    assert result.pump_index is None

    assert result.channel_role == (
        "delivery_information"
    )


def test_equipment_metadata():

    result = resolve_pump_containment(

        "4.0.0.68488",

        "68488",
    )

    assert result is not None

    assert result.pump_index is None

    assert result.channel_role == (
        "equipment_metadata"
    )


# =========================================================
# Unknown and unsupported paths
# =========================================================

@pytest.mark.parametrize(
    "path,code",
    [
        (None, "157784"),
        ("invalid", "157784"),
        ("1.37.2.157784", "157784"),
        ("1.3.1.157784", "157784"),
        ("2.37.1.157784", "157784"),
        ("4.25.1.157784", "157784"),
        ("4.03.1.157784", "157784"),
        ("4.3.9.157784", "157784"),
        ("4.3.1.157784.1", "157784"),
        ("4.3.1.157993", "157784"),
        ("4.3.1.0", "0"),
        ("4.0.1.0", "0"),
    ],
)
def test_unsupported_pump_containment(
    path,
    code,
):

    assert resolve_pump_containment(
        path,
        code,
    ) is None


# =========================================================
# Pump status registry
# =========================================================

def test_status_registry_size():

    assert len(PUMP_STATUS_REGISTRY) == 8


@pytest.mark.parametrize(
    "definition",
    PUMP_STATUS_DEFINITIONS,
)
def test_documented_status_values(definition):

    result = resolve_pump_status(

        definition.coding_system,

        definition.code,

        definition.text,
    )

    assert result == definition


def test_running_status():

    result = resolve_pump_status(

        "99MNDRY",

        "60067",

        "MNDRY_INFUSION_STATUS_RUNNING",
    )

    assert result is not None

    assert result.label == "Running"


def test_unknown_is_documented_status():

    result = resolve_pump_status(

        "99MNDRY",

        "60066",
    )

    assert result is not None

    assert result.label == "Unknown"


def test_unregistered_status_code():

    assert resolve_pump_status(

        "99MNDRY",

        "99999",

    ) is None


def test_wrong_coding_system():

    assert resolve_pump_status(

        "MDC",

        "60067",

    ) is None


def test_conflicting_status_text():

    assert resolve_pump_status(

        "99MNDRY",

        "60067",

        "MNDRY_INFUSION_STATUS_PAUSED",

    ) is None


def test_status_registry_immutable():

    with pytest.raises(TypeError):

        PUMP_STATUS_REGISTRY[
            ("99MNDRY", "TEST")
        ] = None
