import asyncio
from datetime import timedelta
from unittest.mock import AsyncMock

import pytest

from app.api.schemas.waveforms import WaveformRecord
from app.services.waveform_service import aggregate_waveform_record, get_historical_waveforms
from app.observations.retrieval_utils import ObservationQueryValidationError
from app.repositories.observation_repository import find_latest_observation_group
from tests.test_waveform_aggregation import START, END, rows


def make_record(**overrides):
    group = dict(observations=rows(), message_type='ORU^R40^ORU_R40',
        service_identifier='BOUNDED WAVEFORM', service_coding_system='',
        admitted_at=START-timedelta(hours=1), discharged_at=None,
        observation_group_id='waveform-group', visit_number='SYNTHETIC',
        group_observed_at=START, group_observation_end_at=END,
        message_received_at=END, location=None, msh_prefix='MSH|^~\\&|',
        associated_alarm_group_id='alarm-group', alarm_context_valid=True)
    group.update(overrides)
    return aggregate_waveform_record(group, as_of=END)


def test_serialization_preserves_sample_positions():
    result = WaveformRecord.model_validate(make_record()).model_dump(mode='json')
    assert result['record_status'] == 'partial'
    assert result['associated_alarm_group_id'] == 'alarm-group'
    assert result['waveforms'][0]['samples'] == [80, 85, None, 120]
    assert result['waveforms'][0]['raw_samples'][2] == 32767


def test_missing_equipment_never_inherited_from_alarm():
    data = rows()
    data[0]['equipment_resolution_status'] = 'missing'
    result = WaveformRecord.model_validate(make_record(observations=data))
    assert result.associated_alarm_group_id == 'alarm-group'
    assert result.waveforms == []
    assert result.reason == 'unresolved_waveform_equipment'


@pytest.mark.parametrize('changes', [dict(associated_alarm_group_id=None), dict(alarm_context_valid=False)])
def test_unverified_alarm_context(changes):
    result = WaveformRecord.model_validate(make_record(**changes))
    assert result.waveforms == []
    assert result.reason == 'unverified_alarm_context'


def test_unsupported_delimiters():
    result = WaveformRecord.model_validate(make_record(msh_prefix='MSH!^~\\&!'))
    assert result.reason == 'unsupported_waveform_delimiters'


def test_schema_rejects_lost_sample():
    result = make_record()
    result['waveforms'][0]['samples'].pop(2)
    with pytest.raises(ValueError):
        WaveformRecord.model_validate(result)


@pytest.mark.parametrize('limit', [0,11,True])
def test_history_limit(limit):
    with pytest.raises(ObservationQueryValidationError):
        asyncio.run(get_historical_waveforms(limit=limit))


@pytest.mark.parametrize('category',['monitor','hemodynamics','ventilator','infusions','alarms','waveforms'])
def test_repository_category_isolation(category):
    conn = AsyncMock()
    conn.fetch.return_value = []
    asyncio.run(find_latest_observation_group(conn, source_system='SIMRS',facility_code='TEST',
        visit_number='SYNTHETIC',sender_application='Mindray',sender_facility='TEST',category=category))
    args = conn.fetch.call_args.args
    if category == 'waveforms':
        assert args[4] == ['ORU^R40^ORU_R40']
        assert list(zip(args[13],args[14])) == [('BOUNDED WAVEFORM','')]
        assert 'associated_alarm_group_id' in args[0]
        assert 'alarm_context_valid' in args[0]
    else:
        assert 'associated_alarm_group_id' not in args[0]
        assert 'BOUNDED WAVEFORM' not in args[13]
