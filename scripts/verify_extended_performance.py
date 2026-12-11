"""Local synthetic CIS benchmark, Python 3.9. No production traffic."""
import argparse
import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timedelta
import json
import math
import os
from pathlib import Path
from time import perf_counter
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from uuid import uuid4

from scripts.verify_extended_e2e import (
    CATEGORIES, BPM, BASE_URL, DB_NAME, DB_HOST, WIB, db_check,
    api_request, create_fixture_admission, build_payload, metric, HR,
    build_pump_event, build_waveform, replay_message,
)
from scripts.verify_strict_retrieval import API_KEY
from app.database.connection import connect_to_db, get_db_pool, close_db_connection


def summarize(rows, elapsed):
    times = sorted(r['ms'] for r in rows)
    def pct(p):
        return round(times[max(0, math.ceil(p * len(times)) - 1)], 2)
    return dict(requests=len(rows), errors=sum(not r['ok'] for r in rows),
                p50_ms=pct(.5), p95_ms=pct(.95), p99_ms=pct(.99),
                max_ms=round(max(times), 2), operations_per_second=round(len(rows)/elapsed, 2),
                mean_bytes=round(sum(r['bytes'] for r in rows)/len(rows)))


def timed_get(path, visit, expected_ids, history):
    t = perf_counter()
    size = 0
    try:
        with urlopen(Request(BASE_URL + path, headers={'X-API-Key': API_KEY,
                                                       'Accept': 'application/json'}), timeout=15) as r:
            body = r.read()
            size = len(body)
            if r.status != 200:
                raise RuntimeError('HTTP status')
        data = json.loads(body)
        records = data['records'] if history else [data]
        if [x['observation_group_id'] for x in records] != expected_ids:
            raise RuntimeError('Unexpected records')
        if any(x['visit_number'] != visit for x in records):
            raise RuntimeError('Visit mismatch')
        return dict(ms=(perf_counter()-t)*1000, bytes=size, ok=True)
    except Exception as e:
        return dict(ms=(perf_counter()-t)*1000, bytes=size, ok=False, error=type(e).__name__)


async def ingest(n):
    run = uuid4().hex[:12].upper()
    mrn, visit, bed = (f'FIXTURE-{k}-{run}-PERF' for k in ('MRN','REG','BED'))
    start = datetime.now(WIB).replace(microsecond=0)-timedelta(minutes=20)
    r = create_fixture_admission(run+'-PERF', mrn, visit, bed, start)
    assert r['status']=='accepted' and r['delivery_status']=='pending'
    stats = {}; controls = []
    for label in ('R01','R42','R40_waveform'):
        rows=[]; wall=0
        for i in range(n):
            k=dict(mrn=mrn,visit=visit,bed=bed,observed_at=start+timedelta(seconds=60+i),
                   control_id=f'FIXTURE-ORU-{run}-{label}-{i}')
            if label=='R01':
                payload,control=build_payload([metric(HR,'1.7.4',80,BPM)],**k)
            elif label=='R42':
                payload=build_pump_event('dedicated',**k); control=k['control_id']
            else:
                payload,_,_=build_waveform('complete',**k); control=k['control_id']
            t=perf_counter()
            try:
                await asyncio.wait_for(replay_message(payload,control), timeout=20)
                ok=True; err=None
            except Exception as e:
                ok=False; err=type(e).__name__
            dt=perf_counter()-t; wall+=dt
            rows.append(dict(ms=dt*1000,bytes=len(payload.encode('utf-8')),ok=ok,error=err))
            controls.append(control)
            if not ok:
                print('Stopping ingestion after failed ACK:', label, err, flush=True)
                break
        stats[label]=summarize(rows,wall)
        print(label,stats[label],flush=True)
        if stats[label]['errors']: break
    await connect_to_db()
    try:
        pool=await get_db_pool()
        async with pool.acquire() as c:
            persisted=await c.fetchval('SELECT count(*) FROM integration_messages WHERE message_control_id=ANY($1::text[]) AND processing_status=\'processed\'',controls)
            outbox=await c.fetch('SELECT io.status,io.attempt_count FROM integration_outbox io JOIN admissions a USING(admission_id) WHERE a.external_visit_id=$1',visit)
            safe=len(outbox)==1 and all(x['status']=='pending' and x['attempt_count']==0 for x in outbox)
    finally:
        await close_db_connection()
    return dict(visit=visit, metrics=stats, attempted=len(controls), processed=persisted,
                outbound_safe=safe, passed=persisted==3*n and safe and all(not x['errors'] for x in stats.values()))


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--confirm-local-test-db',action='store_true',required=True)
    p.add_argument('--visit',required=True,help='Successful 9.9.9A synthetic Patient A visit')
    p.add_argument('--start-date',required=True)
    p.add_argument('--end-date',required=True)
    p.add_argument('--requests',type=int,default=30)
    p.add_argument('--messages-per-type',type=int,default=10)
    p.add_argument('--output',default='extended_performance_results.json')
    a=p.parse_args()
    if (not __debug__ or DB_NAME!='cis_db_extended_test' or DB_HOST not in ('127.0.0.1','localhost','::1')
        or BASE_URL!='http://127.0.0.1:8002/api/v1' or os.getenv('OUTBOUND_ENABLED','').lower()!='false'
        or not a.visit.startswith('FIXTURE-REG-') or not a.visit.endswith('-A')
        or not 10<=a.requests<=100 or not 1<=a.messages_per_type<=30):
        p.error('Use isolated extended DB/API, outbound disabled, synthetic Patient A and bounded workload')
    asyncio.run(db_check())
    q=urlencode(dict(start_date=a.start_date,end_date=a.end_date,limit=10,offset=0))
    paths=[]
    for cat in CATEGORIES:
        base=f'/{cat}/{a.visit}'
        latest=api_request(base+'/latest')
        hist=api_request(base+'?'+q)
        ids=[r['observation_group_id'] for r in hist['records']]
        assert ids and latest['observation_group_id']==ids[-1], (cat,'choose correct history dates')
        paths.extend([(cat+'/latest',base+'/latest',[ids[-1]],False),(cat+'/history',base+'?'+q,ids,True)])
    report=dict(visit=a.visit, start_date=a.start_date,end_date=a.end_date, http=[], ingestion=None)
    for label,path,ids,history in paths:
        for concurrency in (1,5,10):
            # One warm-up excluded from measurement for each workload.
            assert timed_get(path,a.visit,ids,history)['ok']
            t=perf_counter()
            with ThreadPoolExecutor(max_workers=concurrency) as ex:
                rows=list(ex.map(lambda _:timed_get(path,a.visit,ids,history),range(a.requests)))
            stats=summarize(rows,perf_counter()-t)
            report['http'].append(dict(endpoint=label,concurrency=concurrency,**stats))
            print(label,'concurrency',concurrency,stats,flush=True)
    report['ingestion']=asyncio.run(ingest(a.messages_per_type))
    Path(a.output).write_text(json.dumps(report,indent=2),encoding='utf-8')
    print('Results:',a.output)
    if any(x['errors'] for x in report['http']) or not report['ingestion']['passed']:
        raise SystemExit('Benchmark detected errors; inspect results')
    print('BENCHMARK COMPLETED WITHOUT DETECTED ERRORS (not a production SLA test)')


if __name__=='__main__':
    main()
