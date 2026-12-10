"""Conservative R40 event mapping; not a live alarm-state engine.

Caller must supply a single matched alert OBR and its original MSH delimiters.
Mindray v35.0 sections 4.4.1.1.5, 5.6, 6.4.
"""
from app.mapping.alarm_containment import resolve_alarm_containment
from app.mapping.alarm_registry import (
    ALARM_MESSAGE_TYPE, REQUIRED_ALARM_FACETS, ALARM_EVENT_PHASES,
    ALARM_STATES, ALARM_FLAGS, THRESHOLD_ALARM_REGISTRY,
    resolve_threshold_alarm, is_alarm_service, is_valid_priority_type,
    resolve_alarm_priority, resolve_alarm_type,
)
from app.mapping.clinical_parameter_mapper import (
    map_clinical_numeric_value, get_decoded_numeric_value,
)
from app.mapping.clinical_parameter_registry import resolve_clinical_parameter
from app.mapping.hemodynamic_parameter_registry import resolve_hemodynamic_parameter
from app.mapping.ventilator_parameter_registry import resolve_ventilator_parameter
from app.mapping.unit_mapper import resolve_unit
from app.observations.clinical_eligibility import (
    validate_equipment_context, validate_observation_time,
    validate_abnormal_flags, is_json_numeric_safe,
)
from app.observations.value_decoder import decode_observation_value, CodedValue

# Section 5.6, printed page 377: generic and ECG lead-off share a code.
# Do not infer the specific detached lead from this code.
NON_THRESHOLD = {
    ('MDC', '196880', 'MDC_EVT_LEAD_OFF'): {
        '1.0.0.196880': 'Lead off', '1.7.0.196880': 'ECG lead off',
    },
    ('MDC', '196882', 'MDC_EVT_LEADS_OFF'): {
        '1.7.0.196882': 'ECG leads off',
    },
}
STANDARD_DELIMITERS = {
    'field': '|', 'component': '^', 'repetition': '~',
    'escape': '\\', 'subcomponent': '&',
}


def decode_inactivation(raw):
    """None is invalid for a present facet; absence handled by caller."""
    if not isinstance(raw, str):
        return None
    values = [] if raw == '' else raw.split('~')
    audio = {'audio-paused', 'audio-off'}
    visual = {'alarm-paused', 'alarm-off'}
    ack = {'alert-acknowledged'}
    if (len(values) != len(set(values)) or
            set(values) - (audio | visual | ack) or
            len(set(values) & audio) > 1 or len(set(values) & visual) > 1):
        return None
    return {'audio': next(iter(set(values) & audio), 'enabled'),
            'visual': next(iter(set(values) & visual), 'enabled'),
            'acknowledged_at_source': bool(set(values) & ack),
            'reported_values': values}


def _coded(record):
    decoded = decode_observation_value('CWE', record.get('value_raw'),
                                       result_status=record.get('result_status'))
    value = decoded.value
    if decoded.status != 'decoded' or not isinstance(value, CodedValue):
        return None
    if not all((value.identifier, value.text, value.coding_system)):
        return None
    # Initial profile: no alternate coding or extra components.
    if record['value_raw'].count('^') != 2:
        return None
    return (value.coding_system, value.identifier, value.text)


def _identity(record):
    if validate_equipment_context(record) is not None:
        return None
    kind = record['equipment_identifier_type']
    identifier = record['equipment_instance_id']
    return (kind, identifier.upper(), None, None) if kind == 'EUI-64' else (
        kind, identifier, record.get('equipment_namespace'),
        record.get('equipment_device_type_hint'))


def _threshold_source(record, path):
    # Strip the facet suffix only for the ordinary parameter registry lookup.
    # Keep the ORIGINAL observation value/unit pair so ranges never change units.
    if record.get('observation_code') != path.metric_id:
        return None
    candidate = dict(record, sub_id=path.source_path)
    mapped = None
    for resolver in (resolve_clinical_parameter, resolve_hemodynamic_parameter,
                     resolve_ventilator_parameter):
        mapped = map_clinical_numeric_value(candidate, parameter_resolver=resolver)
        if mapped is not None:
            break
    value = get_decoded_numeric_value(record)
    unit = resolve_unit(record.get('units_coding_system'), record.get('units_code'),
                        record.get('units_text'))
    if mapped is None or value is None or unit is None or not is_json_numeric_safe(value):
        return None
    return {'kind': 'threshold', 'observation_code': record['observation_code'],
            'observation_text': record.get('observation_text'),
            'coding_system': record.get('coding_system'),
            'measurement_source': mapped.measurement_source,
            'value': value, 'unit': unit.display_unit, 'unit_code': unit.code,
            'unit_coding_system': unit.coding_system,
            'reference_range_raw': record.get('reference_range'),
            'observed_at': record['observed_at']}


