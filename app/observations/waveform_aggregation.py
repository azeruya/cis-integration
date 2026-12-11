"""Reconstruct bounded waveform samples; never infer cross-OBR equipment identity."""
import json
from decimal import Decimal, localcontext

from app.mapping.waveform_containment import resolve_waveform_containment
from app.mapping.waveform_registry import (
    is_bounded_waveform_service, WAVEFORM_MESSAGE_TYPE,
    WAVEFORM_SAMPLE_RATE_UNITS, MAX_BOUNDED_WAVEFORMS,
)
from app.observations.waveform_decoder import prepare_waveform_observation
from app.observations.value_interpreter import DEFAULT_DELIMITERS
from app.observations.clinical_eligibility import (
    validate_equipment_context, validate_observation_time,
    is_aware_datetime, is_json_numeric_safe,
)
from app.mapping.clinical_parameter_mapper import get_decoded_numeric_value


def payload(value):
    if isinstance(value, str):
        try:
            return json.loads(value)
        except (ValueError, TypeError):
            return None
    return value


def decode_array(row):
    # Recheck persisted JSON against original wire representation.
    decoded = prepare_waveform_observation({
        'observation_id_components': {'identifier': row.get('observation_code'),
                                      'coding_system': row.get('coding_system')},
        'sub_id': row.get('sub_id'), 'value_type': row.get('value_type'),
        'value': row.get('value_raw'), 'status': row.get('result_status'),
    }, DEFAULT_DELIMITERS)
    expected = payload(decoded['value_decoded'])
    actual = payload(row.get('value_decoded'))
    if decoded['value_decode_status'] != 'decoded' or row.get('value_decode_status') != 'decoded':
        raise ValueError('invalid_waveform_array')
    if json.dumps(expected, sort_keys=True) != json.dumps(actual, sort_keys=True):
        raise ValueError('inconsistent_waveform_array')
    return expected


def identity(row):
    if validate_equipment_context(row) is not None:
        return None
    kind = row['equipment_identifier_type']
    return (kind, row['equipment_instance_id'].upper() if kind == 'EUI-64' else row['equipment_instance_id'],
            None if kind == 'EUI-64' else row.get('equipment_namespace'),
            None if kind == 'EUI-64' else row.get('equipment_device_type_hint'))


def unit_matches(row, code, text):
    return (row.get('units_coding_system') == 'MDC' and row.get('units_code') == code
            and row.get('units_text') in (None, '', text))


def no_unit(row):
    return all(row.get(k) in (None, '') for k in ('units_code', 'units_text', 'units_coding_system'))


def number(row):
    value = get_decoded_numeric_value(row)
    if value is None or not is_json_numeric_safe(value):
        raise ValueError('invalid_waveform_numeric_metadata')
    return value


def duration_seconds(start, end):
    delta = end - start
    return Decimal(delta.days * 86400 + delta.seconds) + Decimal(delta.microseconds) / 1000000


