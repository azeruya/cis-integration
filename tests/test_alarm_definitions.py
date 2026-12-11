
import pytest

from app.mapping.alarm_registry import (
    ALARM_MESSAGE_TYPE,
    ALARM_ACK_MESSAGE_TYPE,
    ALARM_FACET_REGISTRY,
    REQUIRED_ALARM_FACETS,
    ALARM_EVENT_PHASES,
    ALARM_STATES,
    ALARM_PRIORITIES,
    ALARM_TYPES,
    THRESHOLD_ALARM_DEFINITIONS,
    THRESHOLD_ALARM_REGISTRY,
    VALID_PRIORITY_TYPE_PAIRS,
    resolve_alarm_facet,
    resolve_alarm_priority,
    resolve_alarm_type,
    resolve_threshold_alarm,
    is_valid_priority_type,
    is_alarm_service,
)

from app.mapping.alarm_containment import (
    resolve_alarm_containment,
)

from app.integration.obr_classifier import (
    SUPPORTED_RESULT_MESSAGE_TYPES,
    classify_obr_block,
    is_parameter_block,
)


# =========================================================
# Message and service identity
# =========================================================

def test_alarm_message_types():

    assert ALARM_MESSAGE_TYPE == (
        "ORU^R40^ORU_R40"
    )

    assert ALARM_ACK_MESSAGE_TYPE == (
        "ACK^R40^ACK"
    )


def test_alarm_not_enabled_in_standard_retrieval():

    assert ALARM_MESSAGE_TYPE not in (
        SUPPORTED_RESULT_MESSAGE_TYPES
    )


def test_alarm_service():

    assert is_alarm_service(
        "196616",
        "MDC",
    )

    assert classify_obr_block(
        "196616",
        "MDC",
    ) == "alert"

    assert not is_parameter_block(
        "196616",
        "MDC",
    )


def test_wrong_alarm_service():

    assert not is_alarm_service(
        "196616",
        "99MNDRY",
    )

    assert not is_alarm_service(
        "100000",
        "99MNDRY",
    )


# =========================================================
# Facet definitions
# =========================================================

def test_facet_registry():

    assert len(ALARM_FACET_REGISTRY) == 7

    assert REQUIRED_ALARM_FACETS == {
        1, 2, 3, 4, 6, 7
    }

    assert not ALARM_FACET_REGISTRY[
        5
    ].required


@pytest.mark.parametrize(
    "facet,field,code,value_type",
    [
        (1, "event_identification", "196616", "CWE"),
        (2, "source_identification", "68480", "CWE"),
        (3, "event_phase", "68481", "ST"),
        (4, "alarm_state", "68482", "ST"),
        (5, "inactivation_state", "68483", "ST"),
        (6, "priority", "68484", "ST"),
        (7, "alert_type", "68485", "ST"),
    ],
)
def test_facet_definition(
    facet,
    field,
    code,
    value_type,
):

    result = resolve_alarm_facet(facet)

    assert result is not None

    assert result.field_name == field

    assert result.observation_code == code

    assert result.value_type == value_type


@pytest.mark.parametrize(
    "facet",
    [None, True, 0, 8, "1"],
)
def test_unknown_facet(facet):

    assert resolve_alarm_facet(facet) is None


# =========================================================
# Phase and state definitions
# =========================================================

def test_event_phases():

    assert ALARM_EVENT_PHASES == {

        "start",
        "end",
        "escalate",
        "de-escalate",
        "reset",
        "inactivation",
        "acknowledged",
    }


def test_alarm_states():

    assert ALARM_STATES == {

        "active",
        "inactive",
        "latched",
    }


# =========================================================
# Priority and category definitions
# =========================================================

def test_alarm_priorities():

    assert len(ALARM_PRIORITIES) == 4

    assert resolve_alarm_priority("PH") == "High"

    assert resolve_alarm_priority("PM") == "Medium"

    assert resolve_alarm_priority("PL") == "Low"

    assert resolve_alarm_priority("PN") == "No alarm"

    assert resolve_alarm_priority("PX") is None


