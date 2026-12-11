"""9.9.9A: mixed-category, encounter-boundary and bed-reuse acceptance.
Run only against the isolated synthetic extended test environment.
"""
import argparse
import asyncio
from datetime import datetime, timedelta
from urllib.parse import urlencode
from uuid import uuid4

from app.config import DB_NAME, DB_HOST
from app.database.connection import connect_to_db, close_db_connection, get_db_pool
from scripts.verify_strict_retrieval import api_request, WIB, BASE_URL
from scripts.verify_mindray_fixtures import create_fixture_admission
from scripts.verify_hemodynamics_e2e import build_payload, metric, HR, ET
from scripts.verify_ventilator_e2e import build_ventilator_payload, numeric, mode_row, VCV
from scripts.pump_event_fixtures import build_pump_event
from scripts.verify_infusion_e2e import customize, check as check_pump
from scripts.verify_waveform_e2e import build as build_waveform, check as check_waveform
from scripts.replay_mindray_fixture import replay_message

CATEGORIES = ('observations','hemodynamics','ventilator','infusions','alarms','waveforms')
BPM = ('264864','MDC_DIM_BEAT_PER_MIN')

async def db_check(visits=None, controls=None):
    await connect_to_db()
    try:
        pool = await get_db_pool()
        async with pool.acquire() as c:
            assert await c.fetchval('SELECT current_database()') == 'cis_db_extended_test'
            if visits is None:
                return
            rows = await c.fetch('''SELECT im.message_control_id, im.processing_status,
                og.match_status, og.match_method, a.external_visit_id
                FROM integration_messages im JOIN observation_groups og USING(integration_message_id)
                LEFT JOIN admissions a ON a.admission_id=og.resolved_admission_id
                WHERE im.message_control_id=ANY($1::text[])''', list(controls))
            for control, (visit, count) in controls.items():
                selected = [r for r in rows if r['message_control_id']==control]
                assert len(selected)==count, (control, selected)
                assert all(r['processing_status']=='processed' for r in selected), selected
                if visit is not None:
                    assert all(r['external_visit_id']==visit and r['match_status']=='matched'
                               and r['match_method']=='patient_and_encounter' for r in selected), selected
                else:
                    assert all(r['match_status']!='matched' for r in selected), selected
            outbox = await c.fetch('''SELECT a.external_visit_id, io.message_type, io.status, io.attempt_count
                FROM integration_outbox io JOIN admissions a USING(admission_id)
                WHERE a.external_visit_id=ANY($1::text[])''', visits)
            assert len(outbox)==4, outbox
            assert all(r['status']=='pending' and r['attempt_count']==0 for r in outbox), outbox
            assert sorted(r['message_type'] for r in outbox)==['ADT^A01','ADT^A01','ADT^A02','ADT^A03'], outbox
            print('[PASS] Database:',len(controls),'unique messages,',len(rows),'groups; four pending ADTs, zero attempts')
    finally:
        await close_db_connection()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--confirm-local-test-db', action='store_true', required=True)
    p.parse_args()
    if not __debug__ or DB_NAME!='cis_db_extended_test' or DB_HOST not in ('127.0.0.1','localhost','::1') or BASE_URL!='http://127.0.0.1:8002/api/v1':
        raise RuntimeError('Use isolated local extended test DB/API and assertions enabled')
    asyncio.run(db_check())
    run=uuid4().hex[:12].upper()
    ma,va,ba=(f'FIXTURE-{k}-{run}-A' for k in ('MRN','REG','BED'))
    mb,vb,bb=(f'FIXTURE-{k}-{run}-B' for k in ('MRN','REG','BED'))
    now=datetime.now(WIB).replace(microsecond=0)
    start=now-timedelta(hours=3)
    at=lambda minutes: start+timedelta(minutes=minutes)
    query=dict(start_date=start.date().isoformat(), end_date=now.date().isoformat())
    controls={}; expected={va:{c:[] for c in CATEGORIES},vb:{c:[] for c in CATEGORIES}}
    print('Synthetic visits:',va,vb,flush=True)
    def latest(visit,cat):
        return api_request(f'/{cat}/{visit}/latest')
    def histories(visit):
        for cat in CATEGORIES:
            path=f'/{cat}/{visit}'
            ids=expected[visit][cat]
            result=api_request(path+'?'+urlencode(dict(query,limit=10)))
            assert [r['observation_group_id'] for r in result['records']]==ids, (visit,cat)
            if ids:
                assert latest(visit,cat)['observation_group_id']==ids[-1],(visit,cat)
                for offset,item in enumerate(ids):
                    page=api_request(path+'?'+urlencode(dict(query,limit=1,offset=offset)))
                    assert [r['observation_group_id'] for r in page['records']]==[item]
                    assert page['pagination']['has_more']==(offset+1<len(ids))
            else:
                api_request(path+'/latest',expected_status=404)
    def send(payload,control,visit,count):
        assert control not in controls
        for _ in range(2): asyncio.run(replay_message(payload,control))
        controls[control]=(visit,count)
    def remember(visit,cat,bed):
        r=latest(visit,cat)
        assert r['visit_number']==visit
        assert r['location']['bed_code']==bed,(cat,r['location'])
        group=r['observation_group_id']
        assert group not in expected[visit][cat]
        expected[visit][cat].append(group)
        return r
    def kwargs(mrn,visit,bed,t,n):
        return dict(mrn=mrn,visit=visit,bed=bed,observed_at=at(t),control_id=f'FIXTURE-ORU-{run}-{n}')
    def hr(mrn,visit,bed,t,n,value,matched=True):
        payload,control=build_payload([metric(HR,'1.7.4',value,BPM)],**kwargs(mrn,visit,bed,t,n))
        send(payload,control,visit if matched else None,1)
        if matched:
            r=remember(visit,'observations',bed)
            assert r['vital_signs']['heart_rate']==value
    def adt(kind,mrn,visit,t,bed=None):
        stamp=at(t).isoformat()
        data={'patient':{'mrn':mrn},'admission':{'visit_number':visit}}
        if kind=='TRANSFER':
            data.update(effective_at=stamp,location={'department_code':'ICU','room_code':'FIXTURE-ROOM','bed_code':bed})
        else: data['admission']['discharged_at']=stamp
        r=api_request('/adt/events',method='POST',expected_status=202,payload={
            'event_id':f'FIXTURE-ADT-{run}-{kind}','event_type':kind,'occurred_at':stamp,
            'source_system':'SIMRS','facility_code':'HOSPITAL01','data':data})
        assert r['status']=='accepted' and r['delivery_status']=='pending',r
    assert create_fixture_admission(run+'-A',ma,va,ba,start)['status']=='accepted'
    histories(va)
    hr(ma,va,ba,5,'HR-A1',80)
    payload,control=build_payload([metric(ET,'1.8.1',36)],**kwargs(ma,va,ba,10,'HEMO'))
    send(payload,control,va,1)
    assert remember(va,'hemodynamics',ba)['groups'][0]['values']['etco2']==36
    payload,control=build_ventilator_payload([mode_row(VCV),numeric('peep_set')],**kwargs(ma,va,ba,15,'VENT'))
    send(payload,control,va,1)
    g=remember(va,'ventilator',ba)['groups'][0]
    assert g['ventilation_mode']['code']=='50005' and g['settings']['peep_set']==5
    assert g['measured']['peep_measured'] is None
    k=kwargs(ma,va,ba,20,'PUMP')
    payload=build_pump_event('dedicated',**k)
    payload,_=customize(payload,at(20).strftime('%Y%m%d%H%M%S%z'),'complete')
    send(payload,k['control_id'],va,1)
    check_pump(remember(va,'infusions',ba),'complete',at(20),va)
    k=kwargs(ma,va,ba,25,'ALARM-WAVE')
    payload,raw,counts=build_waveform('complete',**k)
    send(payload,k['control_id'],va,len(counts))
    alarm=remember(va,'alarms',ba)
    assert alarm['record_status']=='available'
    check_waveform(remember(va,'waveforms',ba),'complete',raw,at(25),alarm['observation_group_id'])
    histories(va)
    for cat in CATEGORIES: api_request(f'/{cat}/{va}/latest',authenticated=False,expected_status=401)
    print('[PASS] All six categories, independent latest/history, authentication and alarm linkage')
    adt('TRANSFER',ma,va,30,bb)
    hr(ma,va,bb,35,'HR-A2',84)
    # Delayed observation from the previous bed: use its measurement time, not arrival time.
    payload,control=build_payload([metric(HR,'1.7.4',82,BPM)],**kwargs(ma,va,ba,28,'HR-LATE'))
    send(payload,control,va,1)
    records=api_request(f'/observations/{va}?'+urlencode(dict(query,limit=10)))['records']
    assert [r['vital_signs']['heart_rate'] for r in records]==[80,82,84]
    assert [r['location']['bed_code'] for r in records]==[ba,ba,bb]
    expected[va]['observations']=[r['observation_group_id'] for r in records]
    histories(va)
    print('[PASS] Transfer and delayed observation retain historical bed')
    adt('DISCHARGE',ma,va,40)
    assert create_fixture_admission(run+'-B',mb,vb,bb,at(45))['status']=='accepted'
    hr(mb,vb,bb,50,'HR-B',96)
    hr(ma,va,bb,51,'HR-POST-DISCHARGE',99,matched=False)
    # Patient A identifier with Patient B encounter: must never be reassigned to either.
    hr(ma,vb,bb,52,'HR-CONFLICT',100,matched=False)
    histories(va); histories(vb)
    assert latest(va,'observations')['vital_signs']['heart_rate']==84
    assert latest(vb,'observations')['vital_signs']['heart_rate']==96
    print('[PASS] Discharge, bed reuse and conflicting patient/visit isolation')
    asyncio.run(db_check([va,vb],controls))
    print('ALL EXTENDED FUNCTIONAL ACCEPTANCE CHECKS PASSED')

if __name__=='__main__': main()
