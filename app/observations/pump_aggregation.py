"""Read-only interpretation of one matched R42 OBR, not live pump state."""
import json
from dataclasses import dataclass
from typing import Optional

from app.integration.obr_classifier import classify_obr_block, PUMP_EVENT
from app.mapping.pump_containment import resolve_pump_containment
from app.mapping.pump_status_registry import resolve_pump_status
from app.mapping.pump_parameter_registry import (
    PUMP_CODES, get_pump_fields, resolve_pump_parameter,
)
from app.mapping.clinical_parameter_mapper import get_decoded_numeric_value
from app.observations.value_interpreter import prepare_decoded_observation
from app.observations.clinical_eligibility import (
    ClinicalEligibilityResult, reject, validate_abnormal_flags,
    validate_observation_time, validate_equipment_context, is_json_numeric_safe,
)
from app.observations.clinical_aggregation import ClinicalCandidate, aggregate_clinical_parameter


# Only explicitly verified coded values; unknown values stay persisted.
CODED_VALUES = {
    'event_type': {
        ('MDC', '197288', 'MDC_EVT_PUMP_DELIV_START'): 'Start',
        ('MDC', '197289', 'MDC_EVT_PUMP_DELIV_STOP'): 'Stop',
        ('MDC', '197290', 'MDC_EVT_PUMP_DELIV_COMP'): 'Complete',
    },
    'infusing_status': {
        ('MDC', '477284', 'MDC_ENUMGV_PUMP_INFUSING_STATUS__pump-status-infusing'): 'Infusing',
    },
    'program_mode': {
        ('MDC', '477312', 'MDC_ENUMGV_PUMP_PROGRAM_DELIVERY_MODE__pump-program-delivery-mode-continuous'): 'Continuous',
    },
    'delivery_status': {
        ('MDC', '477297', 'MDC_ENUMGV_PUMP_CURRENT_DELIVERY_STATUS__pump-delivery-status-transitioning'): 'Transitioning',
    },
}


@dataclass(frozen=True)
class MappedPumpValue:
    definition: object
    value: object
    measurement_source: str
    equipment_instance_id: str
    sub_id: str

    @property
    def field_name(self):
        return self.definition.field_name

    @property
    def unit(self):
        return self.definition.unit


@dataclass(frozen=True)
class PumpGroupIdentity:
    equipment_identifier_type: str
    equipment_instance_id: str
    equipment_namespace: Optional[str]
    equipment_device_type_hint: Optional[str]
    profile: str
    system_id: str
    pump_index: Optional[int]
    channel_path: str
    channel_role: str


@dataclass(frozen=True)
class UnresolvedPumpObservation:
    record: dict
    reason: str


def _payload(value):
    if isinstance(value, str):
        try:
            value = json.loads(value)
        except (ValueError, TypeError):
            return None
    return value if isinstance(value, dict) else None


def map_pump_value(record, definition, containment):
    if record.get('value_type') != definition.value_type:
        return None
    if (record.get('units_coding_system'), record.get('units_code')) != ('MDC', definition.unit_code):
        return None
    if record.get('units_text') not in (None, '', definition.unit_text):
        return None
    if record.get('value_decode_status') != 'decoded':
        return None
    if definition.value_type == 'NM':
        value = get_decoded_numeric_value(record)
        if value is None or value < 0 or not is_json_numeric_safe(value):
            return None
    else:
        # Re-decode using the supported standard delimiters and compare the
        # entire persisted representation, not just the primary code.
        decoded = prepare_decoded_observation({
            'value_type': definition.value_type,
            'value': record.get('value_raw'),
            'status': record.get('result_status'),
        })
        payload = _payload(record.get('value_decoded'))
        if decoded['value_decode_status'] != 'decoded' or payload is None:
            return None
        if payload != _payload(decoded['value_decoded']):
            return None
        if definition.value_type == 'ST':
            value = payload['text']
        elif definition.value_type == 'CNE':
            # Do not silently interpret alternate code representations.
            if any(payload.get(k) for k in ('alternate_identifier', 'alternate_text', 'alternate_coding_system')):
                return None
            system, code, text = (payload.get(k) for k in ('coding_system', 'identifier', 'text'))
            if definition.field_name == 'pump_status':
                status = resolve_pump_status(system, code, text)
                if status is None:
                    return None
                label = status.label
                text = status.text
            else:
                label = CODED_VALUES.get(definition.field_name, {}).get((system, code, text))
                if label is None:
                    return None
            value = {'code': code, 'text': text, 'coding_system': system, 'label': label}
        else:
            return None
    return MappedPumpValue(definition, value, containment.channel_role,
                           record['equipment_instance_id'], record['sub_id'])


