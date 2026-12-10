
from dataclasses import dataclass
from types import MappingProxyType


# =========================================================
# Ventilation mode observation definition
#
# Mindray Manual v35.0:
# Section 5.1, Ventilator channel 3
# Section 5.5.9, Ventilation Mode
# =========================================================

VENTILATION_MODE_OBSERVATION_CODE = "184352"

VENTILATION_MODE_OBSERVATION_TEXT = "MDC_VENT_MODE"

VENTILATION_MODE_OBSERVATION_SYSTEM = "MDC"

VENTILATION_MODE_SOURCE = "VENTILATOR_MODE"

VENTILATION_MODE_CHANNEL = "1.13.3"

VENTILATION_MODE_VALUE_TYPE = "CNE"

VENTILATION_MODE_VALUE_SYSTEM = "99MNDRY"

VENTILATION_MODE_UNIT = (
    "MDC",
    "262656",
)


# =========================================================
# Ventilation mode value definitions
# =========================================================

@dataclass(frozen=True)
class VentilationModeDefinition:

    code: str

    text: str

    label: str

    coding_system: str = "99MNDRY"



# =========================================================
# Documented ventilation mode values
#
# Mindray Manual v35.0, Section 5.5.9,
# printed pages 345–347.
#
# The anesthesia-specific CPAP code 50014
# is intentionally excluded.
# =========================================================

_MODE_ROWS = (

    ("50000", "MNDRY_VENT_MODE_MANUAL", "Manual"),

    ("50001", "MNDRY_VENT_MODE_ACGO", "ACGO"),

    ("50002", "MNDRY_VENT_MODE_MANUAL_PLUS_ALM_OFF",
     "Manual, Alarms Off"),

    ("50003", "MNDRY_VENT_MODE_MANUAL_PLUS_BYPASS",
     "Manual, Bypass"),

    ("50004", "MNDRY_VENT_MODE_MANUAL_PLUS_MONITOR",
     "Manual, Monitor"),

    ("50005", "MNDRY_VENT_MODE_VCV",
     "Volume Control Ventilation"),

    ("50006", "MNDRY_VENT_MODE_PS",
     "Pressure Support Ventilation"),

    ("50007", "MNDRY_VENT_MODE_SIMVVC",
     "SIMV with Volume Control"),

    ("50008", "MNDRY_VENT_MODE_SIMVVC_PLUS_PS",
     "SIMV with Volume Control and Pressure Support"),

    ("50009", "MNDRY_VENT_MODE_SIMVPC",
     "SIMV with Pressure Control"),

    ("50010", "MNDRY_VENT_MODE_SIMVPC_PLUS_PS",
     "SIMV with Pressure Control and Pressure Support"),

    ("50011", "MNDRY_VENT_MODE_PCV",
     "Pressure Control Ventilation"),

    ("50012", "MNDRY_VENT_MODE_PCV_PLUS_VG",
     "Pressure Control Ventilation with Volume Guarantee"),

    ("50013", "MNDRY_MODE_AVNF", "AVNF"),

    ("50015", "MNDRY_VENT_MODE_DUOLEVEL", "Duolevel"),

    ("50017", "MNDRY_VENT_MODE_APRV",
     "Airway Pressure Release Ventilation"),

    ("50021", "MNDRY_VENT_MODE_CPAP_PLUS_PS",
     "CPAP with Pressure Support"),

    ("50022", "MNDRY_VENT_MODE_SIMVPC_PLUS_PRVC",
     "SIMV with Pressure Control with PRVC"),

    ("50023", "MNDRY_VENT_MODE_RM",
     "Recruitment Maneuver"),

    ("50035", "MNDRY_VENT_MODE_SIMVVG_PLUS_PS",
     "SIMV with Volume Guarantee and Pressure Support"),

    ("50054", "MNDRY_VENT_MODE_PACV",
     "Pressure Assist and Control Ventilation"),

    ("50055", "MNDRY_VENT_MODE_PRVC", "PRVC"),

    ("50056", "MNDRY_VENT_MODE_VSV",
     "Volume Support Ventilation"),

    ("50057", "MNDRY_VENT_MODE_CPRV",
     "Cardiopulmonary Resuscitation Ventilation"),

    ("50058", "MNDRY_VENT_MODE_NCPAP", "Nasal CPAP"),

    ("50059", "MNDRY_VENT_MODE_AMV", "AMV"),

    ("50060", "MNDRY_VENT_MODE_PSV_PLUS_STV",
     "Pressure Support Ventilation with STV"),

    ("50061", "MNDRY_VENT_MODE_O2_THERAPY", "O2 Therapy"),

    ("50062", "MNDRY_VENT_MODE_VACV",
     "Volume Assist and Control Ventilation"),

    ("50063", "MNDRY_VENT_MODE_VCV_PLUS_BYPASS",
     "VCV Bypass"),

    ("50064", "MNDRY_VENT_MODE_CPAP", "CPAP"),

    ("50065", "MNDRY_VENT_MODE_S", "S"),

    ("50066", "MNDRY_VENT_MODE_T", "T"),

    ("50067", "MNDRY_VENT_MODE_ST", "ST"),

    ("50068", "MNDRY_VENT_MODE_ST_PLUS", "ST+"),

    ("50069", "MNDRY_VENT_MODE_VAPS", "VAPS"),

    ("50070", "MNDRY_VENT_MODE_PPV", "PPV"),

    ("50071", "MNDRY_VENT_MODE_SBT", "SBT"),

    ("50072", "MNDRY_VENT_MODE_HFJV", "HFJV"),

    ("50073", "MNDRY_VENT_MODE_H_FLOW", "H_FLOW"),

    ("50074", "MNDRY_VENT_MODE_L_FLOW", "L_FLOW"),

    ("50075", "MNDRY_VENT_MODE_ENDOST", "ENDOST"),

    ("50076", "MNDRY_VENT_MODE_APSV", "APSV"),
)


VENTILATION_MODE_DEFINITIONS = tuple(

    VentilationModeDefinition(
        code=code,
        text=text,
        label=label,
    )

    for code, text, label in _MODE_ROWS
)

VENTILATION_MODE_REGISTRY = MappingProxyType(
    {
        (
            definition.coding_system,
            definition.code,
        ): definition

        for definition in VENTILATION_MODE_DEFINITIONS
    }
)


# =========================================================
# Resolve coded ventilation mode
# =========================================================

def resolve_ventilation_mode(
    coding_system,
    code,
    text=None,
):

    if not isinstance(coding_system, str):
        return None

    if not isinstance(code, str):
        return None

    definition = VENTILATION_MODE_REGISTRY.get(
        (
            coding_system,
            code,
        )
    )

    if definition is None:
        return None

    # If a text identifier is provided, it must
    # agree with the documented code.

    if text not in (
        None,
        "",
        definition.text,
    ):

        return None

    return definition
