"""Mindray v35.0 pp. 299–301, 325–329, 353–354, 477–479.
Role-specific definitions; no implicit conversion or dose calculation.
"""
from dataclasses import dataclass
from types import MappingProxyType


@dataclass(frozen=True)
class PumpParameterDefinition:
    field_name: str
    coding_system: str
    observation_code: str
    observation_text: str
    value_type: str
    unit_code: str
    unit_text: str
    unit: str
    roles: tuple


L = 'legacy_delivery'
P = 'primary_delivery'
C = 'clinician_dose'
D = 'delivery_information'
DIM = ('262656', 'MDC_DIM_DIMLESS', '1')
ML = ('263762', 'MDC_DIM_MILLI_L', 'mL')
RATE = ('265266', 'MDC_DIM_MILLI_L_PER_HR', 'mL/h')
CONC = ('264306', 'MDC_DIM_MILLI_G_PER_ML', 'mg/mL')
DOSE = ('265619', 'MDC_DIM_MICRO_G_PER_KG_PER_MIN', 'mcg/kg/min')
MIN = ('264352', 'MDC_DIM_MIN', 'min')


def definition(field, code, text, kind, unit, roles, system='MDC'):
    return PumpParameterDefinition(field, system, code, text, kind, *unit, roles)


PUMP_PARAMETER_DEFINITIONS = (
    definition('drug_name', '184514', 'MDC_DRUG_NAME_LABEL', 'ST', DIM, (L,)),
    # The newer sample explicitly uses LABEL with code 184468.
    # Do not interpret a POINTER as a human-readable drug name.
    definition('drug_name', '184468', 'MDC_DRUG_NAME_LABEL', 'ST', DIM, (P,)),
    definition('drug_name_pointer', '184468', 'MDC_DRUG_NAME_POINTER', 'ST', DIM, (P,)),
    definition('concentration', '157760', 'MDC_CONC_DRUG', 'NM', CONC, (P,)),
    definition('infusion_rate', '157784', 'MDC_FLOW_FLUID_PUMP', 'NM', RATE, (L, P)),
    definition('actual_dose_rate', '969', 'MNDRY_REAL_RATE_DOSE', 'NM', DOSE, (P,), '99MNDRY'),
    definition('volumetric_dose_rate', '157924', 'MDC_RATE_DOSE', 'NM', RATE, (P,)),
    definition('total_delivered_volume', '157993', 'MDC_VOL_FLUID_DELIV_TOTAL', 'NM', ML, (L, P, C)),
    definition('segment_delivered_volume', '157992', 'MDC_VOL_FLUID_DELIV_SEGMENT', 'NM', ML, (L, C)),
    definition('remaining_volume', '157872', 'MDC_VOL_FLUID_TBI_REMAIN', 'NM', ML, (L, P)),
    definition('remaining_time', '157916', 'MDC_TIME_PD_REMAIN', 'NM', MIN, (L, P, C)),
    definition('pump_status', '184508', 'MDC_PUMP_STAT', 'CNE', DIM, (L, P)),
    definition('infusing_status', '184519', 'MDC_PUMP_INFUSING_STATUS', 'CNE', DIM, (D,)),
    definition('program_mode', '158008', 'MDC_DEV_PUMP_PROGRAM_DELIVERY_MODE', 'CNE', DIM, (C,)),
    definition('delivery_status', '158005', 'MDC_DEV_PUMP_CURRENT_DELIVERY_STATUS', 'CNE', DIM, (C,)),
    definition('event_type', '68487', 'MDC_ATTR_EVT_COND', 'CNE', DIM, (L, P)),
    definition('slot_number', '988', 'MNDRY_SLOT_NUM', 'ST', DIM, (L,), '99MNDRY'),
    definition('device_id', '747', 'MNDRY_DEVICE_ID', 'ST', DIM, (L, P), '99MNDRY'),
    definition('device_name', '838', 'MNDRY_DEVICE_NAME', 'ST', DIM, (L, P), '99MNDRY'),
)

PUMP_CODES = frozenset((d.coding_system, d.observation_code) for d in PUMP_PARAMETER_DEFINITIONS)
PUMP_PARAMETER_REGISTRY = MappingProxyType({
    (d.coding_system, d.observation_code, d.observation_text, role): d
    for d in PUMP_PARAMETER_DEFINITIONS for role in d.roles
})


def resolve_pump_parameter(record, role):
    key = (record.get('coding_system'), record.get('observation_code'),
           record.get('observation_text'), role)
    if not all(isinstance(x, str) for x in key):
        return None
    return PUMP_PARAMETER_REGISTRY.get(key)


def get_pump_fields(role):
    return tuple(dict.fromkeys(d.field_name for d in PUMP_PARAMETER_DEFINITIONS if role in d.roles))
