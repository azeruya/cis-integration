import asyncio
import json
from datetime import datetime, timezone, timedelta
from unittest.mock import AsyncMock
import pytest
from app.observations.waveform_decoder import prepare_waveform_observation
from app.observations.value_interpreter import DEFAULT_DELIMITERS, prepare_decoded_observation
from app.integration.patient_matching import group_time_conflict
from app.integration.observation_repository import save_observation_group_and_results
from app.integration.alarm_envelope import validate_alarm_message


def observation(raw='800^850^32767^1200', code='150032', kind='NA', path='1.1.1.150032', status='R'):
    return dict(value=raw, value_type=kind, status=status, sub_id=path,
                observation_id_components={'identifier':code,'coding_system':'MDC'})


def decode(o, delimiters=DEFAULT_DELIMITERS):
    return prepare_waveform_observation(o, delimiters)


def test_adc_array_preserves_sentinel():
    assert json.loads(decode(observation())['value_decoded']) == {'kind':'samples','samples':[800,850,32767,1200]}


def test_sample_range():
    o=observation('-500^+3600','68323','NM','1.1.1.150032.3')
    assert json.loads(decode(o)['value_decoded']) == {'kind':'sample_range','minimum':-500,'maximum':3600}


def test_pacing_offsets():
    o=observation('4518.0^5166.0','664069','NA','1.7.6.131330.5')
    assert json.loads(decode(o)['value_decoded']) == {'kind':'pacing_offsets','offsets':['4518.0','5166.0']}


@pytest.mark.parametrize('raw',['1^^2','1^2.5','1~2','1^NaN','1^ 2','1^','2147483648','1^\\F\\','1^２'])
def test_malformed_arrays(raw):
    assert decode(observation(raw))['value_decode_status']=='invalid'


def test_sample_limit():
    assert decode(observation('^'.join(['1']*10000)))['value_decode_status']=='decoded'
    assert decode(observation('^'.join(['1']*10001)))['value_decode_reason']=='waveform_sample_limit'


def test_range_order():
    assert decode(observation('4^2','68323','NM','1.1.1.150032.3'))['value_decode_status']=='invalid'


def test_missing_invalid_and_delimiters():
    assert decode(observation(''))['value_decode_status']=='missing'
    assert decode(observation(status='X'))['value_decode_status']=='invalid'
    assert decode(observation(), dict(DEFAULT_DELIMITERS,component='!'))['value_decode_status']=='unsupported'


def test_generic_decoder_unchanged():
    assert prepare_decoded_observation(observation(), DEFAULT_DELIMITERS)['value_decode_status']!='decoded'
    o=observation('128','68320','NM','1.1.1.150032.1')
    assert decode(o)==prepare_decoded_observation(o,DEFAULT_DELIMITERS)


STAMP=datetime(2026,12,10,1,tzinfo=timezone.utc)
END=STAMP+timedelta(seconds=6)
ADMISSION=dict(status='matched',admitted_at=STAMP-timedelta(hours=1),discharged_at=END)


def row(timestamp=''):
    raw='|'.join(['OBX','1','NA','150032^MDC_PRESS_BLD_ART^MDC','1.1.1.150032','800^850','','','','','','R','','',timestamp])
    return dict(observed_at=None, result_status='R',value_type='NA',value_raw='800^850',observation_code='150032',coding_system='MDC',sub_id='1.1.1.150032',raw_obx_segment=raw)


def test_interval_exemption_is_scoped():
    assert group_time_conflict(ADMISSION,STAMP,[row()],waveform_block=True,group_end_at=END) is None
    assert group_time_conflict(ADMISSION,STAMP,[row()])=='missing_observation_timestamp'
    assert group_time_conflict(ADMISSION,STAMP,[row('bad')],waveform_block=True,group_end_at=END)=='missing_observation_timestamp'


@pytest.mark.parametrize('end',[None,STAMP,STAMP-timedelta(seconds=1)])
def test_invalid_interval(end):
    assert group_time_conflict(ADMISSION,STAMP,[row()],waveform_block=True,group_end_at=end)=='invalid_waveform_interval'


def test_interval_crosses_discharge():
    assert group_time_conflict(ADMISSION,STAMP,[row()],waveform_block=True,group_end_at=END+timedelta(seconds=1))=='waveform_interval_after_discharge'


@pytest.mark.parametrize('message_type,service,expected', [('ORU^R40^ORU_R40','BOUNDED WAVEFORM',True),('ORU^R01^ORU_R01','BOUNDED WAVEFORM',False),('ORU^R40^ORU_R40','196616',False)])
def test_persistence_decoder_scope(message_type,service,expected):
    conn=AsyncMock();conn.fetchval.return_value='group'
    parsed={'metadata':{'message_type':message_type,'delimiters':DEFAULT_DELIMITERS},'observation_groups':[{'group_index':1,'observation_group':{'universal_service_identifier_components':{'identifier':service,'coding_system':''}},'observations':[observation()]}]}
    asyncio.run(save_observation_group_and_results(conn,'message',parsed))
    args=conn.execute.await_args.args
    assert args[8]=='800^850^32767^1200'
    assert (args[33]=='decoded') is expected
    if expected: assert json.loads(args[35])['samples'][2]==32767


@pytest.mark.parametrize('services',[[('196616','MDC'),('182777000','SCT'),('BOUNDED WAVEFORM','')],[('196616','MDC'),('BOUNDED WAVEFORM',''),('182777000','SCT')]])
def test_documented_block_orders(services):
    parsed={'metadata':{'sending_application':'S','sending_facility':'F','message_control_id':'1','hl7_version':'2.6'},'observation_groups':[{'observation_group':{'universal_service_identifier_components':{'identifier':s,'coding_system':c}},'observations':[{}]} for s,c in services]}
    assert validate_alarm_message(parsed,'MSH|x\r')
