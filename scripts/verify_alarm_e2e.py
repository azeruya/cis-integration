"""Local synthetic R40 end-to-end acceptance. Run without python -O."""
import argparse
import asyncio
from datetime import datetime, timedelta
from uuid import uuid4
from urllib.parse import urlencode
from app.config import DB_NAME, DB_HOST
from app.database.connection import connect_to_db, close_db_connection, get_db_pool
from scripts.alarm_event_fixtures import build_alarm_event
from scripts.replay_mindray_fixture import replay_message
from scripts.verify_mindray_fixtures import create_fixture_admission
from scripts.verify_strict_retrieval import api_request, WIB


def transform(payload, scenario):
    rows = []
    for line in payload.split('\r'):
        if not line:
            continue
        fields = line.split('|')
        if fields[0] == 'OBX' and len(fields) > 5:
            n = fields[4].split('.')[-1]
            if scenario == 'technical':
                fields[4] = '1.7.0.196880.' + n
                if n == '1':
                    fields[5] = '196880^MDC_EVT_LEAD_OFF^MDC'
                    fields[8] = 'A~PH~ST'
                elif n == '2':
                    fields[2:4] = ['CWE', '68480^MDC_ATTR_ALERT_SOURCE^MDC']
                    fields[5:8] = ['69953^MDC_DEV_MON_PT_PHYSIO_MULTI_PARAM_MDS^MDC', '', '']
                    fields[14] = ''
                elif n == '7':
                    fields[5] = 'ST'
            elif n == '1' and scenario == 'demo':
                fields[8] += '~DEMO'
            elif n == '1' and scenario == 'conflict':
                fields[8] = 'L~PM~SP'
        rows.append('|'.join(fields))
    return '\r'.join(rows) + '\r'


async def inspect(visit=None, controls=None):
    await connect_to_db()
    try:
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            assert await conn.fetchval('SELECT current_database()') == 'cis_db_extended_test'
            if controls is None:
                assert await conn.fetchval("SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='observation_groups' AND column_name='obr_parent_raw')")
                return
            rows = await conn.fetch('''SELECT im.message_control_id, im.processing_status,
                og.group_index, og.match_status, og.match_method, a.external_visit_id,
                count(o.observation_id) AS n FROM integration_messages im
                JOIN observation_groups og USING(integration_message_id)
                JOIN observations o USING(observation_group_id)
                LEFT JOIN admissions a ON a.admission_id=og.resolved_admission_id
                WHERE im.message_type='ORU^R40^ORU_R40' AND im.message_control_id=ANY($1::text[])
                GROUP BY im.integration_message_id,og.observation_group_id,a.admission_id
                ORDER BY im.message_control_id,og.group_index''', controls)
            assert [r['n'] for r in rows] == [7,1,7,7,6,7,7,6], rows
            assert all(r['processing_status']=='processed' for r in rows), rows
            assert all(r['match_status']=='matched' and r['match_method']=='patient_and_encounter' and r['external_visit_id']==visit for r in rows[:-1]), rows
            assert rows[-1]['external_visit_id'] is None and rows[-1]['match_status']!='matched'
            outbox = await conn.fetch('''SELECT io.status,io.attempt_count FROM integration_outbox io
                JOIN admissions a USING(admission_id) WHERE a.external_visit_id=$1''', visit)
            assert [(r['status'],r['attempt_count']) for r in outbox]==[('pending',0)]
            print('[PASS] Eight OBR groups, 48 OBXs, anonymous unresolved, zero outbound attempts')
    finally:
        await close_db_connection()


