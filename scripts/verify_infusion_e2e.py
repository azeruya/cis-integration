"""Synthetic loopback acceptance of the infusion event API (9.9.6E)."""
import argparse
import asyncio
from datetime import datetime, timedelta
from urllib.parse import urlencode
from uuid import uuid4

from app.config import DB_NAME, DB_HOST
from app.database.connection import connect_to_db, close_db_connection, get_db_pool
from scripts.pump_event_fixtures import build_pump_event, segment, DIM, RATE
from scripts.replay_mindray_fixture import replay_message
from scripts.verify_mindray_fixtures import create_fixture_admission
from scripts.verify_strict_retrieval import api_request, WIB

CONC = '264306^MDC_DIM_MILLI_G_PER_ML^MDC'
DOSE = '265619^MDC_DIM_MICRO_G_PER_KG_PER_MIN^MDC'


def customize(payload, stamp, scenario):
    rows = payload.rstrip('\r').split('\r')
    def add(code, text, path, kind, value, unit, system='MDC'):
        rows.append(segment('OBX', {1: 1, 2: kind, 3: f'{code}^{text}^{system}',
            4: f'{path}.{code}', 5: value, 6: unit, 11: 'R', 14: stamp}))
    if scenario in ('complete', 'wrong_dose', 'multiple'):
        add('157760','MDC_CONC_DRUG','4.3.1','NM','0.08',CONC)
        add('969','MNDRY_REAL_RATE_DOSE','4.3.1','NM','0.05',RATE if scenario=='wrong_dose' else DOSE,'99MNDRY')
    if scenario == 'multiple':
        add('70050','MDC_DEV_PUMP_INFUS_LVP_VMD','4.4.0','','','')
        # Structural roots carry X and no observation time.
        rows[-1] = segment('OBX',{1:1,3:'70050^MDC_DEV_PUMP_INFUS_LVP_VMD^MDC',4:'4.4.0.0',11:'X'})
        rows.append(segment('OBX',{1:1,3:'70071^MDC_DEV_PUMP_INFUSATE_SOURCE_PRIMARY_CHAN^MDC',4:'4.4.1.0',11:'X'}))
        add('184468','MDC_DRUG_NAME_LABEL','4.4.1','ST','Synthetic Drug B',DIM)
        add('157784','MDC_FLOW_FLUID_PUMP','4.4.1','NM','5',RATE)
        add('747','MNDRY_DEVICE_ID','4.4.1','ST','00123',DIM,'99MNDRY')
    if scenario == 'zero':
        for i,row in enumerate(rows):
            f=row.split('|')
            if f[0]=='OBX' and f[4]=='4.3.1.157784':
                f[5]='0'; rows[i]='|'.join(f)
    if scenario == 'ambiguous':
        add('157784','MDC_FLOW_FLUID_PUMP','4.3.1','NM','5',RATE)
    n=0
    for i,row in enumerate(rows):
        if row.startswith('OBX|'):
            n+=1; f=row.split('|'); f[1]=str(n); rows[i]='|'.join(f)
    return '\r'.join(rows)+'\r', n


def check(record, scenario, observed, visit):
    assert record['visit_number']==visit
    assert record['record_semantics']=='reported_event'
    assert record['message_type']=='ORU^R42^ORU_R01'
    assert datetime.fromisoformat(record['observed_at'].replace('Z','+00:00'))==observed
    assert record['unresolved']==[], record['unresolved']
    groups={g['identity']['channel_path']:g for g in record['groups']}
    assert len(groups)==len(record['groups'])
    if scenario=='legacy':
        assert set(groups)=={'1.37.1'}
        g=groups['1.37.1']; v=g['values']
        assert v['slot_number']=='1' and v['device_id']=='SYNTHETIC-PUMP-001'
        assert v['drug_name']=='Synthetic Drug' and v['infusion_rate']==58
        assert v['pump_status']['code']=='60067'
        return
    assert set(groups)==({'4.0.1','4.3.1','4.3.5','4.4.1'} if scenario=='multiple' else {'4.0.1','4.3.1','4.3.5'})
    g=groups['4.3.1']; v=g['values']; m=g['measurements']
    assert g['identity']['pump_index']==3
    assert v['drug_name']=='Synthetic Drug' and v['device_id']=='SYNTHETIC-PUMP-001'
    assert v['total_delivered_volume']==1.25
    assert groups['4.3.5']['values']['total_delivered_volume']==0.05
    assert groups['4.3.5']['values']['program_mode']['code']=='477312'
    assert groups['4.3.5']['measurements']['remaining_time']['status']=='invalid'
    assert groups['4.0.1']['values']['infusing_status']['code']=='477284'
    if scenario=='ambiguous':
        assert v['infusion_rate'] is None and m['infusion_rate']['status']=='ambiguous'
        assert m['infusion_rate']['candidate_count']==2
    else:
        assert v['infusion_rate']==(0 if scenario=='zero' else 58)
        assert m['infusion_rate']['unit']=='mL/h'
        assert m['infusion_rate']['result_status']=='R'
        assert m['infusion_rate']['confirmed_by_user'] is False
    if scenario in ('complete','multiple'):
        assert v['concentration']==0.08 and v['actual_dose_rate']==0.05
        assert m['actual_dose_rate']['unit']=='mcg/kg/min'
    else:
        assert v['actual_dose_rate'] is None
        assert m['actual_dose_rate']['status']==('invalid' if scenario=='wrong_dose' else 'missing')
    if scenario=='multiple':
        b=groups['4.4.1']['values']
        assert b['drug_name']=='Synthetic Drug B' and b['infusion_rate']==5
        assert b['device_id']=='00123' and b['actual_dose_rate'] is None and b['concentration'] is None


