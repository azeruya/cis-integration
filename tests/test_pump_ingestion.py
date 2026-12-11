import asyncio
from datetime import datetime, timezone
from unittest.mock import AsyncMock, Mock, patch

import pytest
from app.integration.parser import parse_hl7_message
from app.integration.listener import handle_message
from app.integration.obr_classifier import SUPPORTED_RESULT_MESSAGE_TYPES
from scripts.pump_event_fixtures import build_pump_event, EQUIPMENT


def fixture(profile='legacy'):
    return build_pump_event(profile, mrn='FIXTURE-MRN-TEST', visit='FIXTURE-REG-TEST',
                            bed='FIXTURE-BED-TEST', control_id='FIXTURE-ORU-TEST',
                            observed_at=datetime(2026,12,9,1,tzinfo=timezone.utc))


def check_ack(raw, expected, result='processed', called=True, error=False):
    writer = Mock(drain=AsyncMock())
    with patch('app.integration.router.handle_oru', new_callable=AsyncMock) as handler:
        handler.return_value = {'status': result}
        if error:
            handler.side_effect = RuntimeError('synthetic failure')
        asyncio.run(handle_message(writer, raw))
        assert handler.await_count == int(called)
    writer.write.assert_called_once()
    frame = writer.write.call_args.args[0]
    assert frame.startswith(b'\x0b') and frame.endswith(b'\x1c\r')
    assert f'MSA|{expected}|FIXTURE-ORU-TEST\r'.encode() in frame
    writer.drain.assert_awaited_once()


@pytest.mark.parametrize('profile,count', [('legacy',7),('dedicated',16)])
def test_parse_pump(profile,count):
    parsed = parse_hl7_message(fixture(profile))
    assert parsed is not None
    assert parsed['metadata']['message_type'] == 'ORU^R42^ORU_R01'
    group, = parsed['observation_groups']
    assert group['observation_group']['block_type'] == 'pump_event'
    assert len(group['observations']) == count
    for obx in group['observations']:
        assert obx['resolved_equipment_instance_id'] == EQUIPMENT
    totals = [o for o in group['observations'] if o['observation_id_components']['identifier'] == '157993']
    assert [o['sub_id'] for o in totals] == (['1.37.1.157993'] if profile == 'legacy' else ['4.3.1.157993','4.3.5.157993'])


@pytest.mark.parametrize('profile', ['legacy','dedicated'])
@pytest.mark.parametrize('status,ack', [('processed','AA'),('duplicate','AA'),('conflict','AE')])
def test_pump_ack(profile,status,ack):
    check_ack(fixture(profile), ack, result=status)


def test_persistence_error():
    check_ack(fixture(), 'AE', error=True)


@pytest.mark.parametrize('replacement', ['182777000^monitoring of patient^SCT','100000^PUMP EVENT^MDC'])
def test_wrong_service(replacement):
    check_ack(fixture().replace('100000^PUMP EVENT^99MNDRY',replacement), 'AE', called=False)


def test_empty_group():
    check_ack('\r'.join(fixture().split('\r')[:4])+'\r','AE',called=False)


def test_pump_payload_rejected_as_alert():
    check_ack(fixture().replace('ORU^R42^ORU_R01','ORU^R40^ORU_R40'),'AE',called=False)


def test_retrieval_allowlist_unchanged():
    assert SUPPORTED_RESULT_MESSAGE_TYPES == ('ORU^R01','ORU^R01^ORU_R01')
