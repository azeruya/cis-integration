"""Local synthetic UAT v3 seeding. Run with python -m scripts.seed_simrs_uat_v3 --confirm-uat-v3."""
import argparse
import asyncio
import json
import os
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from urllib.error import HTTPError
from uuid import uuid4
from dotenv import dotenv_values

DB = 'cis_db_simrs_uat_v3'
FAC = '1371010'
SENDER = 'MINDRAY_EGATEWAY^00A0370027E84537^EUI-64'
BASE = 'http://127.0.0.1:8001/api/v1'
CATS = ('observations','hemodynamics','ventilator','infusions','alarms','waveforms')


def require(ok, message):
    if not ok:
        raise RuntimeError(message)


def adapt(payload, mrn, visit, bed, control):
    """Change only the synthetic envelope, not clinical OBXs or timing."""
    rows = [s.split('|') for s in payload.strip('\r').split('\r')]
    for name in ('MSH','PID','PV1'):
        require(sum(r[0]==name for r in rows)==1, 'Unexpected envelope '+name)
    for r in rows:
        if r[0]=='MSH':
            require(r[9]==control and r[10]=='T', 'Unexpected fixture control or processing mode')
            r[2],r[3],r[5]=SENDER,'MINDRAY',FAC
        elif r[0]=='PID':
            require(r[3].split('^')[0]==mrn,'Unexpected MRN')
            r[3]=mrn+'^^^'+FAC+'^PI'
        elif r[0]=='PV1':
            require(r[19]==visit,'Unexpected visit')
            r[3]='ICU^FIXTURE-ROOM^'+bed+'^'+FAC
    return '\r'.join('|'.join(r) for r in rows)+'\r'


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--confirm-uat-v3',action='store_true',required=True)
    p.parse_args()
    require(__debug__,'Assertions must be enabled')
    root=Path(__file__).resolve().parents[1]
    os.chdir(root)
    config=dotenv_values(root/'.env.uat')
    required={'DB_NAME':DB,'SIMRS_SOURCE_SYSTEM':'SIMRS','SIMRS_FACILITY_CODE':FAC,
              'SIMRS_ASSIGNING_AUTHORITY':FAC,'SIMRS_IDENTIFIER_TYPE':'PI',
              'OUTBOUND_ENABLED':'false','CIS_RECONCILIATION_ENABLED':'false',
              'HL7_LIBRARY_CACHE_ENABLED':'false','HL7_HOST':'127.0.0.1','HL7_PORT':'2575',
              'OBSERVATION_API_ENABLED':'true','OBSERVATION_SENDER_APPLICATION':SENDER,
              'OBSERVATION_SENDER_FACILITY':'MINDRAY'}
    for k,v in required.items(): require(config.get(k)==v,'Unsafe setting: '+k)
    require(config.get('DB_HOST','127.0.0.1') in ('localhost','127.0.0.1','::1'),'Nonlocal database')
    require(bool(config.get('SIMRS_API_KEY')),'Missing UAT key')
    os.environ.update({k:v for k,v in config.items() if v is not None})
    from app.config import DB_NAME, DB_HOST
    require(DB_NAME==DB and DB_HOST in ('localhost','127.0.0.1','::1'),'Effective database mismatch')
    from app.database.connection import connect_to_db,close_db_connection,get_db_pool
    from scripts.verify_hemodynamics_e2e import build_payload, metric, ET, ART, IBP, pressures
    from scripts.verify_ventilator_e2e import build_ventilator_payload,numeric,mode_row,VCV
    from scripts.pump_event_fixtures import build_pump_event
    from scripts.verify_infusion_e2e import customize,check as check_pump
    from scripts.verify_waveform_e2e import build as build_waveform,check as check_waveform
    from scripts.replay_mindray_fixture import replay_message
    from scripts.send_test_oru import build_oru_message
    from scripts.seed_simrs_uat_observations import ICU_RECORDS
    run=uuid4().hex[:12].upper()
    now=datetime.now(timezone(timedelta(hours=7))).replace(microsecond=0)
    start=now-timedelta(hours=3)
    out=root/'benchmarks'/'uat'/run
    out.mkdir(parents=True,exist_ok=False)
    patients={x:{'mrn':f'FIXTURE-MRN-UAT-{run}-{x}','visit':f'FIXTURE-REG-UAT-{run}-{x}','bed':f'FIXTURE-BED-UAT-{run}-{x}'} for x in 'ABCD'}
    def api(path,method='GET',payload=None,status=200):
        req=Request(BASE+path,method=method,data=json.dumps(payload).encode() if payload is not None else None,headers={'X-API-Key':config['SIMRS_API_KEY'],'Content-Type':'application/json'})
        try:
            with urlopen(req,timeout=30) as r: actual,body=r.status,json.load(r)
        except HTTPError as e: actual,body=e.code,json.load(e)
        require(actual==status,f'{method} {path}: expected {status}, got {actual}: {body}')
        return body
    async def dbcheck(check_patients=False,controls=None):
        await connect_to_db()
        try:
            pool=await get_db_pool()
            async with pool.acquire() as c:
                require(await c.fetchval('SELECT current_database()')==DB,'Wrong connected DB')
                require(await c.fetchval("SELECT count(*) FROM integration_outbox WHERE status <> 'pending' OR attempt_count <> 0")==0,'Unsafe outbox state')
                if check_patients:
                    visits=[v['visit'] for v in patients.values()]
                    require(await c.fetchval('SELECT count(*) FROM admissions WHERE external_visit_id=ANY($1::text[]) AND facility_code=$2 AND status=\'active\'',visits,FAC)==4,'API admissions not present in UAT v3')
                if controls:
                    for control,visit in controls.items():
                        rows=await c.fetch('''SELECT im.processing_status,og.match_status,og.match_method,a.external_visit_id FROM integration_messages im JOIN observation_groups og USING(integration_message_id) LEFT JOIN admissions a ON a.admission_id=og.resolved_admission_id WHERE im.message_control_id=$1''',control)
                        require(bool(rows) and all(r['processing_status']=='processed' and r['match_status']=='matched' and r['match_method']=='patient_and_encounter' and r['external_visit_id']==visit for r in rows),'Wrong ingestion/match for '+control)
        finally: await close_db_connection()
    asyncio.run(dbcheck())
    api('/health/ready')
    # Refuse to send to a pre-existing listener; own the child process.
    with socket.socket() as s: s.bind(('127.0.0.1',2575))
    print('Run:',run,'Output:',out,flush=True)
    for x,v in patients.items():
        stamp=start.isoformat()
        result=api('/adt/events','POST',{'event_id':f'UAT-SEED-{run}-{x}','event_type':'ADMISSION','occurred_at':stamp,'source_system':'SIMRS','facility_code':FAC,'data':{'patient':{'mrn':v['mrn'],'name':'Synthetic UAT Patient '+x,'dob':'2000-05-20','sex':'M'},'admission':{'visit_number':v['visit'],'admitted_at':stamp},'location':{'department_code':'ICU','room_code':'FIXTURE-ROOM','bed_code':v['bed']}}},202)
        require(result.get('persisted') is True and result.get('delivery_status')=='pending','Admission not safely queued')
    asyncio.run(dbcheck(True))
    controls={}
    expected={x:{c:0 for c in CATS} for x in patients}
    def kw(x,n,minute): return dict(**patients[x],observed_at=start+timedelta(minutes=minute),control_id=f'FIXTURE-ORU-UAT-{run}-{n}')
    def send(x,k,payload,cats):
        control=k['control_id']; v=patients[x]
        payload=adapt(payload,v['mrn'],v['visit'],v['bed'],control)
        asyncio.run(replay_message(payload,control))
        controls[control]=v['visit']
        for c in cats: expected[x][c]+=1
        print('[PASS] ACK',control,flush=True)
    child=subprocess.Popen([sys.executable,'-m','app.main'],env=os.environ.copy())
    try:
        for _ in range(100):
            require(child.poll() is None,'Listener exited')
            try:
                with socket.create_connection(('127.0.0.1',2575),timeout=.2): pass
                break
            except OSError: time.sleep(.1)
        else: raise RuntimeError('Listener not ready')
        for i,(_,_,status,values) in enumerate(ICU_RECORDS):
            k=kw('A',f'VITAL-{i}',10+i*10)
            payload=build_oru_message(control_id=k['control_id'],observation_time=k['observed_at'].strftime('%Y%m%d%H%M%S%z'),bed=k['bed'],mrn=k['mrn'],visit_number=k['visit'],patient_name='Synthetic^UAT^A',dob='20000520',profile='icu',result_status=status,measurement_values=values,sender_application='Mindray',sender_facility='MINDRAY',receiving_facility=FAC,assigning_authority=FAC,identifier_type='PI',facility_code=FAC,department_code='ICU',room_code='FIXTURE-ROOM')
            send('A',k,payload,['observations'])
        for i in range(2):
            k=kw('B',f'BASIC-{i}',10+i*10)
            payload=build_oru_message(control_id=k['control_id'],observation_time=k['observed_at'].strftime('%Y%m%d%H%M%S%z'),bed=k['bed'],mrn=k['mrn'],visit_number=k['visit'],patient_name='Synthetic^UAT^B',dob='20000520',profile='basic',result_status='R',measurement_values={'heart_rate':75+i*3,'spo2':98+i,'respiratory_rate':17+i},sender_application='Mindray',sender_facility='MINDRAY',receiving_facility=FAC,assigning_authority=FAC,identifier_type='PI',facility_code=FAC,department_code='ICU',room_code='FIXTURE-ROOM')
            send('B',k,payload,['observations'])
        require(api('/observations/'+patients['A']['visit']+'/latest')['record_status']=='complete','Complete vital signs not available')
        require(api('/observations/'+patients['B']['visit']+'/latest')['record_status']=='partial','Partial vital signs not available')
        for i in range(2):
            k=kw('A',f'HEMO-{i}',65+i*10)
            payload,_=build_payload(pressures(ART,1,(118+i,76,90))+pressures(IBP,2,(35,15,22))+[metric(ET,'1.8.1',36+i)],**k)
            send('A',k,payload,['hemodynamics'])
            k=kw('B',f'VENT-{i}',20+i*20)
            payload,_=build_ventilator_payload([mode_row(VCV),numeric('peep_set')],**k)
            send('B',k,payload,['ventilator'])
            k=kw('B',f'PUMP-{i}',25+i*20)
            payload=build_pump_event('dedicated',**k)
            payload,_=customize(payload,k['observed_at'].strftime('%Y%m%d%H%M%S%z'),'complete')
            send('B',k,payload,['infusions'])
            check_pump(api('/infusions/'+k['visit']+'/latest'),'complete',k['observed_at'],k['visit'])
            k=kw('C',f'WAVE-{i}',30+i*20)
            payload,raw,_=build_waveform('complete',**k)
            send('C',k,payload,['alarms','waveforms'])
            alarm=api('/alarms/'+k['visit']+'/latest')
            check_waveform(api('/waveforms/'+k['visit']+'/latest'),'complete',raw,k['observed_at'],alarm['observation_group_id'])
        asyncio.run(dbcheck(True,controls))
        query=urlencode({'start_date':start.date().isoformat(),'end_date':now.date().isoformat(),'limit':10})
        manifest={'run':run,'start_date':start.date().isoformat(),'end_date':now.date().isoformat(),'patients':patients,'expected_history_counts':expected}
        for x,v in patients.items():
            for cat in CATS:
                path=f'/{cat}/{v["visit"]}'
                history=api(path+'?'+query)
                require(len(history['records'])==expected[x][cat],f'Unexpected history count {x} {cat}')
                latest=api(path+'/latest',status=200 if expected[x][cat] else 404)
                if expected[x][cat]:
                    require(latest['observation_group_id']==history['records'][-1]['observation_group_id'],'Latest mismatch')
                for name,obj in [('history',history),('latest',latest)]:
                    (out/f'{x}_{cat}_{name}.json').write_text(json.dumps(obj,indent=2)+'\n')
        (out/'manifest.json').write_text(json.dumps(manifest,indent=2)+'\n')
        print('ALL UAT DATASET CHECKS PASSED',out,flush=True)
    finally:
        child.terminate()
        try: child.wait(timeout=10)
        except subprocess.TimeoutExpired: child.kill(); child.wait()

if __name__=='__main__': main()
