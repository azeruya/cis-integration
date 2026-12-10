from dataclasses import asdict
from types import SimpleNamespace
from datetime import datetime, timezone

from app.mapping.ventilator_parameter_registry import VENTILATOR_PARAMETER_DEFINITIONS
from app.mapping.ventilation_mode_registry import (
    VENTILATION_MODE_OBSERVATION_CODE, VENTILATION_MODE_OBSERVATION_SYSTEM,
    VENTILATION_MODE_SOURCE, VENTILATION_MODE_UNIT,
)
from app.observations.ventilator_aggregation import aggregate_ventilator_group
from app.services.observation_service import (
    build_strict_measurement_metadata,
    serialize_identifier,
    serialize_location,
    get_latest_observation,
    get_historical_observations,
)

DEFINITIONS = {d.field_name: d for d in VENTILATOR_PARAMETER_DEFINITIONS}


# Metadata adapter only: mode does not enter the numeric mapper.
DEFINITIONS["ventilation_mode"] = SimpleNamespace(
    target_unit=VENTILATION_MODE_UNIT,
    accepted_sources=(VENTILATION_MODE_SOURCE,),
    observation_code=VENTILATION_MODE_OBSERVATION_CODE,
    coding_system=VENTILATION_MODE_OBSERVATION_SYSTEM,
)


def aggregate_ventilator_record(group, *, as_of=None):
    """Serialize one matched OBR; never mix channels or observation groups."""
    if as_of is None:
        as_of = datetime.now(timezone.utc)
    result = aggregate_ventilator_group(
        group["observations"],
        service_identifier=group["service_identifier"],
        service_coding_system=group["service_coding_system"],
        admitted_at=group["admitted_at"],
        discharged_at=group["discharged_at"],
        as_of=as_of,
    )
    groups = []
    for item in result["groups"]:
        metadata = {}
        for field, measurement in item["measurements"].items():
            entry = build_strict_measurement_metadata(DEFINITIONS[field], measurement)
            metadata[field] = entry
        groups.append({
            "identity": asdict(item["identity"]),
            "record_status": item["record_status"],
            "ventilation_mode": item["ventilation_mode"],
            "measured": item["measured"],
            "settings": item["settings"],
            "measurements": metadata,
            "summary": item["summary"],
        })
    # Never expose raw HL7, raw decoded values or patient identifiers here.
    unresolved = [
        {
            "observation_id": item.record["observation_id"],
            "observation_code": item.record["observation_code"],
            "coding_system": item.record["coding_system"],
            "sub_id": item.record.get("sub_id"),
            "reason": item.reason,
        }
        for item in result["unresolved"]
    ]
    return {
        "observation_group_id": serialize_identifier(group["observation_group_id"]),
        "visit_number": group["visit_number"],
        "observed_at": group["group_observed_at"],
        "received_at": group["message_received_at"],
        "record_status": result["record_status"],
        "location": serialize_location(group["location"]),
        "location_status": "resolved" if group["location"] is not None else "unresolved",
        "groups": groups,
        "unresolved": unresolved,
        "summary": result["summary"],
    }


async def get_latest_ventilator(**scope):
    return await get_latest_observation(category="ventilator", **scope)


async def get_historical_ventilator(**scope):
    return await get_historical_observations(category="ventilator", **scope)