def evaluate_pump_observation(record, *, message_type, service_identifier,
                              service_coding_system, admitted_at, discharged_at=None, as_of):
    if message_type != 'ORU^R42^ORU_R01' or classify_obr_block(service_identifier, service_coding_system) != PUMP_EVENT:
        return reject('ineligible_pump_event')
    if record.get('result_status') not in ('F', 'R'):
        return reject('invalid_result_status')
    for error in (validate_abnormal_flags(record.get('abnormal_flags')),
                  validate_observation_time(record.get('observed_at'), admitted_at, discharged_at, as_of=as_of),
                  validate_equipment_context(record)):
        if error is not None:
            return reject(error)
    containment = resolve_pump_containment(record.get('sub_id'), record.get('observation_code'))
    if containment is None:
        return reject('unresolved_pump_containment')
    definition = resolve_pump_parameter(record, containment.channel_role)
    if definition is None:
        return reject('unsupported_pump_parameter')
    mapped = map_pump_value(record, definition, containment)
    if mapped is None:
        return reject('pump_mapping_failed')
    return ClinicalEligibilityResult(eligible=True, mapped=mapped,
                                     confirmed_by_user=record['result_status'] == 'F')


def _identity(record, containment):
    kind = record['equipment_identifier_type']
    return PumpGroupIdentity(kind,
        record['equipment_instance_id'].upper() if kind == 'EUI-64' else record['equipment_instance_id'],
        record.get('equipment_namespace') if kind == 'DNS' else None,
        record.get('equipment_device_type_hint') if kind == 'DNS' else None,
        containment.profile, containment.system_id, containment.pump_index,
        containment.channel_path, containment.channel_role)


def _status(summary, unresolved=False):
    if not summary['available_parameters']:
        return 'unavailable'
    if summary['available_parameters'] == summary['supported_parameters'] and not unresolved:
        return 'complete'
    return 'partial'


def aggregate_pump_group(observations, *, message_type, service_identifier,
                         service_coding_system, admitted_at, discharged_at=None, as_of):
    """Caller must establish strict patient/encounter match. Never mix OBRs."""
    if message_type != 'ORU^R42^ORU_R01' or classify_obr_block(service_identifier, service_coding_system) != PUMP_EVENT:
        raise ValueError('Ineligible pump event')
    context = dict(message_type=message_type, service_identifier=service_identifier,
                   service_coding_system=service_coding_system, admitted_at=admitted_at,
                   discharged_at=discharged_at, as_of=as_of)
    buckets, unresolved = {}, []
    recognized = 0
    for record in observations:
        key = (record.get('coding_system'), record.get('observation_code'))
        if not all(isinstance(x, str) for x in key) or key not in PUMP_CODES:
            continue
        recognized += 1
        containment = resolve_pump_containment(record.get('sub_id'), key[1])
        error = validate_equipment_context(record)
        if error or containment is None:
            unresolved.append(UnresolvedPumpObservation(record, error or 'unresolved_pump_containment'))
            continue
        definition = resolve_pump_parameter(record, containment.channel_role)
        if definition is None:
            unresolved.append(UnresolvedPumpObservation(record, 'unsupported_pump_parameter'))
            continue
        identity = _identity(record, containment)
        candidate = ClinicalCandidate(record, evaluate_pump_observation(record, **context))
        buckets.setdefault(identity, {}).setdefault(definition.field_name, []).append(candidate)

    groups = []
    totals = dict(supported_parameters=0, available_parameters=0, missing_parameters=0,
                  invalid_parameters=0, ambiguous_parameters=0)
    for identity, fields in sorted(buckets.items(), key=lambda item: repr(item[0])):
        # Multiple identity markers within a channel are unsafe even if equal.
        # Legacy paths additionally need one eligible explicit device ID.
        markers = ('device_id', 'slot_number')
        bad_identity = any(len(fields.get(f, [])) > 1 or
                           any(not c.eligibility.eligible for c in fields.get(f, []))
                           for f in markers)
        if identity.profile == 'legacy' and len(fields.get('device_id', [])) != 1:
            bad_identity = True
        if bad_identity:
            unresolved.extend(UnresolvedPumpObservation(c.record, 'ambiguous_or_missing_pump_identity')
                              for candidates in fields.values() for c in candidates)
            continue
        measurements = {f: aggregate_clinical_parameter(f, fields.get(f, []))
                        for f in get_pump_fields(identity.channel_role)}
        summary = dict.fromkeys(totals, 0)
        summary['supported_parameters'] = len(measurements)
        for measurement in measurements.values():
            summary[measurement.status + '_parameters'] += 1
        for key in totals:
            totals[key] += summary[key]
        groups.append(dict(identity=identity, record_status=_status(summary),
                           values={f: m.value for f, m in measurements.items()},
                           measurements=measurements, summary=summary))
    summary = dict(totals, recognized_observations=recognized,
                   measurement_groups=len(groups), unresolved_observations=len(unresolved))
    return dict(record_status=_status(summary, bool(unresolved)), groups=groups,
                unresolved=unresolved, summary=summary)
