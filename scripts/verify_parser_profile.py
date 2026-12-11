"""Offline synthetic parser benchmark. No database or network operations."""
import argparse
import cProfile
from datetime import datetime
import io
import json
import math
from pathlib import Path
import pstats
from statistics import median
from time import perf_counter
from unittest.mock import patch

from app.integration import parser
from scripts.verify_extended_e2e import (
    WIB, BPM, HR, metric, build_payload, build_pump_event, build_waveform,
)


def fixtures():
    common = dict(mrn='FIXTURE-MRN-PARSER', visit='FIXTURE-REG-PARSER',
                  bed='FIXTURE-BED-PARSER', observed_at=datetime.now(WIB).replace(microsecond=0))
    return {
        'R01': build_payload([metric(HR, '1.7.4', 80, BPM)],
                             **common, control_id='FIXTURE-ORU-PARSER-R01')[0],
        'R42': build_pump_event('dedicated', **common, control_id='FIXTURE-ORU-PARSER-R42'),
        'R40_waveform': build_waveform('complete', **common,
                                       control_id='FIXTURE-ORU-PARSER-R40')[0],
    }


def stats(values):
    ordered = sorted(values)
    return {'p50_ms': round(median(values), 3),
            'p95_ms': round(ordered[math.ceil(.95 * len(values))-1], 3),
            'max_ms': round(max(values), 3)}


def measure(payload, count):
    original = parser.parse_message
    elapsed = []
    def timed(*args, **kwargs):
        t = perf_counter()
        try:
            return original(*args, **kwargs)
        finally:
            elapsed.append((perf_counter()-t)*1000)
    expected = parser.parse_hl7_message(payload)
    if expected is None:
        raise RuntimeError('Baseline parser rejected synthetic fixture')
    rows = []
    with patch.object(parser, 'parse_message', timed):
        for _ in range(count):
            elapsed.clear()
            t = perf_counter()
            result = parser.parse_hl7_message(payload)
            total = (perf_counter()-t)*1000
            if result != expected or len(elapsed) != 1:
                raise RuntimeError('Parser output changed or unexpected call count')
            rows.append({'total_ms': total, 'hl7apy_ms': elapsed[0],
                         'remaining_ms': total-elapsed[0],
                         'hl7apy_share_pct': elapsed[0]/total*100})
    return {'bytes': len(payload.encode('utf-8')), 'iterations': count,
            'total': stats([r['total_ms'] for r in rows]),
            'hl7apy': stats([r['hl7apy_ms'] for r in rows]),
            'remaining': stats([r['remaining_ms'] for r in rows]),
            'median_hl7apy_share_pct': round(median(r['hl7apy_share_pct'] for r in rows), 2),
            'rows': rows}


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--iterations', type=int, default=30)
    ap.add_argument('--output', default='parser_profile_results.json')
    args = ap.parse_args()
    if not 1 <= args.iterations <= 100:
        ap.error('iterations must be 1–100')
    payloads = fixtures()
    results = {}
    for label, payload in payloads.items():
        results[label] = measure(payload, args.iterations)
        print(label, {k:v for k,v in results[label].items() if k != 'rows'}, flush=True)
    with Path(args.output).open('x', encoding='utf-8') as f:
        json.dump(results, f, indent=2)
    # Separate deterministic profiling run: do not mix cProfile overhead with timings.
    profile = cProfile.Profile()
    profile.enable()
    try:
        for _ in range(3):
            parser.parse_hl7_message(payloads['R40_waveform'])
    finally:
        profile.disable()
    out = io.StringIO()
    pstats.Stats(profile, stream=out).strip_dirs().sort_stats('cumulative').print_stats(40)
    pstats.Stats(profile, stream=out).strip_dirs().sort_stats('tottime').print_stats(40)
    with Path('parser_r40_cprofile.txt').open('x', encoding='utf-8') as f:
        f.write(out.getvalue())
    print('PARSER PROFILING COMPLETE — no application changes')


if __name__ == '__main__':
    main()
