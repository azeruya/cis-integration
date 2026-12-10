"""Read-only retrieval of reported R42 events, never inferred pump state."""
from dataclasses import asdict
from datetime import datetime, timezone

from app.mapping.pump_parameter_registry import PUMP_PARAMETER_DEFINITIONS
from app.observations.pump_aggregation import aggregate_pump_group
from app.services.observation_service import (
    serialize_identifier, serialize_location,
    get_latest_observation, get_historical_observations,
)


def measurement_metadata(role, field, measurement):
    definition = next(d for d in PUMP_PARAMETER_DEFINITIONS
                      if field == d.field_name and role in d.roles)
    selected = measurement.selected
    if selected is not None:
        definition = selected.eligibility.mapped.definition
    result = dict(status=measurement.status, unit=definition.unit,
                  measurement_source=role, observation_code=definition.observation_code,
                  coding_system=definition.coding_system, candidate_count=measurement.candidate_count,
                  observation_id=None, observed_at=None, equipment_instance_id=None,
                  sub_id=None, resolved_admission_location_id=None, abnormal_flags=None,
                  result_status=None, confirmed_by_user=None)
    if selected is not None:
        record = selected.record
        result.update(observation_id=record['observation_id'], observed_at=record['observed_at'],
                      equipment_instance_id=record['equipment_instance_id'], sub_id=record['sub_id'],
                      resolved_admission_location_id=serialize_identifier(record.get('resolved_admission_location_id')),
                      abnormal_flags=record.get('abnormal_flags'), result_status=record['result_status'],
                      confirmed_by_user=selected.eligibility.confirmed_by_user)
    return result


def aggregate_infusion_record(group, *, as_of=None):
    result = aggregate_pump_group(group['observations'], message_type=group['message_type'],
        service_identifier=group['service_identifier'], service_coding_system=group['service_coding_system'],
        admitted_at=group['admitted_at'], discharged_at=group['discharged_at'],
        as_of=as_of if as_of is not None else datetime.now(timezone.utc))
    groups = [dict(identity=asdict(item['identity']), record_status=item['record_status'],
                   values=item['values'], summary=item['summary'],
                   measurements={field: measurement_metadata(item['identity'].channel_role, field, m)
                                 for field, m in item['measurements'].items()})
              for item in result['groups']]
    unresolved = [dict(observation_id=item.record['observation_id'], observation_code=item.record['observation_code'],
                       coding_system=item.record['coding_system'], sub_id=item.record.get('sub_id'), reason=item.reason)
                  for item in result['unresolved']]
    return dict(observation_group_id=serialize_identifier(group['observation_group_id']), visit_number=group['visit_number'],
                observed_at=group['group_observed_at'], received_at=group['message_received_at'],
                message_type=group['message_type'], record_semantics='reported_event', record_status=result['record_status'],
                location=serialize_location(group['location']), location_status='resolved' if group['location'] is not None else 'unresolved',
                groups=groups, unresolved=unresolved, summary=result['summary'])


async def get_latest_infusions(**scope):
    return await get_latest_observation(category='infusions', **scope)


async def get_historical_infusions(**scope):
    return await get_historical_observations(category='infusions', **scope)
