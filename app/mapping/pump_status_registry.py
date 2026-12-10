
from dataclasses import dataclass
from types import MappingProxyType


# =========================================================
# Mindray infusion status enumeration
#
# Manual v35.0, Section 5.5.24
# Printed page 353
# =========================================================

@dataclass(frozen=True)
class PumpStatusDefinition:

    code: str

    text: str

    label: str

    coding_system: str = "99MNDRY"


_STATUS_ROWS = (

    ("60066", "UNKNOWN", "Unknown"),

    ("60067", "RUNNING", "Running"),

    ("60068", "PAUSED", "Paused"),

    ("60069", "BOLUS", "Bolus"),

    ("60070", "KVO", "Keep Vein Open"),

    ("60071", "UNSTARTED", "Unstarted"),

    ("60072", "COMPLETED", "Completed"),

    ("60073", "PURGE", "Purge"),
)


PUMP_STATUS_DEFINITIONS = tuple(

    PumpStatusDefinition(

        code=code,

        text=f"MNDRY_INFUSION_STATUS_{name}",

        label=label,
    )

    for code, name, label in _STATUS_ROWS
)


PUMP_STATUS_REGISTRY = MappingProxyType({

    (
        definition.coding_system,

        definition.code,
    ): definition

    for definition in PUMP_STATUS_DEFINITIONS
})


def resolve_pump_status(
    coding_system,
    code,
    text=None,
):

    if not isinstance(coding_system, str):
        return None

    if not isinstance(code, str):
        return None

    definition = PUMP_STATUS_REGISTRY.get(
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
