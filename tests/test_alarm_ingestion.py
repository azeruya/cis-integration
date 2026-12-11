import asyncio
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock, Mock, patch
import pytest
from app.integration.parser import parse_hl7_message
from app.integration.listener import handle_message
from app.integration.patient_matching import group_time_conflict
from app.integration.acknowledgements.ack_generator import generate_ack
from scripts.alarm_event_fixtures import build_alarm_event

STAMP=datetime(2026,12,10,1,tzinfo=timezone.utc)

def fixture(**kwargs):
    return build_alarm_event(mrn='FIXTURE-MRN-TEST',visit='FIXTURE-REG-TEST',bed='FIXTURE-BED-TEST',control_id='FIXTURE-ORU-TEST',observed_at=STAMP,**kwargs)

@pytest.mark.parametrize('value',['audio-paused~alert-acknowledged','',None])
def test_preserve_inactivation(value):
    parsed=parse_hl7_message(fixture(inactivation=value,parent=123))
    g,=parsed['observation_groups']
    assert g['observation_group']['parent_order_number'].startswith('^123&')
    o=[o for o in g['observations'] if o['sub_id'].endswith('.5')]
    assert [r['value'] for r in o] == ([] if value is None else [value])
    assert g['observations'][0]['abnormal_flag']=='L~PH~SP'

@pytest.mark.parametrize('status,expected',[('processed','AA'),('duplicate','AA'),('conflict','AE')])
def test_alarm_ack(status,expected):
    writer=Mock(drain=AsyncMock())
    with patch('app.integration.router.handle_oru',new_callable=AsyncMock) as handler:
        handler.return_value={'status':status}
        asyncio.run(handle_message(writer,fixture(supporting=True)))
        handler.assert_awaited_once()
    frame=writer.write.call_args.args[0]
    assert b'|ACK^R40^ACK|' in frame
    assert f'MSA|{expected}|FIXTURE-ORU-TEST\r'.encode() in frame


def test_invalid_envelope():
    raw=fixture().replace('196616^MDC_EVT_ALARM^MDC|||','100000^PUMP EVENT^99MNDRY|||',1)
    writer=Mock(drain=AsyncMock())
    with patch('app.integration.router.handle_oru',new_callable=AsyncMock) as handler:
        asyncio.run(handle_message(writer,raw))
        handler.assert_not_awaited()
    assert b'MSA|AE|FIXTURE-ORU-TEST\r' in writer.write.call_args.args[0]


def test_unique_ack_identity():
    p=parse_hl7_message(fixture())
    a,b=generate_ack(p),generate_ack(p)
    assert a.split('|')[9]!=b.split('|')[9]
    assert a.split('|')[14:16]==['NE','NE']


def rows():
    from app.integration.timestamp_utils import parse_hl7_timestamp
    return [dict(observation_code=o['observation_id_components']['identifier'], coding_system=o['observation_id_components']['coding_system'],sub_id=o['sub_id'],value_type=o['value_type'],value_raw=o['value'],result_status=o['status'],observed_at=parse_hl7_timestamp(o['timestamp']),raw_obx_segment=o['raw_segment']) for o in parse_hl7_message(fixture())['observation_groups'][0]['observations']]


def test_timestamp_exemption_is_scoped():
    admission=dict(status='matched',admitted_at=STAMP-timedelta(hours=1),discharged_at=None)
    observations=rows()
    assert group_time_conflict(admission,STAMP,observations,alarm_block=True) is None
    assert group_time_conflict(admission,STAMP,observations) == 'missing_observation_timestamp'
    observations[0]['observed_at']=None
    assert group_time_conflict(admission,STAMP,observations,alarm_block=True) is not None


def test_threshold_source_requires_timestamp():
    admission=dict(status='matched',admitted_at=STAMP-timedelta(hours=1),discharged_at=None)
    observations=rows()
    observations[1]['observed_at']=None
    assert group_time_conflict(admission,STAMP,observations,alarm_block=True) == 'missing_observation_timestamp'
