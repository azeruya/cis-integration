"""Read-only bounded snapshots; message association is not device verification."""
from datetime import datetime, timezone
from app.observations.waveform_aggregation import aggregate_waveform_group
from app.observations.value_interpreter import DEFAULT_DELIMITERS
from app.services.observation_service import (
    serialize_identifier, serialize_location, get_latest_observation, get_historical_observations,
)
from app.observations.retrieval_utils import ObservationQueryValidationError


def aggregate_waveform_record(group, *, as_of=None):
    alarm_id = serialize_identifier(group.get('associated_alarm_group_id'))
    if not alarm_id or group.get('alarm_context_valid') is not True:
        result = dict(record_status='unavailable', reason='unverified_alarm_context', waveforms=[])
    else:
        result = aggregate_waveform_group(group['observations'], message_type=group['message_type'],
            service_identifier=group['service_identifier'], service_coding_system=group['service_coding_system'],
            start_at=group['group_observed_at'], end_at=group['group_observation_end_at'],
            admitted_at=group['admitted_at'], discharged_at=group['discharged_at'],
            as_of=as_of if as_of is not None else datetime.now(timezone.utc),
            delimiters=DEFAULT_DELIMITERS if group.get('msh_prefix') == 'MSH|^~\\&|' else None)
    return dict(observation_group_id=serialize_identifier(group['observation_group_id']),
        visit_number=group['visit_number'], observed_at=group['group_observed_at'],
        recording_end_at=group['group_observation_end_at'], received_at=group['message_received_at'],
        message_type=group['message_type'], record_semantics='bounded_snapshot',
        associated_alarm_group_id=alarm_id,
        alarm_association='same_message_encounter' if alarm_id else 'unresolved',
        location=serialize_location(group['location']),
        location_status='resolved' if group['location'] is not None else 'unresolved', **result)


async def get_latest_waveforms(**scope):
    return await get_latest_observation(category='waveforms', **scope)


async def get_historical_waveforms(**scope):
    if type(scope.get('limit')) is not int or not 1 <= scope['limit'] <= 10:
        raise ObservationQueryValidationError('Waveform history limit must be 1 to 10')
    return await get_historical_observations(category='waveforms', **scope)
