"""Local-only pump ingestion acceptance, not clinical pump retrieval."""
import argparse
import asyncio
from datetime import datetime, timedelta
from uuid import uuid4
from urllib.parse import urlencode

from app.config import DB_NAME, DB_HOST
from app.database.connection import connect_to_db, close_db_connection, get_db_pool
from scripts.pump_event_fixtures import build_pump_event
from scripts.replay_mindray_fixture import replay_message
from scripts.verify_mindray_fixtures import create_fixture_admission
from scripts.verify_strict_retrieval import api_request, WIB


async def inspect(visit, controls):
    await connect_to_db()
    try:
        pool = await get_db_pool()
        async with pool.acquire() as conn:
            assert await conn.fetchval('SELECT current_database()') == 'cis_db_extended_test'
            rows = await conn.fetch('''
                SELECT im.message_control_id, im.message_type, im.processing_status,
                       og.match_status, og.match_method, og.observation_code,
                       og.coding_system, a.external_visit_id,
                       count(o.observation_id) AS n
                FROM integration_messages im
                JOIN observation_groups og USING (integration_message_id)
                JOIN observations o USING (observation_group_id)
                LEFT JOIN admissions a ON a.admission_id=og.resolved_admission_id
                WHERE im.message_control_id = ANY($1::text[])
                GROUP BY im.integration_message_id, og.observation_group_id, a.admission_id
                ORDER BY im.message_control_id
            ''', controls)
            assert len(rows) == 2
            for row, count in zip(rows, (7,16)):
                assert row['message_type'] == 'ORU^R42^ORU_R01'
                assert row['processing_status'] == 'processed'
                assert row['match_status'] == 'matched'
                assert row['match_method'] == 'patient_and_encounter'
                assert row['external_visit_id'] == visit
                assert (row['observation_code'], row['coding_system'], row['n']) == ('100000','99MNDRY',count)
            totals = await conn.fetch('''
                SELECT o.sub_id, o.value_numeric, o.equipment_resolution_status,
                       o.value_decode_status
                FROM observations o JOIN observation_groups og USING(observation_group_id)
                JOIN integration_messages im USING(integration_message_id)
                WHERE im.message_control_id=ANY($1::text[]) AND o.observation_code='157993'
                ORDER BY o.sub_id
            ''', controls)
            assert [(r['sub_id'], float(r['value_numeric'])) for r in totals] == [
                ('1.37.1.157993',1.25),('4.3.1.157993',1.25),('4.3.5.157993',0.05)]
            assert all(r['equipment_resolution_status']=='inherited' and r['value_decode_status']=='decoded' for r in totals)
            statuses = await conn.fetch('''
                SELECT o.equipment_resolution_status, count(*) AS n
                FROM observations o JOIN observation_groups og USING(observation_group_id)
                JOIN integration_messages im USING(integration_message_id)
                WHERE im.message_control_id=ANY($1::text[]) GROUP BY 1
            ''', controls)
            assert {r['equipment_resolution_status']:r['n'] for r in statuses} == {'explicit':3,'inherited':20}
            outbox = await conn.fetch('''SELECT io.status, io.attempt_count
                FROM integration_outbox io JOIN admissions a USING(admission_id)
                WHERE a.external_visit_id=$1''',visit)
            assert [(r['status'],r['attempt_count']) for r in outbox] == [('pending',0)]
            print('[PASS] Database: two groups, 23 OBXs, distinct volume counters and no outbound attempts')
    finally:
        await close_db_connection()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--confirm-local-test-db', action='store_true', required=True)
    parser.parse_args()
    if DB_NAME != 'cis_db_extended_test' or DB_HOST not in ('127.0.0.1','localhost','::1'):
        raise RuntimeError('Use isolated local extended test database')
    run=uuid4().hex[:12].upper()
    mrn,visit,bed=(f'FIXTURE-{kind}-{run}' for kind in ('MRN','REG','BED'))
    now=datetime.now(WIB).replace(microsecond=0)
    admitted=now-timedelta(hours=2)
    print('Synthetic visit:',visit,flush=True)
    result=create_fixture_admission(run,mrn,visit,bed,admitted)
    assert result['status']=='accepted' and result['delivery_status']=='pending'
    controls=[]
    for i,profile in enumerate(('legacy','dedicated'),1):
        control=f'FIXTURE-ORU-{run}-{i:02d}'
        payload=build_pump_event(profile,mrn=mrn,visit=visit,bed=bed,
            observed_at=admitted+timedelta(minutes=i*5),control_id=control)
        asyncio.run(replay_message(payload,control))
        asyncio.run(replay_message(payload,control))
        controls.append(control)
        print('[PASS]',profile,'AA and exact replay AA')
    query=urlencode(dict(start_date=admitted.date().isoformat(),end_date=now.date().isoformat()))
    for category in ('observations','hemodynamics','ventilator'):
        api_request(f'/{category}/{visit}/latest',expected_status=404)
        assert api_request(f'/{category}/{visit}?{query}')['records']==[]
    print('[PASS] All three existing clinical categories exclude pump events')
    asyncio.run(inspect(visit,controls))
    print('ALL PUMP INGESTION CHECKS PASSED')


if __name__=='__main__':
    main()
