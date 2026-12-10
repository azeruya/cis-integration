
from dataclasses import dataclass
from typing import Optional, Tuple

from app.integration.obr_classifier import (
    is_parameter_block,
)

from app.mapping.hemodynamic_parameter_registry import (
    HEMODYNAMIC_PARAMETER_DEFINITIONS,
    resolve_hemodynamic_parameter,
)

from app.mapping.observation_source_mapper import (
    resolve_record_source,
)

from app.observations.clinical_eligibility import (
    validate_equipment_context,
)

from app.observations.clinical_aggregation import (
    ClinicalCandidate,
    aggregate_clinical_parameter,
)

from app.observations.hemodynamic_eligibility import (
    evaluate_hemodynamic_observation,
)


# =========================================================
# Hemodynamic observation codes
# =========================================================

HEMODYNAMIC_CODES = frozenset(

    (
        definition.coding_system,
        definition.observation_code,
    )

    for definition in
    HEMODYNAMIC_PARAMETER_DEFINITIONS
)


# =========================================================
# Group identity
# =========================================================

@dataclass(frozen=True)
class HemodynamicGroupIdentity:

    equipment_identifier_type: str

    equipment_instance_id: str

    equipment_namespace: Optional[str]

    equipment_device_type_hint: Optional[str]

    measurement_source: str

    channel_path: str


# =========================================================
# Unresolved observations
# =========================================================

@dataclass(frozen=True)
class UnresolvedHemodynamicObservation:

    record: dict

    reason: str


# =========================================================
# Determine equipment and channel grouping
# =========================================================

def build_group_identity(record, source):

    equipment_error = (
        validate_equipment_context(record)
    )

    if equipment_error is not None:

        return None

    identifier_type = record[
        "equipment_identifier_type"
    ]

    namespace = None

    device_type = None

    equipment_id = record[
        "equipment_instance_id"
    ]

    if identifier_type == "EUI-64":

        equipment_id = equipment_id.upper()

    elif identifier_type == "DNS":

        namespace = record.get(
            "equipment_namespace"
        )

        device_type = record.get(
            "equipment_device_type_hint"
        )

    return HemodynamicGroupIdentity(

        equipment_identifier_type=(
            identifier_type
        ),

        equipment_instance_id=equipment_id,

        equipment_namespace=namespace,

        equipment_device_type_hint=device_type,

        measurement_source=source.source,

        channel_path=source.channel_path,
    )


# =========================================================
# Determine supported fields for one source
# =========================================================

def get_source_fields(
    measurement_source,
) -> Tuple[str, ...]:

    return tuple(

        definition.field_name

        for definition in
        HEMODYNAMIC_PARAMETER_DEFINITIONS

        if measurement_source in
        definition.accepted_sources
    )


# =========================================================
# Aggregate one equipment/source group
# =========================================================

def aggregate_hemodynamic_source(
    identity,
    candidates,
):

    fields = get_source_fields(
        identity.measurement_source
    )

    measurements = {

        field: aggregate_clinical_parameter(

            field,

            candidates.get(field, []),
        )

        for field in fields
    }

    summary = {

        "supported_parameters": len(fields),

        "available_parameters": 0,

        "missing_parameters": 0,

        "invalid_parameters": 0,

        "ambiguous_parameters": 0,
    }

    for measurement in measurements.values():

        summary[
            f"{measurement.status}_parameters"
        ] += 1

    available = summary[
        "available_parameters"
    ]

    if available == len(fields):

        record_status = "complete"

    elif available > 0:

        record_status = "partial"

    else:

        record_status = "unavailable"

    return {

        "identity": identity,

        "record_status": record_status,

        "values": {

            field: measurement.value

            for field, measurement
            in measurements.items()
        },

        "measurements": measurements,

        "summary": summary,
    }


# =========================================================
# Aggregate one OBR observation group
# =========================================================

