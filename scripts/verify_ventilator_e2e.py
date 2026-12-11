"""Phase 9.9.5D: synthetic loopback-only ventilator acceptance.
Run only with API and MLLP listener connected to cis_db_extended_test.
"""
import argparse
import asyncio
from datetime import datetime, timedelta
from urllib.parse import urlencode
from uuid import uuid4

from scripts.verify_hemodynamics_e2e import build_payload, metric, HR, ET
from scripts.replay_mindray_fixture import replay_message
from scripts.verify_mindray_fixtures import create_fixture_admission
from scripts.verify_strict_retrieval import api_request, WIB, FIELDS

# Independent expectations from Mindray v35.0, section 5.1 and 5.5.9.
RR = ('264928', 'MDC_DIM_RESP_PER_MIN')
PCT = ('262688', 'MDC_DIM_PERCENT')
PRESS = ('266048', 'MDC_DIM_CM_H2O')
DIM = ('262656', 'MDC_DIM_DIMLESS')
MMHG = ('266016', 'MDC_DIM_MMHG')
MODE = ('184352', 'MDC_VENT_MODE')
NUMERIC = {
    'respiratory_rate_measured': (('152490', 'MDC_VENT_RESP_BTSD_PSAZC_RATE'), RR, 22),
    'respiratory_rate_set': (('16928802', 'MDC_VENT_RESP_RATE_SETTING'), RR, 16),
    'fio2_measured': (('152196', 'MDC_CONC_AWAY_O2_INSP'), PCT, 39),
    'fio2_set': (('16930360', 'MDC_CONC_GASDLV_O2_INSP_SETTING'), PCT, 40),
    'peep_measured': (('151976', 'MDC_VENT_PRESS_AWAY_END_EXP_POS'), PRESS, 5.2),
    'peep_set': (('16929192', 'MDC_VENT_PRESS_AWAY_END_EXP_POS_SETTING'), PRESS, 5),
    'peak_pressure': (('151817', 'MDC_PRESS_AWAY_INSP_PEAK'), PRESS, 22),
}
MEASURED = tuple(f for f in NUMERIC if not f.endswith('_set'))
SETTINGS = tuple(f for f in NUMERIC if f.endswith('_set'))
ALL = ('ventilation_mode', *NUMERIC)
UNITS = {'264928': 'breaths/min', '262688': '%', '266048': 'cmH2O'}
EQUIPMENT = '661000049B000205'
VCV = dict(code='50005', text='MNDRY_VENT_MODE_VCV', coding_system='99MNDRY', label='Volume Control Ventilation')
PCV = dict(code='50011', text='MNDRY_VENT_MODE_PCV', coding_system='99MNDRY', label='Pressure Control Ventilation')


def numeric(field, *, value=None, unit=None, status='R'):
    pair, default_unit, default_value = NUMERIC[field]
    return metric(pair, '1.13.1', default_value if value is None else value,
                  default_unit if unit is None else unit, status=status)


def mode(code, text, status='R'):
    return metric(MODE, '1.13.3', f'{code}^{text}^99MNDRY', DIM, status=status)


def mode_row(definition, status='R'):
    return mode(definition['code'], definition['text'], status)


def expected_numeric(fields):
    return {f: NUMERIC[f][2] for f in fields}


SCENARIOS = [
    ('complete', [mode_row(VCV, 'F')] + [numeric(f) for f in NUMERIC],
     {'ventilation_mode': VCV, **expected_numeric(NUMERIC)}, {}),
    ('settings_only', [numeric(f) for f in SETTINGS], expected_numeric(SETTINGS), {}),
    ('measured_only', [numeric(f) for f in MEASURED], expected_numeric(MEASURED), {}),
    ('mode_change', [mode_row(PCV)], {'ventilation_mode': PCV}, {}),
    ('unknown_mode', [mode('99999', 'UNKNOWN_MODE')], {}, {'ventilation_mode': 'invalid'}),
    ('competing_modes', [mode_row(VCV), mode_row(PCV)], {}, {'ventilation_mode': 'ambiguous'}),
    ('fio2_mmhg', [numeric('fio2_measured', value=300, unit=MMHG)], {}, {'fio2_measured': 'invalid'}),
    ('basic_only', [metric(HR, '1.7.4', 84, ('264864', 'MDC_DIM_BEAT_PER_MIN'))], None, {}),
    ('hemodynamics_only', [metric(ET, '1.8.1', 38)], None, {}),
]


def build_ventilator_payload(rows, **kwargs):
    # Existing builder supplies a synthetic envelope, root, timestamps and equipment.
    payload, control = build_payload(rows, **kwargs)
    segments = payload.rstrip('\r').split('\r')
    for index, segment in enumerate(segments):
        fields = segment.split('|')
        if fields[0] == 'OBX' and fields[3] == '184352^MDC_VENT_MODE^MDC':
            fields[2] = 'CNE'
            segments[index] = '|'.join(fields)
    return '\r'.join(segments) + '\r', control


