"""Synthetic R40 local-only ingestion acceptance; no clinical alarm retrieval."""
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


async def inspect(visit, controls):
    await connect_to_db()
    try:
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            assert await conn.fetchval('SELECT current_database()') == 'cis_db_extended_test'
            rows = await conn.fetch('''SELECT im.message_control_id, im.processing_status,
                og.group_index, og.observation_code, og.match_status, og.match_method,
                og.obr_parent_raw, a.external_visit_id, count(o.observation_id) AS n
                FROM integration_messages im JOIN observation_groups og USING(integration_message_id)
                JOIN observations o USING(observation_group_id)
                LEFT JOIN admissions a ON a.admission_id=og.resolved_admission_id
                WHERE im.message_type='ORU^R40^ORU_R40' AND im.message_control_id=ANY($1::text[])
                GROUP BY im.integration_message_id,og.observation_group_id,a.admission_id
                ORDER BY im.message_control_id,og.group_index''',controls)
            assert len(rows)==4, rows
            assert [r['n'] for r in rows]==[7,1,7,6],rows
            assert all(r['processing_status']=='processed' for r in rows)
            assert all(r['match_status']=='matched' and r['match_method']=='patient_and_encounter' and r['external_visit_id']==visit for r in rows[:3]),rows
            assert rows[2]['obr_parent_raw'].startswith('^123&')
            assert rows[3]['external_visit_id'] is None and rows[3]['match_status']!='matched',rows
            facets=await conn.fetch('''SELECT im.message_control_id,o.value_raw,o.observed_at
                FROM observations o JOIN observation_groups og USING(observation_group_id)
                JOIN integration_messages im USING(integration_message_id)
                WHERE im.message_control_id=ANY($1::text[]) AND o.observation_code='68483'
                ORDER BY im.message_control_id''',controls)
            assert [r['value_raw'] for r in facets]==['audio-paused~alert-acknowledged',''],facets
            assert all(r['observed_at'] is None for r in facets)
            outbox=await conn.fetch('''SELECT io.status,io.attempt_count FROM integration_outbox io
                JOIN admissions a USING(admission_id) WHERE a.external_visit_id=$1''',visit)
            assert [(r['status'],r['attempt_count']) for r in outbox]==[('pending',0)]
            print('[PASS] Four OBR groups, 21 OBXs, parent and inactivation values preserved, anonymous event unresolved')
    finally:
        await close_db_connection()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--confirm-local-test-db',action='store_true',required=True)
    parser.parse_args()
    if DB_NAME!='cis_db_extended_test' or DB_HOST not in ('127.0.0.1','localhost','::1'):
        raise RuntimeError('Use isolated local extended test database')
    # Verify the database before transmitting any fixtures.
    async def check_db():
        await connect_to_db()
        try:
            pool=await get_db_pool()
            async with pool.acquire() as conn:
                assert await conn.fetchval('SELECT current_database()')=='cis_db_extended_test'
                assert await conn.fetchval("SELECT EXISTS (SELECT 1 FROM information_schema.columns WHERE table_name='observation_groups' AND column_name='obr_parent_raw')")
        finally:
            await close_db_connection()
    asyncio.run(check_db())
    run=uuid4().hex[:12].upper()
    mrn,visit,bed=(f'FIXTURE-{kind}-{run}' for kind in ('MRN','REG','BED'))
    now=datetime.now(WIB).replace(microsecond=0)
    admitted=now-timedelta(hours=2)
    print('Synthetic visit:',visit,flush=True)
    result=create_fixture_admission(run,mrn,visit,bed,admitted)
    assert result['status']=='accepted' and result['delivery_status']=='pending'
    controls=[]
    for i,kwargs in enumerate((dict(supporting=True),dict(phase='end',parent=123,inactivation=''),dict(anonymous=True,inactivation=None)),1):
        control=f'FIXTURE-ORU-{run}-{i:02d}'
        payload=build_alarm_event(mrn=mrn,visit=visit,bed=bed,observed_at=admitted+timedelta(minutes=i*5),control_id=control,**kwargs)
        for _ in range(2):
            ack=asyncio.run(replay_message(payload,control))
            assert ack.split('\r',1)[0].split('|')[8]=='ACK^R40^ACK'
        controls.append(control)
        print('[PASS] R40 event',i,'and duplicate ACK')
    query=urlencode(dict(start_date=admitted.date().isoformat(),end_date=now.date().isoformat()))
    for category in ('observations','hemodynamics','ventilator','infusions'):
        api_request(f'/{category}/{visit}/latest',expected_status=404)
        assert api_request(f'/{category}/{visit}?{query}')['records']==[]
    print('[PASS] All four clinical APIs exclude R40')
    asyncio.run(inspect(visit,controls))
    print('ALL ALARM INGESTION CHECKS PASSED')

if __name__=='__main__':
    main()
