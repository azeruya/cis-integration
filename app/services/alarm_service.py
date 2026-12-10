"""Read-only reported alarm events, not a real-time alarm notification service."""
from datetime import datetime, timezone
from app.observations.alarm_aggregation import aggregate_alarm_event, STANDARD_DELIMITERS
from app.services.observation_service import (
    serialize_identifier, serialize_location, get_latest_observation, get_historical_observations,
)


def aggregate_alarm_record(group, *, as_of=None):
    # Only the first nine original MSH characters are selected, not the raw payload.
    delimiters = STANDARD_DELIMITERS if group.get('msh_prefix') == 'MSH|^~\\&|' else None
    result = aggregate_alarm_event(group['observations'], message_type=group['message_type'],
        service_identifier=group['service_identifier'], service_coding_system=group['service_coding_system'],
        admitted_at=group['admitted_at'], discharged_at=group['discharged_at'],
        as_of=as_of if as_of is not None else datetime.now(timezone.utc), delimiters=delimiters,
        obr_filler_order_raw=group.get('obr_filler_order_raw'), obr_parent_raw=group.get('obr_parent_raw'))
    return dict(observation_group_id=serialize_identifier(group['observation_group_id']),
        visit_number=group['visit_number'], observed_at=group['group_observed_at'],
        received_at=group['message_received_at'], message_type=group['message_type'],
        record_semantics='reported_event', location=serialize_location(group['location']),
        location_status='resolved' if group['location'] is not None else 'unresolved', **result)


async def get_latest_alarms(**scope):
    return await get_latest_observation(category='alarms', **scope)


async def get_historical_alarms(**scope):
    return await get_historical_observations(category='alarms', **scope)
