"""Offline differential parser regression; synthetic data only."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
from unittest.mock import patch


def cases():
    from scripts.verify_parser_profile import fixtures
    from app.integration.parser import normalize_hl7_message
    result = fixtures()
    for name, raw in list(result.items()):
        raw = normalize_hl7_message(raw)
        result[name] = raw
        segments = raw.split('\r')
        def change_segment(segment_name, index, value):
            parts = segments.copy()
            for i, segment in enumerate(parts):
                if segment.startswith(segment_name + '|'):
                    fields = segment.split('|')
                    if len(fields) <= index:
                        fields.extend([''] * (index + 1 - len(fields)))
                    fields[index] = value
                    parts[i] = '|'.join(fields)
                    break
            return '\r'.join(parts)
        result[name+'_lf'] = raw.replace('\r', '\n')
        result[name+'_crlf'] = raw.replace('\r', '\r\n')
        result[name+'_alternate_delimiters'] = raw.translate(str.maketrans('|^~\\&', '!%$?#'))
        result[name+'_missing_pid'] = '\r'.join(s for s in segments if not s.startswith('PID|'))
        result[name+'_missing_obr'] = '\r'.join(s for s in segments if not s.startswith('OBR|'))
        result[name+'_missing_visit'] = change_segment('PV1', 19, '')
        result[name+'_empty_value'] = change_segment('OBX', 5, '')
        result[name+'_escaped_name'] = change_segment('PID', 5, r'TEST\F\NAME^SYNTHETIC')
        result[name+'_repeated_pid'] = change_segment('PID', 3, 'SYNTH-A^^^HOSPITAL01^PI~SYNTH-B^^^HOSPITAL01^PI')
        for ver in ('2.3', '2.4', '2.5', '2.5.1', '2.6', '2.7', '9.9'):
            result[name+'_version_'+ver] = change_segment('MSH', 11, ver)
    raw = result['R40_waveform']
    for name, value in [('invalid_array','1^BAD^3'), ('empty_component','1^^3'), ('signed_array','-1^+2^32767'), ('repeated_array','1^2~3^4')]:
        parts = raw.split('\r')
        for i, seg in enumerate(parts):
            fields = seg.split('|')
            if fields[0] == 'OBX' and len(fields)>5 and fields[2]=='NA':
                fields[5] = value
                parts[i] = '|'.join(fields)
                break
        else:
            raise RuntimeError('No waveform NA field found')
        result['R40_'+name] = '\r'.join(parts)
    result.update(empty='', invalid_header='NOT HL7', truncated_header='MSH|^~', header_only=raw.split('\r')[0]+'\r')
    return result


def worker(mode, input_path, output_path):
    import hl7apy
    import hl7apy.core as core
    from importlib.metadata import version
    # Patch dependency version before importing CIS to exercise its startup gate.
    if mode == 'unsupported':
        with patch('importlib.metadata.version', return_value='0.0.0'):
            from app.integration import parser
    else:
        from app.integration import parser
    enabled = core.load_library is not hl7apy.load_library
    if enabled != (mode == 'cached'):
        raise RuntimeError('Unexpected optimization state: '+mode)
    from app.integration.parser_optimization import configure_parser_optimization
    if configure_parser_optimization() != (mode == 'cached'):
        raise RuntimeError('Unexpected repeated configuration result: '+mode)
    outcomes = {}
    for name, raw in json.loads(Path(input_path).read_text()).items():
        try:
            result = parser.parse_hl7_message(raw)
            outcome = {'status': 'none' if result is None else 'parsed', 'value': result}
        except Exception as exc:
            outcome = {'status':'exception', 'type':type(exc).__module__+'.'+type(exc).__name__, 'message':str(exc)}
        outcomes[name] = outcome
    Path(output_path).write_text(json.dumps({'version':version('hl7apy'), 'enabled':enabled, 'outcomes':outcomes}, sort_keys=True))


def main():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument('--output', default='parser_safety_results.json')
    args = ap.parse_args()
    if Path(args.output).exists():
        ap.error('Output exists; choose another name')
    if os.getenv('HL7_LIBRARY_CACHE_ENABLED','false').lower() == 'true':
        ap.error('Start parent with cache disabled')
    if os.getenv('DB_NAME') != 'cis_db_extended_test' or os.getenv('OUTBOUND_ENABLED') != 'false':
        ap.error('Use isolated test environment')
    payloads = cases()
    # Generate once: identical timestamps and raw bytes in every process.
    with tempfile.TemporaryDirectory() as tmp:
        source = Path(tmp)/'cases.json'
        source.write_text(json.dumps(payloads))
        results = {}
        for mode in ('baseline','cached','unsupported','rollback'):
            dest = Path(tmp)/(mode+'.json')
            env = dict(os.environ, HL7_LIBRARY_CACHE_ENABLED='true' if mode in ('cached','unsupported') else 'false')
            subprocess.run([sys.executable,'-m','scripts.verify_parser_safety','--worker',mode,str(source),str(dest)],env=env,check=True)
            results[mode] = json.loads(dest.read_text())
        reference = results['baseline']['outcomes']
        if any(reference[n]['status'] != 'parsed' for n in ('R01','R42','R40_waveform')):
            raise RuntimeError('Positive control rejected by baseline')
        mismatches = {mode:[n for n in payloads if reference[n] != r['outcomes'][n]] for mode,r in results.items() if mode!='baseline'}
        report = {'case_count':len(payloads), 'hl7apy_version':results['baseline']['version'], 'enabled_states':{m:r['enabled'] for m,r in results.items()},'mismatches':mismatches,'baseline_outcome_counts':{s:sum(r['status']==s for r in reference.values()) for s in ('parsed','none','exception')},'cases':{n:{'baseline_status':reference[n]['status'],'equivalent':all(n not in x for x in mismatches.values())} for n in payloads}}
        report['passed'] = not any(mismatches.values())
        with Path(args.output).open('x') as f:
            json.dump(report,f,indent=2)
        print(json.dumps({k:v for k,v in report.items() if k!='cases'},indent=2))
        if not report['passed']:
            raise SystemExit('FAIL: parser mismatch; leave optimization disabled')
        print('ALL OFFLINE DIFFERENTIAL CHECKS PASSED')


if __name__ == '__main__':
    if len(sys.argv)>1 and sys.argv[1]=='--worker':
        worker(*sys.argv[2:])
    else:
        main()
