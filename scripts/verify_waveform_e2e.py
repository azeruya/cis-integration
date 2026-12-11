"""Synthetic bounded R40 waveform acceptance; local extended test DB only."""
import argparse
import asyncio
from datetime import datetime, timedelta
from decimal import Decimal
from urllib.parse import urlencode
from uuid import uuid4
from app.config import DB_NAME, DB_HOST
from app.database.connection import connect_to_db, close_db_connection, get_db_pool
from scripts.alarm_event_fixtures import build_alarm_event, segment, EQUIPMENT
from scripts.replay_mindray_fixture import replay_message
from scripts.verify_mindray_fixtures import create_fixture_admission
from scripts.verify_strict_retrieval import api_request, WIB

# Independent expectations based on manual v35 section 6.4, not the app registry.
SIGNALS = (
    ('arterial_pressure', '150032', 'MDC_PRESS_BLD_ART', '1.1.1', 128, '0.100000', '266016^MDC_DIM_MMHG^MDC', '-500^+3600', [800,850,1000,1200,1100,900]),
    ('spo2_pleth', '150452', 'MDC_PULS_OXIM_PLETH', '1.3.1', 60, '1.000000', '262656^MDC_DIM_DIMLESS^MDC', '0^+130', [37,46,55,64,75,77]),
    ('ecg_lead_ii', '131330', 'MDC_ECG_ELEC_POTL_II', '1.7.6', 500, '0.001221', '266418^MDC_DIM_MILLI_VOLT^MDC', '-32767^+32765', [-48,-56,-80,0,512,832]),
)

def stamp(dt):
    return dt.strftime('%Y%m%d%H%M%S%z')


def build(scenario, *, mrn, visit, bed, observed_at, control_id):
    payload = build_alarm_event(mrn=mrn, visit=visit, bed=bed, observed_at=observed_at,
                                control_id=control_id, anonymous=scenario=='anonymous')
    rows = payload.strip('\r').split('\r')
    if scenario == 'demo':
        for i, line in enumerate(rows):
            if line.startswith('OBX|1|'):
                f = line.split('|'); f[8] += '~DEMO'; rows[i] = '|'.join(f)
    expected = {}
    if scenario == 'alarm_only':
        return payload, expected, [7]
    alarm_obr = next(line.split('|') for line in rows if line.startswith('OBR|'))
    rows.append(segment('OBR', {1:2,3:alarm_obr[3],4:'BOUNDED WAVEFORM',
        7:stamp(observed_at-timedelta(seconds=6)),8:stamp(observed_at)}))
    n = 0
    def obx(code, text, path, typ, value, unit='', explicit=False):
        nonlocal n
        n += 1
        f = {1:n,2:typ,3:code+'^'+text+'^MDC',4:path,5:value,6:unit,11:'R'}
        if explicit:
            f[18] = EQUIPMENT+'^^'+EQUIPMENT+'^EUI-64'
        rows.append(segment('OBX', f))
    for name, code, text, channel, rate, resolution, unit, bounds, pattern in (SIGNALS if scenario=='complete' else SIGNALS[:1]):
        path = channel+'.'+code
        count = rate*6 - (1 if scenario=='wrong_count' else 0)
        raw = [pattern[i%len(pattern)] for i in range(count)]
        if scenario=='gap': raw[10]=32767
        expected[name] = (raw,rate,Decimal(resolution))
        obx(code,text,path,'NA','^'.join(map(str,raw)),explicit=n==0 and scenario!='missing_equipment')
        obx('68320','MDC_ATTR_SAMPLE_RATE',path+'.1','NM',str(rate),'264640^MDC_DIM_HZ^MDC')
        obx('2381','MDC_ATTR_NU_MSMT_RES',path+'.2','NM',resolution,unit)
        obx('68323','MDC_ATTR_DATA_RANGE',path+'.3','NM',bounds)
        obx('262196','MDC_EVT_INOP',path+'.4','NM','32767')
        if name=='ecg_lead_ii':
            obx('664069','MDC_ECG_BEAT_PACED_OFFSET',path+'.5','NA','4518.0^5166.0^5814.0','264338^MDC_DIM_MILLI_SEC^MDC')
    return '\r'.join(rows)+'\r', expected, [7,n]


def check(record, scenario, expected, event_at, alarm_id):
    assert record['record_semantics']=='bounded_snapshot' and record['message_type']=='ORU^R40^ORU_R40', record
    assert record['associated_alarm_group_id']==alarm_id and record['alarm_association']=='same_message_encounter', record
    assert datetime.fromisoformat(record['observed_at'].replace('Z','+00:00'))==event_at-timedelta(seconds=6)
    assert datetime.fromisoformat(record['recording_end_at'].replace('Z','+00:00'))==event_at
    reasons={'missing_equipment':'unresolved_waveform_equipment','demo':'unverified_alarm_context','wrong_count':'waveform_sample_count_mismatch'}
    if scenario in reasons:
        assert record['record_status']=='unavailable' and record['reason']==reasons[scenario] and record['waveforms']==[], record
        return
    assert record['record_status']==('partial' if scenario=='gap' else 'available'), record['reason']
    waves={w['field_name']:w for w in record['waveforms']}
    assert len(record['waveforms'])==len(expected) and waves.keys()==expected.keys()
    for name,(raw,rate,res) in expected.items():
        w=waves[name]
        assert w['raw_samples']==raw and w['sample_count']==len(raw) and w['sample_rate_hz']==rate
        assert abs(w['sample_interval_seconds']-1/rate)<1e-12
        assert w['equipment_identity']['equipment_instance_id']==EQUIPMENT
        assert w['invalid_sample_count']==raw.count(32767)
        assert len(w['samples'])==len(raw)
        for a,b in zip(raw,w['samples']):
            if a==32767: assert b is None
            else: assert b is not None and abs(b-float(Decimal(a)*res))<1e-9
        assert w['unit']=={'arterial_pressure':'mmHg','spo2_pleth':'1','ecg_lead_ii':'mV'}[name]
        assert w['pacing_offsets_ms']==([4518.0,5166.0,5814.0] if name=='ecg_lead_ii' else None)


