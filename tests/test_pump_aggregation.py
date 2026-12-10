from datetime import datetime, timezone, timedelta
from decimal import Decimal
import pytest
from app.integration.equipment_resolver import parse_containment_path
from app.mapping.pump_parameter_registry import PUMP_PARAMETER_DEFINITIONS
from app.observations.value_interpreter import prepare_decoded_observation
from app.observations.pump_aggregation import aggregate_pump_group, evaluate_pump_observation

NOW = datetime(2026, 12, 10, 4, tzinfo=timezone.utc)
CONTEXT = dict(message_type='ORU^R42^ORU_R01', service_identifier='100000',
               service_coding_system='99MNDRY', admitted_at=NOW-timedelta(hours=2), as_of=NOW)


def record(field, raw, path='4.3.1', role='primary_delivery', **overrides):
    d = next(d for d in PUMP_PARAMETER_DEFINITIONS if d.field_name == field and role in d.roles)
    sub_id = path + '.' + d.observation_code
    parts = parse_containment_path(sub_id)
    r = dict(observation_id=1, coding_system=d.coding_system, observation_code=d.observation_code,
             observation_text=d.observation_text, sub_id=sub_id, value_type=d.value_type,
             value_raw=raw, value_numeric=Decimal(raw) if d.value_type=='NM' else None,
             units_code=d.unit_code, units_text=d.unit_text, units_coding_system='MDC',
             result_status='R', observed_at=NOW-timedelta(minutes=1), abnormal_flags=None,
             equipment_resolution_status='inherited', equipment_identifier_type='EUI-64',
             equipment_instance_id='661000049B000205', equipment_namespace=None,
             equipment_device_type_hint='Pump')
    for key in ('system_id','virtual_device_id','channel_id','metric_id','extension_id'):
        r['containment_'+key] = parts[key]
    r.update(prepare_decoded_observation(dict(value_type=d.value_type,value=raw,status='R')))
    r.update(overrides)
    return r


def aggregate(*records):
    return aggregate_pump_group(records, **CONTEXT)


def test_actual_dose_exact_unit():
    r = record('actual_dose_rate','0.05')
    result = evaluate_pump_observation(r, **CONTEXT)
    assert result.eligible and result.mapped.value == Decimal('0.05')
    assert result.mapped.unit == 'mcg/kg/min'
    assert not evaluate_pump_observation(dict(r, units_code='265266'), **CONTEXT).eligible


def test_no_dose_inference():
    g = aggregate(record('infusion_rate','3'), record('concentration','0.08'))['groups'][0]
    assert g['values']['actual_dose_rate'] is None


def test_indices_separate():
    g = aggregate(record('drug_name','Drug A'),record('infusion_rate','5',path='4.4.1'))['groups']
    assert len(g)==2
    assert g[0]['values']['drug_name']=='Drug A'
    assert g[0]['values']['infusion_rate'] is None
    assert g[1]['values']['drug_name'] is None
    assert g[1]['values']['infusion_rate']==Decimal('5')
    assert 'slot_number' not in g[1]['values']


def test_equipment_separate():
    g=aggregate(record('drug_name','Drug A'),record('infusion_rate','5',equipment_instance_id='661000049B000206'))['groups']
    assert len(g)==2


def test_counter_scope():
    g=aggregate(record('total_delivered_volume','1.25'),record('total_delivered_volume','0.05',path='4.3.5',role='clinician_dose'))['groups']
    assert [x['values']['total_delivered_volume'] for x in g]==[Decimal('1.25'),Decimal('0.05')]


def test_legacy_requires_device_id():
    r=record('infusion_rate','0',path='1.37.1',role='legacy_delivery')
    assert aggregate(r)['groups']==[]
    id_record=record('device_id','SYNTHETIC-PUMP-1',path='1.37.1',role='legacy_delivery')
    g=aggregate(r,id_record)['groups'][0]
    assert g['values']['infusion_rate']==0 and g['values']['slot_number'] is None
    assert aggregate(r,id_record,id_record)['groups']==[]


def test_conflicting_dedicated_id():
    assert aggregate(record('device_id','A'),record('device_id','B'),record('infusion_rate','3'))['groups']==[]


def test_pointer_not_label():
    g=aggregate(record('drug_name_pointer','LIBRARY-001'))['groups'][0]
    assert g['values']['drug_name'] is None
    assert g['values']['drug_name_pointer']=='LIBRARY-001'


def test_status_not_event():
    g=aggregate(record('pump_status','60067^MNDRY_INFUSION_STATUS_RUNNING^99MNDRY'),record('event_type','197289^MDC_EVT_PUMP_DELIV_STOP^MDC'))['groups'][0]
    assert g['values']['pump_status']['label']=='Running'
    assert g['values']['event_type']['label']=='Stop'


def test_program_mode_separate():
    r=record('program_mode','477312^MDC_ENUMGV_PUMP_PROGRAM_DELIVERY_MODE__pump-program-delivery-mode-continuous^MDC',path='4.3.5',role='clinician_dose')
    assert aggregate(r)['groups'][0]['values']['program_mode']['label']=='Continuous'


@pytest.mark.parametrize('overrides',[dict(result_status='X'),dict(abnormal_flags='INV'),dict(abnormal_flags='DEMO'),dict(observed_at=NOW+timedelta(seconds=1)),dict(observed_at=NOW-timedelta(hours=3)),dict(units_code='262656'),dict(value_decoded='{"number":"999"}')])
def test_invalid_values(overrides):
    assert not evaluate_pump_observation(record('infusion_rate','3',**overrides),**CONTEXT).eligible


def test_missing_equipment():
    result=aggregate(record('infusion_rate','3',equipment_resolution_status='missing'))
    assert result['groups']==[] and len(result['unresolved'])==1


def test_ambiguous_rate():
    g=aggregate(record('infusion_rate','3'),record('infusion_rate','5'))['groups'][0]
    assert g['measurements']['infusion_rate'].status=='ambiguous'
    assert g['values']['infusion_rate'] is None


def test_wrong_message():
    with pytest.raises(ValueError):
        aggregate_pump_group([],**dict(CONTEXT,message_type='ORU^R01^ORU_R01'))


def test_wrong_coded_value():
    g=aggregate(record('pump_status','99999^UNKNOWN^99MNDRY'))['groups'][0]
    assert g['measurements']['pump_status'].status=='invalid'


def test_negative_rate():
    assert not evaluate_pump_observation(record('infusion_rate','-1'),**CONTEXT).eligible


def test_nonfinite_serialization():
    assert not evaluate_pump_observation(record('infusion_rate','1'+'0'*400),**CONTEXT).eligible