def reconstruct(roles, definition, start, end):
    if not {'samples', 'sample_rate', 'resolution'} <= roles.keys():
        raise ValueError('missing_waveform_metadata')
    sample = roles['samples']
    if not (no_unit(sample) or unit_matches(sample, '262656', 'MDC_DIM_DIMLESS')):
        raise ValueError('invalid_adc_unit')
    raw = decode_array(sample)['samples']
    rate_row = roles['sample_rate']
    rate_unit = WAVEFORM_SAMPLE_RATE_UNITS.get((rate_row.get('units_coding_system'), rate_row.get('units_code')))
    if rate_unit is None or rate_row.get('units_text') not in (None, '', rate_unit):
        raise ValueError('invalid_sample_rate_unit')
    rate = number(rate_row)
    if rate <= 0:
        raise ValueError('invalid_sample_rate')
    resolution_row = roles['resolution']
    if not unit_matches(resolution_row, definition.unit_code, definition.unit_text):
        raise ValueError('invalid_resolution_unit')
    resolution = number(resolution_row)
    if resolution <= 0:
        raise ValueError('invalid_resolution')
    with localcontext() as ctx:
        ctx.prec = 50
        duration = duration_seconds(start, end)
        # Exact count policy for initial six-second snapshot profile.
        if rate * duration != len(raw):
            raise ValueError('waveform_sample_count_mismatch')
        bounds = None
        if 'sample_range' in roles:
            if not no_unit(roles['sample_range']):
                raise ValueError('invalid_sample_range_unit')
            decoded = decode_array(roles['sample_range'])
            bounds = (decoded['minimum'], decoded['maximum'])
        marker = None
        if 'invalid_marker' in roles:
            if not no_unit(roles['invalid_marker']):
                raise ValueError('invalid_marker_unit')
            v = number(roles['invalid_marker'])
            if v != v.to_integral_value() or not -2147483648 <= v <= 2147483647:
                raise ValueError('invalid_sample_marker')
            marker = int(v)
        values = []
        for count in raw:
            if count == marker:
                values.append(None)
            elif bounds is not None and not bounds[0] <= count <= bounds[1]:
                # Do not assume undocumented sentinel values or clip the trace.
                raise ValueError('sample_outside_reported_range')
            else:
                scaled = Decimal(count) * resolution
                if not is_json_numeric_safe(scaled):
                    raise ValueError('unsafe_scaled_amplitude')
                values.append(scaled)
        offsets = None
        if 'pacing_offsets' in roles:
            row = roles['pacing_offsets']
            if not unit_matches(row, '264338', 'MDC_DIM_MILLI_SEC'):
                raise ValueError('invalid_pacing_offset_unit')
            offsets = [Decimal(v) for v in decode_array(row)['offsets']]
            if any(v < 0 or v >= duration * 1000 for v in offsets):
                raise ValueError('pacing_offset_outside_interval')
            if offsets != sorted(set(offsets)):
                raise ValueError('unordered_or_duplicate_pacing_offsets')
        return dict(sample_rate_hz=rate, sample_interval_seconds=Decimal(1)/rate,
                    resolution=resolution, unit=definition.unit_label,
                    sample_count=len(raw), invalid_sample_count=values.count(None),
                    raw_samples=raw, samples=values, sample_range=bounds,
                    invalid_marker=marker, pacing_offsets_ms=offsets,
                    recording_start_at=start, recording_end_at=end,
                    provenance={k: v.get('observation_id') for k, v in roles.items()})


def aggregate_waveform_group(observations, *, message_type, service_identifier,
                             service_coding_system, start_at, end_at, admitted_at,
                             discharged_at=None, as_of, delimiters):
    """One OBR only. Caller must separately verify message/encounter/alarm scope."""
    def unavailable(reason):
        return {'record_status': 'unavailable', 'reason': reason, 'waveforms': []}
    if message_type != WAVEFORM_MESSAGE_TYPE or not is_bounded_waveform_service(service_identifier, service_coding_system):
        return unavailable('unsupported_waveform_service')
    if delimiters != DEFAULT_DELIMITERS:
        return unavailable('unsupported_waveform_delimiters')
    if validate_observation_time(start_at, admitted_at, discharged_at, as_of=as_of):
        return unavailable('invalid_waveform_start')
    if not is_aware_datetime(end_at) or end_at <= start_at or end_at > as_of or (discharged_at is not None and end_at > discharged_at):
        return unavailable('invalid_waveform_end')
    grouped = {}
    for row in observations:
        found = resolve_waveform_containment(row.get('sub_id'), row.get('coding_system'),
                    row.get('observation_code'), row.get('value_type'), row.get('observation_text'))
        if found is None:
            return unavailable('unsupported_waveform_observation')
        key = identity(row)
        if key is None:
            return unavailable('unresolved_waveform_equipment')
        if row.get('result_status') not in ('R', 'F') or row.get('abnormal_flags') not in (None, ''):
            return unavailable('invalid_waveform_observation')
        at = row.get('observed_at')
        if at is not None and (not is_aware_datetime(at) or not start_at <= at <= end_at):
            return unavailable('invalid_waveform_observation_time')
        group = grouped.setdefault((key, found.waveform_path), (found.waveform, {}))
        if found.role in group[1]:
            return unavailable('duplicate_waveform_role')
        group[1][found.role] = row
    if not grouped or len(grouped) > MAX_BOUNDED_WAVEFORMS:
        return unavailable('invalid_waveform_group_count')
    results = []
    for (key, path), (definition, roles) in grouped.items():
        try:
            result = reconstruct(roles, definition, start_at, end_at)
        except (ValueError, ArithmeticError) as exc:
            return unavailable(str(exc))
        result.update(field_name=definition.field_name, waveform_path=path,
                      equipment_identity=dict(zip(('equipment_identifier_type', 'equipment_instance_id',
                            'equipment_namespace', 'equipment_device_type_hint'), key)))
        results.append(result)
    valid_count = sum(r['sample_count'] - r['invalid_sample_count'] for r in results)
    invalid_count = sum(r['invalid_sample_count'] for r in results)
    return dict(record_status='unavailable' if not valid_count else 'partial' if invalid_count else 'available',
                reason='all_samples_invalid' if not valid_count else None,
                waveforms=results)