async def inspect(visit=None, expected=None):
    await connect_to_db()
    try:
        pool=await get_db_pool()
        async with pool.acquire() as conn:
            assert await conn.fetchval('SELECT current_database()')=='cis_db_extended_test'
            if expected is None: return
            rows=await conn.fetch('''SELECT im.message_control_id, im.processing_status,
                og.group_index, og.match_status, og.match_method, a.external_visit_id,
                count(o.observation_id) AS n FROM integration_messages im
                JOIN observation_groups og USING(integration_message_id)
                JOIN observations o USING(observation_group_id)
                LEFT JOIN admissions a ON a.admission_id=og.resolved_admission_id
                WHERE im.message_type='ORU^R40^ORU_R40' AND im.message_control_id=ANY($1::text[])
                GROUP BY im.integration_message_id,og.observation_group_id,a.admission_id
                ORDER BY im.message_control_id,og.group_index''',list(expected))
            assert len(rows)==sum(len(x[1]) for x in expected.values()), rows
            for control,(scenario,counts) in expected.items():
                selected=[r for r in rows if r['message_control_id']==control]
                assert [r['n'] for r in selected]==counts, selected
                assert all(r['processing_status']=='processed' for r in selected)
                if scenario=='anonymous':
                    assert all(r['external_visit_id'] is None and r['match_status']!='matched' for r in selected)
                else:
                    assert all(r['external_visit_id']==visit and r['match_status']=='matched' and r['match_method']=='patient_and_encounter' for r in selected),selected
            outbox=await conn.fetch('''SELECT io.status,io.attempt_count FROM integration_outbox io
                JOIN admissions a USING(admission_id) WHERE a.external_visit_id=$1''',visit)
            assert [(r['status'],r['attempt_count']) for r in outbox]==[('pending',0)]
            print('[PASS] Database:',len(rows),'groups,',sum(r['n'] for r in rows),'OBXs; zero outbound attempts')
    finally:
        await close_db_connection()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--confirm-local-test-db',action='store_true',required=True); p.parse_args()
    if not __debug__ or DB_NAME!='cis_db_extended_test' or DB_HOST not in ('127.0.0.1','localhost','::1'):
        raise RuntimeError('Use isolated local extended test DB with assertions enabled')
    asyncio.run(inspect())
    run=uuid4().hex[:12].upper()
    mrn,visit,bed=(f'FIXTURE-{k}-{run}' for k in ('MRN','REG','BED'))
    now=datetime.now(WIB).replace(microsecond=0); admitted=now-timedelta(hours=2)
    print('Synthetic visit:',visit,flush=True)
    result=create_fixture_admission(run,mrn,visit,bed,admitted)
    assert result['status']=='accepted' and result['delivery_status']=='pending'
    endpoint=f'/waveforms/{visit}'
    api_request(endpoint+'/latest',expected_status=404)
    api_request(endpoint+'/latest',authenticated=False,expected_status=401)
    ids=[]; db_expected={}
    for i,scenario in enumerate(('complete','gap','missing_equipment','demo','wrong_count','anonymous','alarm_only'),1):
        at=admitted+timedelta(minutes=i*5); control=f'FIXTURE-ORU-{run}-{i:02d}'
        payload,expected,counts=build(scenario,mrn=mrn,visit=visit,bed=bed,observed_at=at,control_id=control)
        for _ in range(2):
            ack=asyncio.run(replay_message(payload,control))
            assert ack.split('\r',1)[0].split('|')[8]=='ACK^R40^ACK'
        db_expected[control]=(scenario,counts)
        record=api_request(endpoint+'/latest')
        if scenario in ('anonymous','alarm_only'):
            assert record['observation_group_id']==ids[-1]
        else:
            alarm=api_request(f'/alarms/{visit}/latest')
            check(record,scenario,expected,at,alarm['observation_group_id'])
            ids.append(record['observation_group_id'])
        print('[PASS]',scenario,flush=True)
    query=urlencode(dict(start_date=admitted.date().isoformat(),end_date=now.date().isoformat()))
    history=api_request(endpoint+'?'+query)
    assert [r['observation_group_id'] for r in history['records']]==ids
    for offset in (0,2,4):
        page=api_request(endpoint+'?'+query+f'&limit=2&offset={offset}')
        assert [r['observation_group_id'] for r in page['records']]==ids[offset:offset+2]
        assert page['pagination']['has_more']==(offset<4)
    api_request(endpoint+'?'+query+'&limit=11',expected_status=422)
    for cat in ('observations','hemodynamics','ventilator','infusions'):
        api_request(f'/{cat}/{visit}/latest',expected_status=404)
        assert api_request(f'/{cat}/{visit}?{query}')['records']==[]
    alarms=api_request(f'/alarms/{visit}?{query}')['records']
    assert len(alarms)==6
    assert all(r['associated_alarm_group_id'] in {a['observation_group_id'] for a in alarms} for r in history['records'])
    print('[PASS] Alarm linkage, pagination, authentication and category isolation')
    asyncio.run(inspect(visit,db_expected))
    print('ALL WAVEFORM E2E CHECKS PASSED')

if __name__=='__main__': main()
