"""Extend an existing synthetic SIMRS admission with new daily HL7 fixtures; UAT v3 only."""
import argparse
import asyncio
import os
import re
import socket
import subprocess
import sys
import time
from datetime import date, datetime, time as clock_time, timedelta, timezone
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
    p.add_argument('--start-date', required=True, type=date.fromisoformat)
    p.add_argument('--end-date', required=True, type=date.fromisoformat)
    args = p.parse_args()
    require(args.start_date <= args.end_date, 'Start date must not follow end date')
    require((args.end_date-args.start_date).days < 7, 'Maximum seven days per run')
    require(args.end_date <= datetime.now(WIB).date(), 'Future dates are not permitted')
    days = [args.start_date + timedelta(days=i) for i in range((args.end_date-args.start_date).days+1)]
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

    baseline_count = None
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
                    count = await c.fetchval('SELECT count(*) FROM observation_groups WHERE resolved_admission_id=$1 OR admission_id=$1', row['admission_id'])
                    require(count > 0, 'No existing observations; use initial seeder instead')
                    if baseline_count is not None:
                        require(count == baseline_count, 'Observation count changed during preparation')
                    row['existing_count'] = count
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
    baseline_count = row.pop('existing_count')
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
    floor = max(x for x in (row['admitted_at'],row['start_at'],row['valid_from']) if x is not None)
    require(floor.tzinfo is not None, 'Admission timestamps must be timezone-aware')
    print('Verified synthetic visit:', visit, '| MRN:', mrn, '| Location:', dept, room, bed, flush=True)
    run = uuid4().hex[:12].upper()
    controls = []
    expected = dict(zip(CATS,(5,2,2,2,2,2)))
    def history(cat, first, last, limit=10):
        query = urlencode({'start_date':first.isoformat(),'end_date':last.isoformat(),'limit':limit})
        return api(f'/{cat}/{quote(visit,safe="")}?'+query)['records']

    def verify_empty():
        # Reject any existing history on or after the first requested date.
        # This is deliberately append-only, not a gap-filling utility.
        for cat in expected:
            for day in days:
                require(not history(cat,day,day), f'{cat}: existing records on {day}; refusing duplicate seed')
            require(not history(cat,args.start_date,datetime.now(WIB).date(),1),
                    f'{cat}: existing records on or after start date; append-only extension refused')

    verify_empty()

    def kw(label, sec):
        observed = start + timedelta(seconds=spacing*sec)
        return dict(mrn='FIXTURE-MRN-'+run,visit='FIXTURE-REG-'+run,bed='FIXTURE-BED-'+run,observed_at=observed,control_id=f'FIXTURE-ORU-UAT-{run}-{day_index}-{label}')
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
    for day_index, day in enumerate(days):
        midnight = datetime.combine(day, clock_time.min, tzinfo=WIB)
        start = max(midnight + timedelta(hours=6), floor.astimezone(WIB).replace(microsecond=0)+timedelta(seconds=1))
        end = min(midnight + timedelta(hours=23,minutes=59,seconds=59), now-timedelta(seconds=5))
        # Today before 06:00 may still be seeded, if safely within the admission.
        if start > end:
            start = max(midnight, floor.astimezone(WIB).replace(microsecond=0)+timedelta(seconds=1))
        require((end-start).total_seconds() >= 15, f'{day}: insufficient elapsed time in current admission/location')
        spacing = min(1800, int((end-start).total_seconds()//15))
        print(f'Preparing {day}: {start.isoformat()} to {(start+timedelta(seconds=15*spacing)).isoformat()}', flush=True)
        for i,(_,_,status,values) in enumerate(ICU_RECORDS):
            k=kw(f'VITAL-{i}',i)
            payload=build_oru_message(control_id=k['control_id'],observation_time=k['observed_at'].strftime('%Y%m%d%H%M%S%z'),bed=k['bed'],mrn=k['mrn'],visit_number=k['visit'],patient_name='Synthetic^UAT^Patient',dob='20000520',profile='icu',result_status=status,measurement_values=values,sender_application='Mindray',sender_facility='MINDRAY',receiving_facility=FAC,assigning_authority=FAC,identifier_type='PI',facility_code=FAC,department_code=dept,room_code=room)
            messages.append((payload,k))
        require(len(messages)==day_index*13+5,'Expected five ICU fixtures per day')
        for i in range(2):
            k=kw(f'HEMO-{i}',6+i)
            payload,_=build_payload(pressures(ART,1,(118+i+day_index+1,76,90))+pressures(IBP,2,(35,15,22))+[metric(ET,'1.8.1',36+i+day_index+1)],**k)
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
    require(len(messages)==13*len(days),'Unexpected payload count')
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
        current = asyncio.run(inspect())
        current.pop('existing_count')
        require(current == row,'Admission changed during preparation')
        verify_empty()
        for payload,k in messages: send(payload,k)
        require(asyncio.run(inspect(controls)) == row,'Admission changed during seeding')
        for cat,count in expected.items():
            path=f'/{cat}/{quote(visit,safe="")}'
            for day in days:
                records=history(cat,day,day)
                require(len(records)==count,f'{cat} {day}: unexpected record count')
                require(all(r['visit_number']==visit for r in records),f'{cat}: wrong visit')
                print(f'[PASS] {cat} {day}: {count} history records',flush=True)
            latest=api(path+'/latest')
            records=history(cat,days[-1],days[-1])
            require(latest['observation_group_id']==records[-1]['observation_group_id'],f'{cat}: latest mismatch')
            require(latest['visit_number']==visit,f'{cat}: wrong latest visit')
            if cat in ('alarms','waveforms'):
                require(latest['record_status']=='available',f'{cat}: unavailable')
            print(f'[PASS] {cat}: latest',flush=True)
        print('ALL EXTENSION UAT CHECKS PASSED',flush=True)
        print('Visit:',visit,'| Added history dates:',days[0],days[-1],flush=True)
    finally:
        child.terminate()
        try: child.wait(timeout=10)
        except subprocess.TimeoutExpired: child.kill(); child.wait()

if __name__=='__main__': main()