def aggregate_hemodynamic_group(
    observations,
    *,
    service_identifier,
    service_coding_system,
    admitted_at,
    discharged_at=None,
    as_of,
):

    """
    Aggregate hemodynamic observations from
    exactly one OBR observation group.

    Patient and encounter matching must have
    been established by the caller.

    Never combine observations from different
    equipment identities or measurement sources.
    """

    if not is_parameter_block(

        service_identifier,

        service_coding_system,
    ):

        raise ValueError(
            "Ineligible observation group"
        )

    grouped_candidates = {}

    unresolved = []

    recognized_count = 0

    for record in observations:

        coding_system = record.get(
            "coding_system"
        )

        observation_code = record.get(
            "observation_code"
        )

        if not all(

            isinstance(value, str)

            for value in (
                coding_system,
                observation_code,
            )
        ):

            continue

        code_key = (
            coding_system,
            observation_code,
        )

        if code_key not in HEMODYNAMIC_CODES:

            continue

        recognized_count += 1

        source = resolve_record_source(
            record
        )

        if source is None:

            unresolved.append(

                UnresolvedHemodynamicObservation(

                    record=record,

                    reason=(
                        "unresolved_measurement_source"
                    ),
                )
            )

            continue

        definition = resolve_hemodynamic_parameter(

            coding_system,

            observation_code,

            source.source,
        )

        if definition is None:

            unresolved.append(

                UnresolvedHemodynamicObservation(

                    record=record,

                    reason=(
                        "unsupported_measurement_source"
                    ),
                )
            )

            continue

        identity = build_group_identity(
            record,
            source,
        )

        if identity is None:

            unresolved.append(

                UnresolvedHemodynamicObservation(

                    record=record,

                    reason=(
                        validate_equipment_context(
                            record
                        )
                    ),
                )
            )

            continue

        eligibility = evaluate_hemodynamic_observation(

            record,

            service_identifier=(
                service_identifier
            ),

            service_coding_system=(
                service_coding_system
            ),

            admitted_at=admitted_at,

            discharged_at=discharged_at,

            as_of=as_of,
        )

        source_candidates = (
            grouped_candidates.setdefault(
                identity,
                {},
            )
        )

        field_candidates = (
            source_candidates.setdefault(
                definition.field_name,
                [],
            )
        )

        field_candidates.append(

            ClinicalCandidate(

                record=record,

                eligibility=eligibility,
            )
        )

    # Deterministic ordering without combining
    # independent equipment or pressure channels.

    identities = sorted(

        grouped_candidates,

        key=lambda identity: (

            identity.equipment_identifier_type,

            identity.equipment_instance_id,

            identity.equipment_namespace or "",

            identity.equipment_device_type_hint
            or "",

            identity.channel_path,

            identity.measurement_source,
        ),
    )

    groups = [

        aggregate_hemodynamic_source(

            identity,

            grouped_candidates[identity],
        )

        for identity in identities
    ]

    summary = {

        "recognized_observations": (
            recognized_count
        ),

        "measurement_groups": len(groups),

        "unresolved_observations": len(
            unresolved
        ),

        "supported_parameters": 0,

        "available_parameters": 0,

        "missing_parameters": 0,

        "invalid_parameters": 0,

        "ambiguous_parameters": 0,
    }

    for group in groups:

        for key in (

            "supported_parameters",

            "available_parameters",

            "missing_parameters",

            "invalid_parameters",

            "ambiguous_parameters",
        ):

            summary[key] += group["summary"][key]

    available = summary[
        "available_parameters"
    ]

    supported = summary[
        "supported_parameters"
    ]

    if available == 0:

        record_status = "unavailable"

    elif (
        available == supported

        and not unresolved
    ):

        record_status = "complete"

    else:

        record_status = "partial"

    return {

        "record_status": record_status,

        "groups": groups,

        "unresolved": unresolved,

        "summary": summary,
    }
