"""Bounded R40 waveform representation decoding, not clinical eligibility."""
import json
import re
from decimal import Decimal

from app.observations.value_interpreter import DEFAULT_DELIMITERS, prepare_decoded_observation
from app.integration.equipment_resolver import parse_containment_path

# Manual sections 4.4.1.1.6 and 6.4. Scope is deliberately representation-only.
MAX_RAW = 65536
MAX_SAMPLES = 10000
INTEGER = re.compile(r'[+-]?[0-9]{1,10}', re.ASCII)
DECIMAL = re.compile(r'[+-]?[0-9]{1,16}(?:\.[0-9]{1,16})?', re.ASCII)


def fields(status, reason=None, payload=None):
    return {'value_decode_status': status, 'value_decode_reason': reason,
            'value_decoded': None if payload is None else json.dumps(payload, allow_nan=False)}


def array_role(observation):
    identifier = observation.get('observation_id_components') or {}
    code = identifier.get('identifier')
    if identifier.get('coding_system') != 'MDC':
        return None
    path = parse_containment_path(observation.get('sub_id'))
    if path is None:
        return None
    extension = path['extension_id']
    kind = observation.get('value_type')
    if kind == 'NA' and extension is None and path['metric_id'] == code:
        return 'samples'
    if kind == 'NM' and code == '68323' and extension == '3':
        return 'sample_range'
    if kind == 'NA' and code == '664069' and extension == '5' and path['metric_id'] == '131330':
        return 'pacing_offsets'
    return None


def prepare_waveform_observation(observation, delimiters=None):
    """Called only for the R40 bounded waveform OBR. Keep unsupported raw data."""
    role = array_role(observation)
    if role is None:
        return prepare_decoded_observation(observation, delimiters)
    if observation.get('status') == 'X':
        return fields('invalid', 'invalid_result_status')
    raw = observation.get('value')
    if raw is None or raw == '':
        return fields('missing', 'empty_waveform_value')
    if delimiters != DEFAULT_DELIMITERS:
        return fields('unsupported', 'unsupported_waveform_delimiters')
    if not isinstance(raw, str) or len(raw) > MAX_RAW:
        return fields('invalid', 'waveform_raw_limit')
    if raw.count('^') >= MAX_SAMPLES:
        return fields('invalid', 'waveform_sample_limit')
    tokens = raw.split('^')
    if role == 'pacing_offsets':
        if not all(DECIMAL.fullmatch(t) for t in tokens):
            return fields('invalid', 'malformed_pacing_offsets')
        values = [Decimal(t) for t in tokens]
        if any(v < 0 for v in values):
            return fields('invalid', 'negative_pacing_offset')
        return fields('decoded', payload={'kind': role, 'offsets': [format(v, 'f') for v in values]})
    if not all(INTEGER.fullmatch(t) for t in tokens):
        return fields('invalid', 'malformed_waveform_integer_array')
    values = [int(t) for t in tokens]
    if any(not -2147483648 <= v <= 2147483647 for v in values):
        return fields('invalid', 'waveform_integer_out_of_range')
    if role == 'sample_range':
        if len(values) != 2 or values[0] > values[1]:
            return fields('invalid', 'invalid_waveform_range')
        return fields('decoded', payload={'kind': role, 'minimum': values[0], 'maximum': values[1]})
    return fields('decoded', payload={'kind': role, 'samples': values})