async def inspect(visit, counts):
    await connect_to_db()
    try:
        pool=await get_db_pool()
        async with pool.acquire() as conn:
            assert await conn.fetchval('SELECT current_database()')=='cis_db_extended_test'
            rows=await conn.fetch('''SELECT im.message_control_id, im.message_type, im.processing_status,
                og.match_status, og.match_method, count(o.observation_id) AS n
                FROM integration_messages im JOIN observation_groups og USING(integration_message_id)
                JOIN observations o USING(observation_group_id)
                JOIN admissions a ON a.admission_id=og.resolved_admission_id
                WHERE a.external_visit_id=$1 GROUP BY im.integration_message_id,og.observation_group_id''',visit)
            assert len(rows)==len(counts)
            assert {r['message_control_id']:r['n'] for r in rows}==counts
            assert all(r['message_type']=='ORU^R42^ORU_R01' and r['processing_status']=='processed' and r['match_status']=='matched' and r['match_method']=='patient_and_encounter' for r in rows)
            outbox=await conn.fetch('''SELECT io.status,io.attempt_count FROM integration_outbox io JOIN admissions a USING(admission_id) WHERE a.external_visit_id=$1''',visit)
            assert [(r['status'],r['attempt_count']) for r in outbox]==[('pending',0)]
            print(f'[PASS] Database: {len(rows)} groups, {sum(counts.values())} OBXs, no outbound attempts')
    finally:
        await close_db_connection()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--confirm-local-test-db',action='store_true',required=True)
    p.parse_args()
    if DB_NAME!='cis_db_extended_test' or DB_HOST not in ('127.0.0.1','localhost','::1'):
        raise RuntimeError('Use isolated local extended test database')
    run=uuid4().hex[:12].upper()
    mrn,visit,bed=(f'FIXTURE-{k}-{run}' for k in ('MRN','REG','BED'))
    now=datetime.now(WIB).replace(microsecond=0); admitted=now-timedelta(hours=2)
    print('Synthetic visit:',visit,flush=True)
    result=create_fixture_admission(run,mrn,visit,bed,admitted)
    assert result['status']=='accepted' and result['delivery_status']=='pending'
    base=f'/infusions/{visit}'; query=dict(start_date=admitted.date().isoformat(),end_date=now.date().isoformat())
    api_request(base+'/latest',expected_status=404)
    api_request(base+'/latest',authenticated=False,expected_status=401)
    api_request(base+'?'+urlencode(dict(query,limit=501)),expected_status=422)
    assert api_request(base+'?'+urlencode(query))['records']==[]
    records=[]; counts={}
    for i,scenario in enumerate(('legacy','dedicated','complete','multiple','zero','wrong_dose','ambiguous'),1):
        control=f'FIXTURE-ORU-{run}-{i:02d}'; observed=admitted+timedelta(minutes=i*5)
        payload=build_pump_event('legacy' if scenario=='legacy' else 'dedicated',mrn=mrn,visit=visit,bed=bed,observed_at=observed,control_id=control)
        payload,n=customize(payload,observed.strftime('%Y%m%d%H%M%S%z'),scenario)
        asyncio.run(replay_message(payload,control)); asyncio.run(replay_message(payload,control))
        counts[control]=n
        record=api_request(base+'/latest'); check(record,scenario,observed,visit); records.append(record)
        print('[PASS]',scenario,flush=True)
    assert api_request(base+'?'+urlencode(query))['records']==records
    for offset in (0,3,6):
        page=api_request(base+'?'+urlencode(dict(query,limit=3,offset=offset)))
        assert page['records']==records[offset:offset+3]
        assert page['pagination']['has_more']==(offset<6)
    for category in ('observations','hemodynamics','ventilator'):
        path=f'/{category}/{visit}'
        api_request(path+'/latest',expected_status=404)
        assert api_request(path+'?'+urlencode(query))['records']==[]
    print('[PASS] Duplicate replay, pagination, existing category isolation')
    asyncio.run(inspect(visit,counts))
    print('ALL INFUSION E2E CHECKS PASSED')


if __name__=='__main__':
    main()
