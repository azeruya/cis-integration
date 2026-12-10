from dataclasses import asdict
from datetime import datetime, timezone

from app.mapping.hemodynamic_parameter_registry import HEMODYNAMIC_PARAMETER_DEFINITIONS
from app.observations.hemodynamic_aggregation import aggregate_hemodynamic_group
from app.services.observation_service import (
    build_strict_measurement_metadata,
    serialize_identifier,
    serialize_location,
    get_latest_observation,
    get_historical_observations,
)

DEFINITIONS = {d.field_name: d for d in HEMODYNAMIC_PARAMETER_DEFINITIONS}


def aggregate_hemodynamic_record(group, *, as_of=None):
    """Serialize one matched OBR; never mix channels or observation groups."""
    if as_of is None:
        as_of = datetime.now(timezone.utc)
    result = aggregate_hemodynamic_group(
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
            # The group source is known even if a particular field is missing.
            entry["measurement_source"] = item["identity"].measurement_source
            metadata[field] = entry
        groups.append({
            "identity": asdict(item["identity"]),
            "record_status": item["record_status"],
            "values": item["values"],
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


async def get_latest_hemodynamics(**scope):
    return await get_latest_observation(category="hemodynamics", **scope)


async def get_historical_hemodynamics(**scope):
    return await get_historical_observations(category="hemodynamics", **scope)