def test_alarm_types():

    assert len(ALARM_TYPES) == 3

    assert resolve_alarm_type("SP") == "Physiological"

    assert resolve_alarm_type("ST") == "Technical"

    assert resolve_alarm_type("SA") == "Advisory"

    assert resolve_alarm_type("SX") is None


@pytest.mark.parametrize(
    "priority,alert_type",
    sorted(VALID_PRIORITY_TYPE_PAIRS),
)
def test_valid_priority_type(priority, alert_type):

    assert is_valid_priority_type(
        priority,
        alert_type,
    )


@pytest.mark.parametrize(
    "priority,alert_type",
    [
        ("PN", "SP"),
        ("PN", "ST"),
        ("PH", "SA"),
        ("PM", "SA"),
        ("PL", "SA"),
        ("PX", "SP"),
        ("PH", "SX"),
        (None, "SP"),
    ],
)
def test_invalid_priority_type(
    priority,
    alert_type,
):

    assert not is_valid_priority_type(
        priority,
        alert_type,
    )


# =========================================================
# Threshold alarms
# =========================================================

def test_threshold_registry_size():

    assert len(THRESHOLD_ALARM_REGISTRY) == 4


@pytest.mark.parametrize(
    "definition",
    THRESHOLD_ALARM_DEFINITIONS,
)
def test_threshold_alarm(definition):

    result = resolve_threshold_alarm(

        definition.coding_system,

        definition.code,

        definition.text,
    )

    assert result == definition


def test_low_threshold():

    result = resolve_threshold_alarm(
        "MDC",
        "196674",
    )

    assert result is not None

    assert result.direction == "low"

    assert result.extreme is False


def test_extreme_high_threshold():

    result = resolve_threshold_alarm(
        "99MNDRY",
        "30905",
    )

    assert result is not None

    assert result.direction == "high"

    assert result.extreme is True


def test_wrong_threshold_system():

    assert resolve_threshold_alarm(
        "MDC",
        "30905",
    ) is None


def test_wrong_threshold_text():

    assert resolve_threshold_alarm(

        "MDC",

        "196652",

        "MDC_EVT_LO_VAL_LT_LIM",

    ) is None


# =========================================================
# Alarm containment
# =========================================================

@pytest.mark.parametrize(
    "facet",
    range(1, 8),
)
def test_alarm_containment(facet):

    result = resolve_alarm_containment(
        f"1.3.1.150456.{facet}"
    )

    assert result is not None

    assert result.system_id == "1"

    assert result.channel_path == "1.3.1"

    assert result.source_path == "1.3.1.150456"

    assert result.metric_id == "150456"

    assert result.facet == facet

    assert result.definition.facet == facet


def test_same_source_different_facets():

    phase = resolve_alarm_containment(
        "1.3.1.150456.3"
    )

    priority = resolve_alarm_containment(
        "1.3.1.150456.6"
    )

    assert phase.source_path == priority.source_path

    assert phase.facet != priority.facet


def test_different_alarm_sources():

    first = resolve_alarm_containment(
        "1.3.1.150456.1"
    )

    second = resolve_alarm_containment(
        "1.7.4.147842.1"
    )

    assert first.source_path != second.source_path


@pytest.mark.parametrize(
    "path",
    [
        None,
        "invalid",
        "1.3.1.150456",
        "1.3.1.150456.0",
        "1.3.1.150456.8",
        "1.3.1.150456.06",
        "1.3.1.150456.1.2",
        "0.3.1.150456.6",
    ],
)
def test_invalid_alarm_containment(path):

    assert resolve_alarm_containment(path) is None


def test_registry_immutable():

    with pytest.raises(TypeError):

        ALARM_FACET_REGISTRY[8] = None
