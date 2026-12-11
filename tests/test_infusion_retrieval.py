import asyncio
from unittest.mock import AsyncMock

import pytest
from app.api.schemas.infusions import InfusionRecord
from app.services.infusion_service import aggregate_infusion_record
from app.repositories.observation_repository import find_latest_observation_group
from app.mapping.pump_parameter_registry import PUMP_CODES
from app.integration.obr_classifier import SUPPORTED_RESULT_MESSAGE_TYPES
from tests.test_pump_aggregation import record, NOW, CONTEXT


def make_record(*observations):
    return aggregate_infusion_record(dict(
        observations=observations, message_type=CONTEXT['message_type'],
        service_identifier=CONTEXT['service_identifier'], service_coding_system=CONTEXT['service_coding_system'],
        admitted_at=CONTEXT['admitted_at'], discharged_at=None, observation_group_id='test-group',
        visit_number='SYNTHETIC', group_observed_at=NOW, message_received_at=NOW, location=None,
    ), as_of=NOW)


def test_mixed_types_and_provenance():
    data = make_record(record('drug_name','Synthetic Drug'),record('infusion_rate','3'),
                       record('actual_dose_rate','0.05'),record('pump_status','60067^MNDRY_INFUSION_STATUS_RUNNING^99MNDRY'),
                       record('device_id','00123'))
    result = InfusionRecord.model_validate(data).model_dump(mode='json')
    assert result['record_semantics'] == 'reported_event'
    group = result['groups'][0]
    assert group['values']['drug_name'] == 'Synthetic Drug'
    assert group['values']['device_id'] == '00123'
    assert group['values']['infusion_rate'] == 3.0
    assert group['values']['actual_dose_rate'] == 0.05
    assert group['values']['pump_status']['label'] == 'Running'
    assert group['measurements']['actual_dose_rate']['unit'] == 'mcg/kg/min'
    assert group['measurements']['actual_dose_rate']['result_status'] == 'R'
    assert group['measurements']['actual_dose_rate']['confirmed_by_user'] is False


def test_counter_scope():
    result = InfusionRecord.model_validate(make_record(record('total_delivered_volume','1.25'),
        record('total_delivered_volume','0.05',path='4.3.5',role='clinician_dose'))).model_dump(mode='json')
    assert [g['values']['total_delivered_volume'] for g in result['groups']] == [1.25,0.05]


def test_unresolved_legacy():
    result = InfusionRecord.model_validate(make_record(record('infusion_rate','3',path='1.37.1',role='legacy_delivery')))
    assert result.groups == [] and len(result.unresolved) == 1


def test_reject_value_status_mismatch():
    data = make_record(record('infusion_rate','3'))
    data['groups'][0]['values']['infusion_rate'] = None
    with pytest.raises(ValueError):
        InfusionRecord.model_validate(data)


@pytest.mark.parametrize('category',['monitor','hemodynamics','ventilator','infusions'])
def test_repository_category_filter(category):
    connection = AsyncMock()
    connection.fetch.return_value = []
    result = asyncio.run(find_latest_observation_group(connection,source_system='SIMRS',facility_code='TEST',
        visit_number='SYNTHETIC',sender_application='Mindray',sender_facility='TEST',category=category))
    assert result is None
    args = connection.fetch.call_args.args
    if category == 'infusions':
        assert args[4] == ['ORU^R42^ORU_R01']
        assert set(zip(args[7],args[8])) == PUMP_CODES
        assert list(zip(args[13],args[14])) == [('100000','99MNDRY')]
        assert PUMP_CODES <= set(zip(args[15],args[16]))
    else:
        assert args[4] == list(SUPPORTED_RESULT_MESSAGE_TYPES)
        assert '100000' not in args[13]
