from copy import deepcopy
from decimal import Decimal
import pytest
from app.mapping.alarm_registry import ALARM_FACET_REGISTRY
from app.observations.alarm_aggregation import aggregate_alarm_event, decode_inactivation, STANDARD_DELIMITERS
from tests.test_clinical_aggregation import make_measurement
from tests.test_clinical_eligibility import ADMITTED_AT, OBSERVED_AT, DISCHARGED_AT, AS_OF


def make_facets(inactivation='audio-paused~alert-acknowledged'):
    rows = []
    for n, value in [(1,'196674^MDC_EVT_LO_VAL_LT_LIM^MDC'), (2,'88'), (3,'start'),
                     (4,'active'), (5,inactivation), (6,'PH'), (7,'SP')]:
        if n == 5 and value is None:
            continue
        r = make_measurement('150456','MDC_PULS_OXIM_SAT_O2','1.3.1','88','262688','MDC_DIM_PERCENT')
        r.update(sub_id=f'1.3.1.150456.{n}', containment_extension_id=str(n),
                 value_raw=value, observed_at=OBSERVED_AT if n in (1,2) else None,
                 abnormal_flags='L~PH~SP' if n == 1 else None,
                 observation_id=n, reference_range='90-100' if n == 2 else None)
        if n != 2:
            d = ALARM_FACET_REGISTRY[n]
            r.update(observation_code=d.observation_code, observation_text=d.observation_text,
                     value_type=d.value_type, value_numeric=None, value_decoded=None)
        rows.append(r)
    return rows


def aggregate(rows, **kwargs):
    context = dict(message_type='ORU^R40^ORU_R40', service_identifier='196616',
                   service_coding_system='MDC', admitted_at=ADMITTED_AT,
                   discharged_at=DISCHARGED_AT, as_of=AS_OF,
                   delimiters=STANDARD_DELIMITERS, obr_parent_raw='^123&Gateway')
    context.update(kwargs)
    return aggregate_alarm_event(rows, **context)


def test_threshold_event():
    result = aggregate(make_facets())
    assert result['record_status'] == 'available', result
    e = result['event']
    assert e['source']['value'] == Decimal('88')
    assert e['source']['unit'] == '%'
    assert e['source']['reference_range_raw'] == '90-100'
    assert e['priority'] == 'PH' and e['alert_type'] == 'SP'
    assert e['event_at'] == OBSERVED_AT
    assert e['inactivation_state']['acknowledged_at_source'] is True
    assert e['obr_parent_raw'] == '^123&Gateway'


@pytest.mark.parametrize('raw,expected', [(None,None),('',False),('alert-acknowledged',True)])
def test_inactivation(raw,expected):
    e = aggregate(make_facets(raw))['event']
    assert e is not None
    state = e['inactivation_state']
    assert (None if state is None else state['acknowledged_at_source']) == expected


@pytest.mark.parametrize('raw',['audio-paused~audio-off','alarm-paused~alarm-off',
                                'audio-paused~audio-paused','~','unknown',None])
def test_bad_inactivation(raw):
    assert decode_inactivation(raw) is None


@pytest.mark.parametrize('index,changes,reason', [
    (0,{'abnormal_flags':'L~PH~SP~DEMO'},'invalid_or_demo_alarm'),
    (0,{'abnormal_flags':'L~PM~SP'},'conflicting_alarm_flags'),
    (0,{'observed_at':None},'invalid_observation_timestamp'),
    (1,{'observed_at':None},'invalid_observation_timestamp'),
    (1,{'observed_at':DISCHARGED_AT},'observation_after_discharge'),
    (1,{'units_code':'266016'},'invalid_threshold_source'),
    (2,{'value_raw':'unknown'},'invalid_phase_or_state'),
    (3,{'value_raw':'inactive'},'conflicting_phase_state'),
    (4,{'value_raw':'audio-paused~audio-off'},'invalid_inactivation_state'),
    (5,{'value_raw':'PN'},'invalid_priority_type'),
    (6,{'result_status':'X'},'invalid_result_status'),
    (6,{'equipment_instance_id':'661000049B000206'},'conflicting_alarm_source'),
    (6,{'sub_id':'1.3.2.150456.7','containment_channel_id':'2'},'conflicting_alarm_source'),
])
def test_invalid_event(index,changes,reason):
    rows = make_facets()
    rows[index].update(changes)
    result = aggregate(rows)
    assert result == {'record_status':'unavailable','event':None,'reason':reason}


def test_duplicate_and_missing():
    rows = make_facets()
    assert aggregate(rows + [deepcopy(rows[-1])])['reason'] == 'duplicate_alarm_facet'
    assert aggregate(rows[:-1])['reason'] == 'missing_required_facet'


def test_end_latched():
    rows = make_facets()
    rows[0]['abnormal_flags'] = 'N~PH~SP'
    rows[2]['value_raw'] = 'end'
    rows[3]['value_raw'] = 'latched'
    assert aggregate(rows)['event']['alarm_state'] == 'latched'


def test_technical_alarm():
    rows = make_facets()
    for n,r in enumerate(rows,1):
        r.update(sub_id=f'1.7.0.196880.{n}', containment_virtual_device_id='7',
                 containment_channel_id='0', containment_metric_id='196880')
    rows[0].update(value_raw='196880^MDC_EVT_LEAD_OFF^MDC', abnormal_flags='A~PH~ST')
    d = ALARM_FACET_REGISTRY[2]
    rows[1].update(observation_code=d.observation_code, observation_text=d.observation_text,
                   value_type='CWE', value_raw='69953^MDC_DEV_MON_PT_PHYSIO_MULTI_PARAM_MDS^MDC',
                   observed_at=None)
    rows[-1]['value_raw'] = 'ST'
    e = aggregate(rows)['event']
    assert e is not None and e['alarm']['label'] == 'ECG lead off'
    assert e['source']['kind'] == 'device'


def test_unsupported_code():
    rows = make_facets(); rows[0]['value_raw'] = '999999^UNKNOWN^MDC'
    assert aggregate(rows)['event'] is None


def test_envelope_and_delimiters():
    assert aggregate(make_facets(),message_type='ORU^R01')['reason'] == 'unsupported_alarm_envelope'
    assert aggregate(make_facets(),delimiters={})['reason'] == 'unsupported_alarm_delimiters'
