import asyncio
from unittest.mock import AsyncMock
import pytest
from app.api.schemas.alarms import AlarmRecord
from app.services.alarm_service import aggregate_alarm_record
from app.repositories.observation_repository import find_latest_observation_group
from tests.test_alarm_aggregation import make_facets
from tests.test_clinical_eligibility import ADMITTED_AT, OBSERVED_AT, DISCHARGED_AT, AS_OF


def make_record(**overrides):
    group = dict(observations=make_facets(), message_type='ORU^R40^ORU_R40',
        service_identifier='196616', service_coding_system='MDC', admitted_at=ADMITTED_AT,
        discharged_at=DISCHARGED_AT, observation_group_id='test-group', visit_number='SYNTHETIC',
        group_observed_at=OBSERVED_AT, message_received_at=OBSERVED_AT, location=None,
        msh_prefix='MSH|^~\\&|', obr_parent_raw='^123&Gateway')
    group.update(overrides)
    return aggregate_alarm_record(group, as_of=AS_OF)


def test_serialization():
    result = AlarmRecord.model_validate(make_record()).model_dump(mode='json')
    assert result['record_semantics'] == 'reported_event'
    assert result['event']['source']['value'] == 88
    assert result['event']['source']['reference_range_raw'] == '90-100'
    assert result['event']['obr_parent_raw'] == '^123&Gateway'
    assert result['event']['facets']['3']['observed_at'] is None


def test_unknown_delimiters():
    result = AlarmRecord.model_validate(make_record(msh_prefix='MSH!^~\\&!'))
    assert result.event is None and result.reason == 'unsupported_alarm_delimiters'


def test_invalid_event_preserved_as_unavailable():
    result = AlarmRecord.model_validate(make_record(observations=make_facets()[:-1]))
    assert result.event is None and result.reason == 'missing_required_facet'


def test_schema_rejects_status_mismatch():
    result = make_record()
    result['record_status'] = 'unavailable'
    with pytest.raises(ValueError):
        AlarmRecord.model_validate(result)


@pytest.mark.parametrize('category',['monitor','hemodynamics','ventilator','infusions','alarms'])
def test_repository_isolation(category):
    conn = AsyncMock()
    conn.fetch.return_value = []
    asyncio.run(find_latest_observation_group(conn, source_system='SIMRS',facility_code='TEST',
        visit_number='SYNTHETIC',sender_application='Mindray',sender_facility='TEST',category=category))
    args = conn.fetch.call_args.args
    if category == 'alarms':
        assert args[4] == ['ORU^R40^ORU_R40']
        assert list(zip(args[13],args[14])) == [('196616','MDC')]
        assert 'split_part(temporal_obx.raw_obx_segment' in args[0]
        assert 'left(im.raw_message, 9)' in args[0]
    else:
        assert 'ORU^R40^ORU_R40' not in args[4]
        assert 'split_part(temporal_obx.raw_obx_segment' not in args[0]