def verify(record, expected, exceptions, observed, visit, bed, name):
    assert record['visit_number'] == visit
    assert datetime.fromisoformat(record['observed_at'].replace('Z', '+00:00')) == observed
    assert record['location_status'] == 'resolved'
    assert record['location']['bed_code'] == bed
    assert record['unresolved'] == []
    assert len(record['groups']) == 1
    group = record['groups'][0]
    assert group['identity'] == dict(equipment_identifier_type='EUI-64',
        equipment_instance_id=EQUIPMENT, equipment_namespace=None,
        equipment_device_type_hint=None, module_path='1.13')
    assert group['ventilation_mode'] == expected.get('ventilation_mode')
    assert group['measured'] == {f: expected.get(f) for f in MEASURED}
    assert group['settings'] == {f: expected.get(f) for f in SETTINGS}
    counts = dict(available=0, missing=0, invalid=0, ambiguous=0)
    assert set(group['measurements']) == set(ALL)
    for field in ALL:
        state = exceptions.get(field, 'available' if field in expected else 'missing')
        meta = group['measurements'][field]
        if field == 'ventilation_mode':
            unit, source, code, channel = '1', 'VENTILATOR_MODE', '184352', '1.13.3'
        else:
            pair, u, _ = NUMERIC[field]
            unit, code, channel = UNITS[u[0]], pair[0], '1.13.1'
            source = 'VENTILATOR_SETTING' if field in SETTINGS else 'VENTILATOR_MEASURED'
        assert (meta['unit'], meta['measurement_source'], meta['observation_code'], meta['coding_system']) == (unit, source, code, 'MDC')
        assert meta['status'] == state
        assert meta['candidate_count'] == {'available': 1, 'missing': 0, 'invalid': 1, 'ambiguous': 2}[state]
        if state == 'available':
            confirmed = name == 'complete' and field == 'ventilation_mode'
            assert meta['result_status'] == ('F' if confirmed else 'R')
            assert meta['confirmed_by_user'] is confirmed
            assert meta['equipment_instance_id'] == EQUIPMENT
            assert meta['sub_id'] == f'{channel}.{code}'
            assert meta['observation_id'] is not None
            assert datetime.fromisoformat(meta['observed_at'].replace('Z', '+00:00')) == observed
        else:
            assert meta['observation_id'] is None
        counts[state] += 1
    status = 'complete' if counts['available'] == 8 else 'partial' if counts['available'] else 'unavailable'
    assert record['record_status'] == group['record_status'] == status
    summary = {'supported_parameters': 8, **{k + '_parameters': v for k, v in counts.items()}}
    assert group['summary'] == summary
    assert record['summary'] == {**summary, 'measurement_groups': 1, 'unresolved_observations': 0,
        'recognized_observations': 8 - counts['missing'] + counts['ambiguous']}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--confirm-local-test-db', required=True, action='store_true',
        help='Confirm both servers use cis_db_extended_test and outbound delivery is disabled')
    parser.parse_args()
    run = uuid4().hex[:12].upper()
    mrn, visit, bed = (f'FIXTURE-{kind}-{run}' for kind in ('MRN', 'REG', 'BED'))
    now = datetime.now(WIB).replace(microsecond=0)
    admitted = now - timedelta(hours=2)
    query = dict(start_date=admitted.date().isoformat(), end_date=now.date().isoformat())
    vent, basic, hemo = (f'/{category}/{visit}' for category in ('ventilator', 'observations', 'hemodynamics'))
    print(f'Synthetic visit: {visit}', flush=True)
    admission = create_fixture_admission(run, mrn, visit, bed, admitted)
    assert admission['status'] == 'accepted' and admission['delivery_status'] == 'pending'
    for path in (vent, basic, hemo):
        api_request(path + '/latest', expected_status=404)
        assert api_request(path + '?' + urlencode(query))['records'] == []
    api_request(vent + '/latest', authenticated=False, expected_status=401)
    api_request(vent + '?' + urlencode(dict(query, limit=501)), expected_status=422)
    records = []
    replay_payload = replay_control = None
    for index, (name, rows, expected, exceptions) in enumerate(SCENARIOS, 1):
        observed = admitted + timedelta(minutes=index * 5)
        payload, control = build_ventilator_payload(rows, mrn=mrn, visit=visit, bed=bed,
            observed_at=observed, control_id=f'FIXTURE-ORU-{run}-{index:02d}')
        asyncio.run(replay_message(payload, control))
        record = api_request(vent + '/latest')
        try:
            if expected is not None:
                verify(record, expected, exceptions, observed, visit, bed, name)
                records.append(record)
                replay_payload, replay_control = payload, control
            else:
                assert record == records[-1]
            if index < 8:
                api_request(basic + '/latest', expected_status=404)
            else:
                current = api_request(basic + '/latest')
                assert current['vital_signs'] == {f: 84 if f == 'heart_rate' else None for f in FIELDS}
            if index < 9:
                api_request(hemo + '/latest', expected_status=404)
            else:
                current = api_request(hemo + '/latest')
                assert len(current['groups']) == 1
                assert current['groups'][0]['values'] == {'etco2': 38}
        except AssertionError:
            print(f'[FAIL] {name}: {record}', flush=True)
            raise
        print(f'[PASS] {index:02d} {name}', flush=True)
    asyncio.run(replay_message(replay_payload, replay_control))
    assert api_request(vent + '/latest') == records[-1]
    assert api_request(vent + '?' + urlencode(query))['records'] == records
    for path in (basic, hemo):
        assert len(api_request(path + '?' + urlencode(query))['records']) == 1
    paged = []
    for offset in (0, 3, 6):
        page = api_request(vent + '?' + urlencode(dict(query, limit=3, offset=offset)))
        assert page['pagination']['has_more'] is (offset < 6)
        assert len(page['records']) == min(3, len(records) - offset)
        paged.extend(page['records'])
    assert paged == records
    print('[PASS] Duplicate replay, category history and pagination')
    print('ALL VENTILATOR E2E CHECKS PASSED')
    print(f'Visit: {visit}; expected groups: {len(SCENARIOS)}; OBXs: {sum(len(s[1])+1 for s in SCENARIOS)}')


if __name__ == '__main__':
    main()
