import json
from datetime import datetime, timedelta, timezone
from decimal import Decimal

import pytest

from app.integration.equipment_resolver import parse_containment_path
from app.observations.waveform_decoder import prepare_waveform_observation
from app.observations.value_interpreter import DEFAULT_DELIMITERS
from app.observations.waveform_aggregation import aggregate_waveform_group

START = datetime(2026, 12, 10, 1, tzinfo=timezone.utc)
END = START + timedelta(seconds=1)


def row(code, text, path, kind, raw, unit=None, unit_text=None):
    result = dict(observation_code=code, observation_text=text, coding_system='MDC',
                  sub_id=path, value_type=kind, value_raw=raw, result_status='R',
                  equipment_resolution_status='explicit', equipment_identifier_type='EUI-64',
                  equipment_instance_id='661000049B000205', equipment_namespace=None,
                  equipment_device_type_hint=None, units_code=unit, units_text=unit_text,
                  units_coding_system='MDC' if unit else None)
    parsed = parse_containment_path(path)
    for k in ('system_id','virtual_device_id','channel_id','metric_id','extension_id'):
        result['containment_'+k] = parsed[k]
    result.update(prepare_waveform_observation(dict(observation_id_components=dict(identifier=code,coding_system='MDC'),
                  sub_id=path,value_type=kind,value=raw,status='R'),DEFAULT_DELIMITERS))
    return result


def rows():
    path='1.1.1.150032'
    return [row('150032','MDC_PRESS_BLD_ART',path,'NA','800^850^32767^1200'),
            row('68320','MDC_ATTR_SAMPLE_RATE',path+'.1','NM','4','264640','MDC_DIM_HZ'),
            row('2381','MDC_ATTR_NU_MSMT_RES',path+'.2','NM','0.1','266016','MDC_DIM_MMHG'),
            row('68323','MDC_ATTR_DATA_RANGE',path+'.3','NM','-500^+3600'),
            row('262196','MDC_EVT_INOP',path+'.4','NM','32767')]


def aggregate(data, **overrides):
    args=dict(message_type='ORU^R40^ORU_R40',service_identifier='BOUNDED WAVEFORM',service_coding_system='',
              start_at=START,end_at=END,admitted_at=START-timedelta(hours=1),as_of=END,
              delimiters=DEFAULT_DELIMITERS)
    args.update(overrides)
    return aggregate_waveform_group(data,**args)


def test_reconstruction_preserves_sample_position():
    result=aggregate(rows())
    assert result['record_status']=='partial'
    w=result['waveforms'][0]
    assert w['samples']==[Decimal('80'),Decimal('85'),None,Decimal('120')]
    assert w['raw_samples'][2]==32767
    assert w['sample_interval_seconds']==Decimal('0.25')
    assert w['invalid_sample_count']==1


@pytest.mark.parametrize('index,changes,reason',[
    (0,{'equipment_resolution_status':'missing'},'unresolved_waveform_equipment'),
    (0,{'value_decoded':{'kind':'samples','samples':[1,2,3,4]}},'inconsistent_waveform_array'),
    (0,{'abnormal_flags':'DEMO'},'invalid_waveform_observation'),
    (1,{'units_code':'266016'},'invalid_sample_rate_unit'),
    (2,{'units_code':'262656'},'invalid_resolution_unit'),
    (2,{'equipment_instance_id':'661000049B000206'},'missing_waveform_metadata'),
])
def test_bad_observation(index,changes,reason):
    data=rows(); data[index].update(changes)
    assert aggregate(data)['reason']==reason


def test_duplicate_role():
    data=rows(); data.append(data[1].copy())
    assert aggregate(data)['reason']=='duplicate_waveform_role'


def test_count_mismatch():
    assert aggregate(rows(),end_at=START+timedelta(milliseconds=500))['reason']=='waveform_sample_count_mismatch'


def test_missing_marker_not_assumed():
    assert aggregate(rows()[:-1])['reason']=='sample_outside_reported_range'


@pytest.mark.parametrize('changes,reason',[
    ({'message_type':'ORU^R01^ORU_R01'},'unsupported_waveform_service'),
    ({'end_at':None},'invalid_waveform_end'),
    ({'as_of':START},'invalid_waveform_end'),
    ({'discharged_at':START+timedelta(milliseconds=500)},'invalid_waveform_end'),
    ({'delimiters':{}},'unsupported_waveform_delimiters'),
])
def test_context(changes,reason):
    assert aggregate(rows(),**changes)['reason']==reason