def aggregate_alarm_event(observations, *, message_type, service_identifier,
                          service_coding_system, admitted_at, discharged_at=None,
                          as_of, delimiters, obr_filler_order_raw=None,
                          obr_parent_raw=None):
    """One alert OBR -> one event, or a diagnostic unavailable result.

    Patient/encounter matching and sender authorization remain caller gates.
    Supporting parameter and waveform OBRs must not be passed here.
    """
    def unavailable(reason):
        return {'record_status': 'unavailable', 'event': None, 'reason': reason}

    if message_type != ALARM_MESSAGE_TYPE or not is_alarm_service(service_identifier, service_coding_system):
        return unavailable('unsupported_alarm_envelope')
    if delimiters != STANDARD_DELIMITERS:
        return unavailable('unsupported_alarm_delimiters')
    facets = {}
    identity = source_path = None
    for record in observations:
        path = resolve_alarm_containment(record.get('sub_id'))
        if path is None:
            return unavailable('invalid_alarm_containment')
        current_identity = _identity(record)
        if current_identity is None:
            return unavailable('unresolved_equipment')
        if identity is None:
            identity, source_path = current_identity, path.source_path
        if current_identity != identity or path.source_path != source_path:
            return unavailable('conflicting_alarm_source')
        if path.facet in facets:
            return unavailable('duplicate_alarm_facet')
        if record.get('result_status') not in ('R', 'F'):
            return unavailable('invalid_result_status')
        if path.facet != 2:
            definition = path.definition
            if (record.get('observation_code'), record.get('observation_text'),
                record.get('coding_system'), record.get('value_type')) != (
                definition.observation_code, definition.observation_text,
                definition.coding_system, definition.value_type):
                return unavailable('invalid_facet_definition')
        if path.facet != 1 and validate_abnormal_flags(record.get('abnormal_flags')):
            return unavailable('invalid_facet_flags')
        stamp = record.get('observed_at')
        if path.facet == 1 or stamp is not None:
            error = validate_observation_time(stamp, admitted_at, discharged_at, as_of=as_of)
            if error:
                return unavailable(error)
        facets[path.facet] = (record, path)
    if not REQUIRED_ALARM_FACETS.issubset(facets):
        return unavailable('missing_required_facet')
    def raw(n):
        return facets[n][0].get('value_raw')
    event_record, event_path = facets[1]
    phase, state, priority, alert_type = (raw(n) for n in (3, 4, 6, 7))
    if phase not in ALARM_EVENT_PHASES or state not in ALARM_STATES:
        return unavailable('invalid_phase_or_state')
    if not is_valid_priority_type(priority, alert_type):
        return unavailable('invalid_priority_type')
    flags = event_record.get('abnormal_flags')
    if not isinstance(flags, str):
        return unavailable('missing_alarm_flags')
    parts = flags.split('~')
    if 'DEMO' in parts or 'INV' in parts:
        return unavailable('invalid_or_demo_alarm')
    if (len(parts) not in (3, 4) or (len(parts) == 4 and parts[3] != '') or
            parts[0] not in ALARM_FLAGS or parts[1:3] != [priority, alert_type]):
        return unavailable('conflicting_alarm_flags')
    if (phase == 'start' and state != 'active' or
            phase == 'end' and state not in ('inactive', 'latched') or
            phase == 'reset' and state != 'inactive'):
        return unavailable('conflicting_phase_state')
    if (state in ('inactive', 'latched')) != (parts[0] == 'N'):
        return unavailable('conflicting_alarm_state_flag')
    coded = _coded(event_record)
    if coded is None:
        return unavailable('invalid_alarm_code')
    system, code, text = coded
    source_record, path = facets[2]
    threshold = resolve_threshold_alarm(system, code, text)
    if threshold is not None:
        if alert_type != 'SP':
            return unavailable('unsupported_threshold_category')
        if parts[0] not in (('H', 'E', 'N') if threshold.direction == 'high' else ('L', 'E', 'N')):
            return unavailable('conflicting_threshold_direction')
        error = validate_observation_time(source_record.get('observed_at'), admitted_at, discharged_at, as_of=as_of)
        if error:
            return unavailable(error)
        source = _threshold_source(source_record, path)
        label = threshold.label
    else:
        if (system, code) in THRESHOLD_ALARM_REGISTRY:
            return unavailable('invalid_alarm_code')
        label = NON_THRESHOLD.get(coded, {}).get(source_path)
        if label is None or alert_type != 'ST':
            return unavailable('unsupported_alarm_code_or_source')
        definition = path.definition
        if (source_record.get('observation_code'), source_record.get('observation_text'),
            source_record.get('coding_system'), source_record.get('value_type')) != (
            definition.observation_code, definition.observation_text,
            definition.coding_system, definition.value_type):
            return unavailable('invalid_source_facet')
        device = _coded(source_record)
        if device != ('MDC', '69953', 'MDC_DEV_MON_PT_PHYSIO_MULTI_PARAM_MDS'):
            return unavailable('unsupported_source_device')
        source = {'kind': 'device', 'coding_system': device[0], 'code': device[1], 'text': device[2]}
    if source is None:
        return unavailable('invalid_threshold_source')
    inactivation = decode_inactivation(raw(5)) if 5 in facets else None
    if 5 in facets and inactivation is None:
        return unavailable('invalid_inactivation_state')
    return {'record_status': 'available', 'reason': None, 'event': {
        'alarm': {'code': code, 'text': text, 'coding_system': system, 'label': label},
        'source_path': source_path,
        'equipment': {'equipment_identifier_type': identity[0], 'equipment_instance_id': identity[1],
                      'equipment_namespace': identity[2], 'equipment_device_type_hint': identity[3]},
        'source': source, 'event_phase': phase, 'alarm_state': state,
        'priority': priority, 'priority_label': resolve_alarm_priority(priority),
        'alert_type': alert_type, 'alert_type_label': resolve_alarm_type(alert_type),
        'alarm_flag': parts[0], 'inactivation_state': inactivation,
        'event_at': event_record['observed_at'],
        'obr_filler_order_raw': obr_filler_order_raw, 'obr_parent_raw': obr_parent_raw,
        'facets': {str(n): {'observation_id': r.get('observation_id'), 'sub_id': r['sub_id'],
                           'result_status': r['result_status'], 'observed_at': r.get('observed_at')}
                   for n, (r, _) in facets.items()},
    }}
