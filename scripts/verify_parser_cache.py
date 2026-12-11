"""Offline library lookup caching experiment; no production changes."""
import argparse
import inspect
import json
from functools import lru_cache
from importlib.metadata import version
from pathlib import Path
from time import perf_counter
from unittest.mock import patch
import hl7apy
import hl7apy.core as core
from app.integration import parser
from scripts.verify_parser_profile import fixtures, stats


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--iterations', type=int, default=30)
    ap.add_argument('--output', default='parser_cache_experiment.json')
    args = ap.parse_args()
    if not 1 <= args.iterations <= 100:
        ap.error('iterations must be 1–100')
    if Path(args.output).exists():
        ap.error('Output already exists; choose another name')
    original = core.load_library
    if original is not hl7apy.load_library:
        raise RuntimeError('Unexpected library alias; inspect installed version first')
    print('hl7apy:', version('hl7apy'))
    print(inspect.getsource(original))
    # Only cache calls with immutable string/None arguments; do not cache failures.
    cached = lru_cache(maxsize=32)(original)
    def lookup(*a, **kw):
        if all(isinstance(v, (str, type(None))) for v in (*a, *kw.values())):
            return cached(*a, **kw)
        return original(*a, **kw)
    results = {'hl7apy_version': version('hl7apy'), 'scope': 'core.load_library alias only', 'cases': {}}
    for name, payload in fixtures().items():
        expected = parser.parse_hl7_message(payload)
        if expected is None:
            raise RuntimeError('Baseline rejected ' + name)
        with patch.object(core, 'load_library', lookup):
            if parser.parse_hl7_message(payload) != expected:
                raise RuntimeError('Warmup mismatch: ' + name)
        baseline, experimental = [], []
        cached.cache_clear()
        for i in range(args.iterations):
            for mode in (('baseline', 'cached') if i % 2 == 0 else ('cached', 'baseline')):
                with patch.object(core, 'load_library', lookup if mode == 'cached' else original):
                    t = perf_counter()
                    actual = parser.parse_hl7_message(payload)
                    elapsed = (perf_counter() - t) * 1000
                if actual != expected:
                    raise RuntimeError('Parser output mismatch: ' + name + ' ' + mode)
                (baseline if mode == 'baseline' else experimental).append(elapsed)
        b, c = stats(baseline), stats(experimental)
        info = cached.cache_info()._asdict()
        if not info['hits']:
            raise RuntimeError('Cache did not intercept repeated lookups')
        results['cases'][name] = {'iterations_per_mode': args.iterations,
            'baseline': b, 'cached': c, 'speedup_p50': b['p50_ms']/c['p50_ms'],
            'cache_info': info, 'exact_fixture_equivalence': True,
            'baseline_ms': baseline, 'cached_ms': experimental}
        print(name, b, c, info, flush=True)
    with Path(args.output).open('x', encoding='utf-8') as f:
        json.dump(results, f, indent=2)
    print('OFFLINE CACHE EXPERIMENT COMPLETE — no application changes')


if __name__ == '__main__':
    main()