def check_record(record, scenario, stamp):
    assert record['message_type']=='ORU^R40^ORU_R40'
    assert record['record_semantics']=='reported_event'
    assert datetime.fromisoformat(record['observed_at'].replace('Z','+00:00')) == stamp
    assert datetime.fromisoformat(record['received_at'].replace('Z','+00:00')) >= stamp
    if scenario in ('demo','conflict'):
        assert record['record_status']=='unavailable' and record['event'] is None, record
        assert record['reason']=={'demo':'invalid_or_demo_alarm','conflict':'conflicting_alarm_flags'}[scenario], record
        return
    assert record['record_status']=='available', record
    e=record['event']
    assert datetime.fromisoformat(e['event_at'].replace('Z','+00:00'))==stamp
    assert e['priority']=='PH'
    assert e['facets']['3']['observed_at'] is None
    if scenario=='technical':
        assert e['alarm']['code']=='196880' and e['source']['kind']=='device' and e['alert_type']=='ST', e
    else:
        assert e['source']['kind']=='threshold' and e['source']['value']==88 and e['source']['unit']=='%', e
        assert e['source']['reference_range_raw']=='90-100'
    if scenario=='end':
        assert e['event_phase']=='end' and e['alarm_state']=='latched'
        assert e['obr_parent_raw'].startswith('^123&')
        assert e['inactivation_state']['audio']=='enabled' and not e['inactivation_state']['acknowledged_at_source']
    elif scenario=='absent':
        assert e['inactivation_state'] is None and '5' not in e['facets']
    else:
        assert e['event_phase']=='start' and e['alarm_state']=='active'
        assert e['inactivation_state']['audio']=='audio-paused' and e['inactivation_state']['acknowledged_at_source']


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--confirm-local-test-db', action='store_true', required=True)
    p.parse_args()
    if not __debug__ or DB_NAME!='cis_db_extended_test' or DB_HOST not in ('127.0.0.1','localhost','::1'):
        raise RuntimeError('Use isolated local extended test database and assertions enabled')
    asyncio.run(inspect())
    run=uuid4().hex[:12].upper()
    mrn,visit,bed=(f'FIXTURE-{kind}-{run}' for kind in ('MRN','REG','BED'))
    now=datetime.now(WIB).replace(microsecond=0)
    admitted=now-timedelta(hours=2)
    print('Synthetic visit:',visit,flush=True)
    result=create_fixture_admission(run,mrn,visit,bed,admitted)
    assert result['status']=='accepted' and result['delivery_status']=='pending'
    endpoint=f'/alarms/{visit}'
    api_request(endpoint+'/latest', expected_status=404)
    api_request(endpoint+'/latest', authenticated=False, expected_status=401)
    controls=[]; expected=[]
    scenarios=[('start',dict(supporting=True)),('end',dict(phase='end',parent=123,inactivation='')),('technical',{}),('absent',dict(inactivation=None)),('demo',{}),('conflict',{}),('anonymous',dict(anonymous=True,inactivation=None))]
    for i,(name,kwargs) in enumerate(scenarios,1):
        stamp=admitted+timedelta(minutes=i*5)
        control=f'FIXTURE-ORU-{run}-{i:02d}'
        payload=transform(build_alarm_event(mrn=mrn,visit=visit,bed=bed,observed_at=stamp,control_id=control,**kwargs),name)
        for _ in range(2):
            ack=asyncio.run(replay_message(payload,control))
            assert ack.split('\r',1)[0].split('|')[8]=='ACK^R40^ACK'
        controls.append(control)
        record=api_request(endpoint+'/latest')
        if name!='anonymous':
            check_record(record,name,stamp)
            expected.append(record['observation_group_id'])
        else:
            assert record['observation_group_id']==expected[-1]
        print('[PASS]',name,flush=True)
    query=urlencode(dict(start_date=admitted.date().isoformat(),end_date=now.date().isoformat()))
    history=api_request(endpoint+'?'+query)
    assert [r['observation_group_id'] for r in history['records']]==expected
    for offset in (0,2,4):
        page=api_request(endpoint+'?'+query+f'&limit=2&offset={offset}')
        assert [r['observation_group_id'] for r in page['records']]==expected[offset:offset+2]
        assert page['pagination']['has_more']==(offset<4)
    api_request(endpoint+'?'+query+'&limit=0',expected_status=422)
    for category in ('observations','hemodynamics','ventilator','infusions'):
        api_request(f'/{category}/{visit}/latest',expected_status=404)
        assert api_request(f'/{category}/{visit}?{query}')['records']==[]
    print('[PASS] Authentication, chronology, pagination, category isolation')
    asyncio.run(inspect(visit,controls))
    print('ALL ALARM E2E CHECKS PASSED')

if __name__=='__main__':
    main()
