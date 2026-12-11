
from types import MappingProxyType


# =========================================================
# OBR data-block classifications
# Reference: Mindray eGateway HL7 Manual v35.0, Table 7
# =========================================================

CONTINUOUS_PARAMETERS = "continuous_parameters"
SPOT_PARAMETERS = "spot_parameters"
CONTINUOUS_WAVEFORM = "continuous_waveform"
BOUNDED_WAVEFORM = "bounded_waveform"
ALERT = "alert"
PUMP_EVENT = "pump_event"
UNKNOWN = "unknown"


OBR_BLOCK_REGISTRY = MappingProxyType({
    ("182777000", "SCT"): CONTINUOUS_PARAMETERS,
    ("463890002", "SCT"): SPOT_PARAMETERS,
    ("100001", "99MNDRY"): CONTINUOUS_WAVEFORM,
    ("BOUNDED WAVEFORM", ""): BOUNDED_WAVEFORM,
    ("196616", "MDC"): ALERT,
    ("100000", "99MNDRY"): PUMP_EVENT,
})


PARAMETER_BLOCK_TYPES = frozenset({
    CONTINUOUS_PARAMETERS,
    SPOT_PARAMETERS,
})


PARAMETER_SERVICE_IDENTIFIERS = tuple(
    identifier
    for identifier, block_type
    in OBR_BLOCK_REGISTRY.items()
    if block_type in PARAMETER_BLOCK_TYPES
)


SUPPORTED_RESULT_MESSAGE_TYPES = (
    "ORU^R01",
    "ORU^R01^ORU_R01",
)


# =========================================================
# Classify OBR service identifier
# =========================================================

def classify_obr_block(identifier, coding_system=None):
    """
    Classify an OBR block using its primary service
    identifier and coding system.

    Unknown or unsupported combinations are not
    automatically interpreted as clinical parameters.
    """

    if not isinstance(identifier, str):
        return UNKNOWN

    if coding_system is None:
        coding_system = ""

    if not isinstance(coding_system, str):
        return UNKNOWN

    return OBR_BLOCK_REGISTRY.get(
        (identifier, coding_system),
        UNKNOWN,
    )


def is_parameter_block(identifier, coding_system=None):
    """
    Determine whether an OBR block represents
    continuous or spot-mode clinical parameters.
    """

    return classify_obr_block(
        identifier,
        coding_system,
    ) in PARAMETER_BLOCK_TYPES
