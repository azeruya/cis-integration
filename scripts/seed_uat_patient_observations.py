"""Seed one NEW synthetic SIMRS admission through loopback HL7; UAT v3 only."""
import argparse
import asyncio
import os
import re
import socket
import subprocess
import sys
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen
from uuid import uuid4
import json
from dotenv import dotenv_values
from scripts.seed_simrs_uat_v3 import DB, FAC, SENDER, BASE, CATS, require, adapt

WIB = timezone(timedelta(hours=7))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--visit-number', required=True)
    p.add_argument('--confirm-uat-v3', action='store_true', required=True)
    p.add_argument('--confirm-synthetic', action='store_true', required=True)
    p.add_argument('--check-only', action='store_true')
    p.add_argument('--allow-numeric-synthetic', action='store_true',
                   help='Use only for a numeric test admission independently confirmed synthetic')
    p.add_argument('--expected-mrn', help='Exact synthetic MRN, including leading zeros')
    args = p.parse_args()
    require(__debug__, 'Assertions must be enabled')
    root = Path(__file__).resolve().parents[1]
    os.chdir(root)
    config = dotenv_values(root / '.env.uat')
    required = {'DB_NAME': DB, 'SIMRS_SOURCE_SYSTEM': 'SIMRS', 'SIMRS_FACILITY_CODE': FAC,
        'SIMRS_ASSIGNING_AUTHORITY': FAC, 'SIMRS_IDENTIFIER_TYPE': 'PI',
        'OUTBOUND_ENABLED': 'false', 'CIS_RECONCILIATION_ENABLED': 'false',
        'HL7_LIBRARY_CACHE_ENABLED': 'false', 'HL7_HOST': '127.0.0.1', 'HL7_PORT': '2575',
        'OBSERVATION_API_ENABLED': 'true', 'OBSERVATION_SENDER_APPLICATION': SENDER,
        'OBSERVATION_SENDER_FACILITY': 'MINDRAY'}
    for k, v in required.items():
        require(config.get(k) == v, 'Unsafe setting: ' + k)
    require(config.get('DB_HOST', '127.0.0.1') in ('localhost', '127.0.0.1', '::1'), 'Nonlocal DB')
    require(bool(config.get('SIMRS_API_KEY')), 'Missing UAT API key')
    os.environ.update({k: v for k, v in config.items() if v is not None})
    from app.config import DB_NAME, DB_HOST
    require(DB_NAME == DB and DB_HOST in ('localhost', '127.0.0.1', '::1'), 'Effective DB mismatch')
    from app.database.connection import connect_to_db, close_db_connection, get_db_pool
    from scripts.verify_hemodynamics_e2e import build_payload, metric, ET, ART, IBP, pressures
    from scripts.verify_ventilator_e2e import build_ventilator_payload, numeric, mode_row, VCV
    from scripts.pump_event_fixtures import build_pump_event
    from scripts.verify_infusion_e2e import customize, check as check_pump
    from scripts.verify_waveform_e2e import build as build_waveform, check as check_waveform
    from scripts.replay_mindray_fixture import replay_message
    from scripts.send_test_oru import build_oru_message
    from scripts.seed_simrs_uat_observations import ICU_RECORDS

    async def inspect(controls=None):
        await connect_to_db()
        try:
            pool = await get_db_pool()
            async with pool.acquire() as c:
                require(await c.fetchval('SELECT current_database()') == DB, 'Wrong database')
                require(await c.fetchval("SELECT count(*) FROM integration_outbox WHERE status <> 'pending' OR attempt_count <> 0") == 0, 'Unsafe outbox state')
                rows = await c.fetch('''SELECT a.admission_id, a.admitted_at, i.identifier_value AS mrn,
                    l.department_code, l.room_code, l.bed_code, l.start_at, i.valid_from
                    FROM admissions a JOIN patient_identifiers i ON i.patient_id=a.patient_id
                    JOIN admission_locations l ON l.admission_id=a.admission_id
                    WHERE a.external_visit_id=$1 AND a.facility_code=$2 AND a.source_system='SIMRS'
                    AND a.status='active' AND a.discharged_at IS NULL AND a.admitted_at<=now()
                    AND i.assigning_authority=$2 AND i.identifier_type='PI'
                    AND (i.valid_from IS NULL OR i.valid_from<=now()) AND (i.valid_to IS NULL OR i.valid_to>now())
                    AND l.facility_code=$2 AND l.start_at<=now() AND l.end_at IS NULL''', args.visit_number, FAC)
                require(len(rows) == 1, 'Expected exactly one active admission, identifier and current location')
                row = dict(rows[0])
                if controls is None:
                    require(await c.fetchval('SELECT count(*) FROM observation_groups WHERE resolved_admission_id=$1 OR admission_id=$1', row['admission_id']) == 0, 'Admission already has observation groups; refusing duplicate seed')
                else:
                    for control in controls:
                        found = await c.fetch('''SELECT im.processing_status,og.match_status,og.match_method,og.resolved_admission_id
                            FROM integration_messages im JOIN observation_groups og USING(integration_message_id)
                            WHERE im.message_control_id=$1''', control)
                        require(bool(found) and all(r['processing_status']=='processed' and r['match_status']=='matched' and r['match_method']=='patient_and_encounter' and r['resolved_admission_id']==row['admission_id'] for r in found), 'Ingestion/match failed: '+control)
                return row
        finally:
            await close_db_connection()

    def api(path):
        with urlopen(Request(BASE + path, headers={'X-API-Key': config['SIMRS_API_KEY']}), timeout=30) as r:
            return json.load(r)

    row = asyncio.run(inspect())
    visit = args.visit_number
    mrn, dept, room, bed = (row[k] for k in ('mrn','department_code','room_code','bed_code'))
    for val in (visit, mrn, dept, room, bed):
        require(isinstance(val, str) and re.fullmatch(r'[A-Za-z0-9_. -]+', val) and val.strip()==val, 'Unsupported or missing HL7 identifier/location')
    if args.expected_mrn is not None:
        require(mrn == args.expected_mrn, 'MRN does not match the requested synthetic patient')
    if args.allow_numeric_synthetic:
        require(bool(re.fullmatch(r'[0-9]+', visit)) and bool(re.fullmatch(r'[0-9]+', mrn)),
                'Numeric override requires both identifiers to be numeric')
        require(args.expected_mrn is not None and mrn == args.expected_mrn,
                'Numeric override requires an exact --expected-mrn match')
        print('WARNING: Numeric identifiers do not establish synthetic status; operator confirmation required.', flush=True)
    else:
        require(any(re.match(r'^(UAT|TEST|SYNTHETIC|FIXTURE|DUMMY)[-_. ]', v, re.I) for v in (visit,mrn)),
                'Use a clearly synthetic MRN or visit prefix (e.g. UAT-)')
    require(not visit.startswith('FIXTURE-REG-UAT-'), 'Original prepared UAT fixtures are protected')
    api('/health/ready')
    now = datetime.now(WIB).replace(microsecond=0)
    start = now - timedelta(seconds=20)
    floor = max(x for x in (row['admitted_at'],row['start_at'],row['valid_from']) if x is not None)
    require(start >= floor, 'Admission/location/identifier too recent; run again after at least 25 seconds')
    print('Verified synthetic visit:', visit, '| MRN:', mrn, '| Location:', dept, room, bed, flush=True)
    run = uuid4().hex[:12].upper()
    controls = []
    expected = dict(zip(CATS,(5,2,2,2,2,2)))
    def kw(label, sec):
        return dict(mrn='FIXTURE-MRN-'+run,visit='FIXTURE-REG-'+run,bed='FIXTURE-BED-'+run,observed_at=start+timedelta(seconds=sec),control_id=f'FIXTURE-ORU-UAT-{run}-{label}')
    def prepare_target(payload,k):
        control=k['control_id']
        payload=adapt(payload,k['mrn'],k['visit'],k['bed'],control)
        lines=[]
        for line in payload.strip('\r').split('\r'):
            fields=line.split('|')
            if fields[0]=='PID':
                fields[3]=mrn+'^^^'+FAC+'^PI'
            if fields[0]=='PV1':
                fields[3]='^'.join((dept,room,bed,FAC))
                fields[19]=visit
            lines.append('|'.join(fields))
        result='\r'.join(lines)+'\r'
        require(all(k[x] not in result for x in ('mrn','visit','bed')), 'Placeholder remains in payload')
        return result
    def send(payload,k):
        control=k['control_id']
        asyncio.run(replay_message(payload,control))
        controls.append(control)
        print('[PASS] ACK',control,flush=True)
    # Build all fixtures before starting the listener or making any writes.
    messages=[]
    for i,(_,_,status,values) in enumerate(ICU_RECORDS):
        k=kw(f'VITAL-{i}',i)
        payload=build_oru_message(control_id=k['control_id'],observation_time=k['observed_at'].strftime('%Y%m%d%H%M%S%z'),bed=k['bed'],mrn=k['mrn'],visit_number=k['visit'],patient_name='Synthetic^UAT^Patient',dob='20000520',profile='icu',result_status=status,measurement_values=values,sender_application='Mindray',sender_facility='MINDRAY',receiving_facility=FAC,assigning_authority=FAC,identifier_type='PI',facility_code=FAC,department_code=dept,room_code=room)
        messages.append((payload,k))
    require(len(messages)==5,'Expected five ICU fixtures')
    for i in range(2):
        k=kw(f'HEMO-{i}',6+i)
        payload,_=build_payload(pressures(ART,1,(118+i,76,90))+pressures(IBP,2,(35,15,22))+[metric(ET,'1.8.1',36+i)],**k)
        messages.append((payload,k))
        k=kw(f'VENT-{i}',8+i)
        payload,_=build_ventilator_payload([mode_row(VCV),numeric('peep_set')],**k)
        messages.append((payload,k))
        k=kw(f'PUMP-{i}',10+i)
        payload=build_pump_event('dedicated',**k)
        payload,_=customize(payload,k['observed_at'].strftime('%Y%m%d%H%M%S%z'),'complete')
        messages.append((payload,k))
        k=kw(f'WAVE-{i}',14+i)
        payload,raw,_=build_waveform('complete',**k)
        messages.append((payload,k))
    messages=[(prepare_target(payload,k),k) for payload,k in messages]
    if args.check_only:
        print(f'CHECK ONLY PASSED; {len(messages)} payloads prepared; no writes or HL7 listener started')
        return
    with socket.socket() as s:
        s.bind(('127.0.0.1',2575))
    child=subprocess.Popen([sys.executable,'-m','app.main'],env=os.environ.copy())
    try:
        for _ in range(100):
            require(child.poll() is None,'Listener exited')
            try:
                with socket.create_connection(('127.0.0.1',2575),timeout=.2): pass
                break
            except OSError: time.sleep(.1)
        else: raise RuntimeError('Listener not ready')
        require(asyncio.run(inspect()) == row,'Admission changed during preparation')
        for payload,k in messages: send(payload,k)
        require(asyncio.run(inspect(controls)) == row,'Admission changed during seeding')
        query=urlencode({'start_date':start.date().isoformat(),'end_date':now.date().isoformat(),'limit':10})
        for cat,count in expected.items():
            path=f'/{cat}/{quote(visit,safe="")}'
            history=api(path+'?'+query)
            latest=api(path+'/latest')
            require(len(history['records'])==count,f'{cat}: unexpected record count')
            require(latest['observation_group_id']==history['records'][-1]['observation_group_id'],f'{cat}: latest mismatch')
            require(latest['visit_number']==visit and all(r['visit_number']==visit for r in history['records']),f'{cat}: wrong visit')
            if cat in ('alarms','waveforms'):
                require(latest['record_status']=='available',f'{cat}: unavailable')
            print(f'[PASS] {cat}: {count} history records and latest',flush=True)
        print('ALL TARGETED UAT CHECKS PASSED',flush=True)
        print('Visit:',visit,'| History dates:',start.date(),now.date(),flush=True)
    finally:
        child.terminate()
        try: child.wait(timeout=10)
        except subprocess.TimeoutExpired: child.kill(); child.wait()

if __name__=='__main__': main()
