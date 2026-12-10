
from dataclasses import dataclass
from types import MappingProxyType


# =========================================================
# Mindray eGateway HL7 Reference Manual v35.0
# Section 4.4.1.1.5 - Alert Data Block
# =========================================================

ALARM_MESSAGE_TYPE = "ORU^R40^ORU_R40"

ALARM_ACK_MESSAGE_TYPE = "ACK^R40^ACK"

ALARM_SERVICE_IDENTIFIER = "196616"

ALARM_SERVICE_CODING_SYSTEM = "MDC"

ALARM_SERVICE_TEXT = "MDC_EVT_ALARM"


# =========================================================
# Alarm facet definitions
# =========================================================

@dataclass(frozen=True)
class AlarmFacetDefinition:

    facet: int
    field_name: str
    observation_code: str
    observation_text: str
    value_type: str
    required: bool = True
    coding_system: str = "MDC"


ALARM_FACET_DEFINITIONS = (

    AlarmFacetDefinition(
        1,
        "event_identification",
        "196616",
        "MDC_EVT_ALARM",
        "CWE",
    ),

    AlarmFacetDefinition(
        2,
        "source_identification",
        "68480",
        "MDC_ATTR_ALERT_SOURCE",
        "CWE",
    ),

    AlarmFacetDefinition(
        3,
        "event_phase",
        "68481",
        "MDC_ATTR_EVENT_PHASE",
        "ST",
    ),

    AlarmFacetDefinition(
        4,
        "alarm_state",
        "68482",
        "MDC_ATTR_ALARM_STATE",
        "ST",
    ),

    AlarmFacetDefinition(
        5,
        "inactivation_state",
        "68483",
        "MDC_ATTR_ALARM_INACTIVATION_STATE",
        "ST",
        required=False,
    ),

    AlarmFacetDefinition(
        6,
        "priority",
        "68484",
        "MDC_ATTR_ALARM_PRIORITY",
        "ST",
    ),

    AlarmFacetDefinition(
        7,
        "alert_type",
        "68485",
        "MDC_ATTR_ALERT_TYPE",
        "ST",
    ),
)


ALARM_FACET_REGISTRY = MappingProxyType({

    definition.facet: definition

    for definition in ALARM_FACET_DEFINITIONS
})


REQUIRED_ALARM_FACETS = frozenset(

    definition.facet

    for definition in ALARM_FACET_DEFINITIONS

    if definition.required
)


# =========================================================
# Event phase
# Table 26
# =========================================================

ALARM_EVENT_PHASES = frozenset({

    "start",
    "end",
    "escalate",
    "de-escalate",
    "reset",
    "inactivation",
    "acknowledged",
})


# =========================================================
# Alarm state
# Table 28
# =========================================================

ALARM_STATES = frozenset({

    "inactive",
    "active",
    "latched",
})


# =========================================================
# Alarm priority and alert type
# Tables 34, 35 and 37
# =========================================================

ALARM_PRIORITIES = MappingProxyType({

    "PN": "No alarm",

    "PL": "Low",

    "PM": "Medium",

    "PH": "High",
})


ALARM_TYPES = MappingProxyType({

    "SP": "Physiological",

    "ST": "Technical",

    "SA": "Advisory",
})


VALID_PRIORITY_TYPE_PAIRS = frozenset({

    ("PH", "SP"),

    ("PM", "SP"),

    ("PL", "SP"),

    ("PH", "ST"),

    ("PM", "ST"),

    ("PL", "ST"),

    ("PN", "SA"),
})


ALARM_FLAGS = frozenset({

    "H",
    "L",
    "E",
    "A",
    "N",
})


# =========================================================
# Threshold alarm definitions
# Section 4.4.1.1.5.2.5
# =========================================================

@dataclass(frozen=True)
class ThresholdAlarmDefinition:

    code: str
    text: str
    coding_system: str
    label: str
    direction: str
    extreme: bool = False


THRESHOLD_ALARM_DEFINITIONS = (

    ThresholdAlarmDefinition(
        "196652",
        "MDC_EVT_HI_VAL_GT_LIM",
        "MDC",
        "High threshold",
        "high",
    ),

    ThresholdAlarmDefinition(
        "196674",
        "MDC_EVT_LO_VAL_LT_LIM",
        "MDC",
        "Low threshold",
        "low",
    ),

    ThresholdAlarmDefinition(
        "30905",
        "MNDRY_EVT_HI_VAL_GT_EXTREME_LIM",
        "99MNDRY",
        "Extreme high threshold",
        "high",
        extreme=True,
    ),

    ThresholdAlarmDefinition(
        "30906",
        "MNDRY_EVT_LO_VAL_LT_EXTREME_LIM",
        "99MNDRY",
        "Extreme low threshold",
        "low",
        extreme=True,
    ),
)


THRESHOLD_ALARM_REGISTRY = MappingProxyType({

    (
        definition.coding_system,
        definition.code,
    ): definition

    for definition in THRESHOLD_ALARM_DEFINITIONS
})


# =========================================================
# Registry helpers
# =========================================================

def resolve_alarm_facet(facet):

    if type(facet) is not int:
        return None

    return ALARM_FACET_REGISTRY.get(facet)


def resolve_alarm_priority(code):

    if not isinstance(code, str):
        return None

    return ALARM_PRIORITIES.get(code)


def resolve_alarm_type(code):

    if not isinstance(code, str):
        return None

    return ALARM_TYPES.get(code)


def is_valid_priority_type(priority, alert_type):

    if not isinstance(priority, str):
        return False

    if not isinstance(alert_type, str):
        return False

    return (
        priority,
        alert_type,
    ) in VALID_PRIORITY_TYPE_PAIRS


def resolve_threshold_alarm(
    coding_system,
    code,
    text=None,
):

    if not isinstance(coding_system, str):
        return None

    if not isinstance(code, str):
        return None

    definition = THRESHOLD_ALARM_REGISTRY.get(
        (coding_system, code)
    )

    if definition is None:
        return None

    if text not in (
        None,
        "",
        definition.text,
    ):
        return None

    return definition


def is_alarm_service(
    identifier,
    coding_system,
):

    return (
        identifier == ALARM_SERVICE_IDENTIFIER
        and coding_system == ALARM_SERVICE_CODING_SYSTEM
    )
