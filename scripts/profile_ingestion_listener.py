"""Temporary local-only timing harness; run as scripts.profile_ingestion_listener."""
import asyncio
from contextvars import ContextVar
from functools import wraps
import json
import os
from pathlib import Path
from time import perf_counter

from app import config
from app.integration import listener, observation_repository
from app.integration.handlers import oru_handler
from app.main import main

CURRENT = ContextVar('ingestion_profile', default=None)
OUTPUT = Path('ingestion_stage_timings.jsonl')


def add(name, elapsed):
    row = CURRENT.get()
    if row is not None:
        row['stages_ms'][name] = row['stages_ms'].get(name, 0) + elapsed * 1000
        row['calls'][name] = row['calls'].get(name, 0) + 1


def instrument(module, name, stage, asynchronous=False):
    original = getattr(module, name)
    if asynchronous:
        @wraps(original)
        async def wrapped(*args, **kwargs):
            t = perf_counter()
            try:
                return await original(*args, **kwargs)
            finally:
                add(stage, perf_counter() - t)
    else:
        @wraps(original)
        def wrapped(*args, **kwargs):
            t = perf_counter()
            try:
                result = original(*args, **kwargs)
                if stage == 'parse' and result is not None and CURRENT.get() is not None:
                    CURRENT.get()['message_type'] = result['metadata']['message_type']
                return result
            finally:
                add(stage, perf_counter() - t)
    setattr(module, name, wrapped)


def install():
    instrument(listener, 'parse_hl7_message', 'parse')
    instrument(listener, 'route_message', 'route_total', True)
    instrument(listener, 'send_ack', 'ack_write', True)
    instrument(oru_handler, 'save_incoming_message', 'message_insert', True)
    instrument(oru_handler, 'save_observation_group_and_results', 'observation_save_total', True)
    instrument(oru_handler, 'match_and_update_observation_groups', 'matching', True)
    instrument(oru_handler, 'mark_message_processed', 'mark_processed', True)
    instrument(observation_repository, 'prepare_decoded_observation', 'generic_decode')
    instrument(observation_repository, 'prepare_waveform_observation', 'waveform_decode')
    original = listener.handle_message

    @wraps(original)
    async def measured(writer, hl7_message):
        row = {'message_type': 'unknown', 'bytes': len(hl7_message.encode('utf-8')),
               'stages_ms': {}, 'calls': {}}
        token = CURRENT.set(row)
        t = perf_counter()
        try:
            return await original(writer, hl7_message)
        finally:
            row['total_ms'] = round((perf_counter() - t) * 1000, 3)
            row['stages_ms'] = {k: round(v, 3) for k, v in row['stages_ms'].items()}
            CURRENT.reset(token)
            with OUTPUT.open('a', encoding='utf-8') as f:
                f.write(json.dumps(row, allow_nan=False) + '\n')
    listener.handle_message = measured


if __name__ == '__main__':
    if (config.DB_NAME != 'cis_db_extended_test' or config.DB_HOST not in ('127.0.0.1','localhost','::1')
            or config.HL7_HOST != '127.0.0.1' or config.HL7_PORT != 2575
            or os.getenv('OUTBOUND_ENABLED', '').lower() != 'false'):
        raise SystemExit('Local extended test database, loopback listener and outbound disabled required')
    if OUTPUT.exists():
        raise SystemExit('Archive ingestion_stage_timings.jsonl before starting a new run')
    install()
    asyncio.run(main())
