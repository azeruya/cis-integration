
from dataclasses import dataclass
from typing import Optional

from app.integration.obr_classifier import (
    is_parameter_block,
)

from app.mapping.observation_source_mapper import (
    resolve_record_source,
)

from app.mapping.ventilator_parameter_registry import (
    VENTILATOR_PARAMETER_DEFINITIONS,
    VENTILATOR_FIELDS,
    VENTILATOR_MEASURED_FIELDS,
    VENTILATOR_SETTING_FIELDS,
    resolve_ventilator_parameter,
)

from app.observations.clinical_aggregation import (
    ClinicalCandidate,
    aggregate_clinical_parameter,
)

from app.observations.clinical_eligibility import (
    validate_equipment_context,
)

from app.observations.ventilator_eligibility import (
    evaluate_ventilator_observation,
)


# =========================================================
# Recognized observation identities
# =========================================================

VENTILATOR_CODES = frozenset(

    {
        (
            definition.coding_system,
            definition.observation_code,
        )

        for definition in
        VENTILATOR_PARAMETER_DEFINITIONS
    }

    | {("MDC", "184352")}
)


# =========================================================
# Equipment-specific module identity
# =========================================================

@dataclass(frozen=True)
class VentilatorGroupIdentity:

    equipment_identifier_type: str

    equipment_instance_id: str

    equipment_namespace: Optional[str]

    equipment_device_type_hint: Optional[str]

    module_path: str


@dataclass(frozen=True)
class UnresolvedVentilatorObservation:

    record: dict

    reason: str


# =========================================================
# Resolve output field
# =========================================================

def resolve_ventilator_field(record, source):

    if (

        record.get("coding_system") == "MDC"

        and record.get("observation_code") == "184352"

        and source.source == "VENTILATOR_MODE"
    ):

        return "ventilation_mode"

    definition = resolve_ventilator_parameter(

        record.get("coding_system"),

        record.get("observation_code"),

        source.source,
    )

    if definition is None:

        return None

    return definition.field_name


# =========================================================
# Grouping identity
# =========================================================

def build_ventilator_identity(record, source):

    if validate_equipment_context(record) is not None:

        return None

    if source.channel_path not in (

        "1.13.1",

        "1.13.3",
    ):

        return None

    identifier_type = record[
        "equipment_identifier_type"
    ]

    equipment_id = record[
        "equipment_instance_id"
    ]

    namespace = None

    device_type = None

    if identifier_type == "EUI-64":

        equipment_id = equipment_id.upper()

    elif identifier_type == "DNS":

        namespace = record.get(
            "equipment_namespace"
        )

        device_type = record.get(
            "equipment_device_type_hint"
        )

    return VentilatorGroupIdentity(

        equipment_identifier_type=identifier_type,

        equipment_instance_id=equipment_id,

        equipment_namespace=namespace,

        equipment_device_type_hint=device_type,

        module_path="1.13",
    )


# =========================================================
# Summary helper
# =========================================================

def summarize_measurements(measurements):

    summary = {
        "supported_parameters": len(measurements),
        "available_parameters": 0,
        "missing_parameters": 0,
        "invalid_parameters": 0,
        "ambiguous_parameters": 0,
    }

    for measurement in measurements.values():

        summary[
            f"{measurement.status}_parameters"
        ] += 1

    return summary


def get_record_status(summary, unresolved=False):

    available = summary["available_parameters"]

    supported = summary["supported_parameters"]

    if available == 0:

        return "unavailable"

    if available == supported and not unresolved:

        return "complete"

    return "partial"


# =========================================================
# Aggregate one ventilator module
# =========================================================

def aggregate_ventilator_device(
    identity,
    candidates,
):

    measurements = {

        field: aggregate_clinical_parameter(

            field,

            candidates.get(field, []),
        )

        for field in VENTILATOR_FIELDS
    }

    values = {

        field: measurement.value

        for field, measurement
        in measurements.items()
    }

    summary = summarize_measurements(
        measurements
    )

    return {

        "identity": identity,

        "record_status": get_record_status(
            summary
        ),

        "ventilation_mode": values[
            "ventilation_mode"
        ],

        "measured": {

            field: values[field]

            for field in
            VENTILATOR_MEASURED_FIELDS
        },

        "settings": {

            field: values[field]

            for field in
            VENTILATOR_SETTING_FIELDS
        },

        "measurements": measurements,

        "summary": summary,
    }


# =========================================================
# Aggregate one OBR
# =========================================================

def aggregate_ventilator_group(
    observations,
    *,
    service_identifier,
    service_coding_system,
    admitted_at,
    discharged_at=None,
    as_of,
):

    if not is_parameter_block(

        service_identifier,

        service_coding_system,
    ):

        raise ValueError(
            "Ineligible observation group"
        )

    context = {

        "service_identifier": service_identifier,

        "service_coding_system": service_coding_system,

        "admitted_at": admitted_at,

        "discharged_at": discharged_at,

        "as_of": as_of,
    }

    grouped_candidates = {}

    unresolved = []

    recognized_count = 0

    for record in observations:

        coding_system = record.get("coding_system")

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

        if (

            coding_system,

            observation_code,

        ) not in VENTILATOR_CODES:

            continue

        recognized_count += 1

        source = resolve_record_source(record)

        if source is None:

            unresolved.append(

                UnresolvedVentilatorObservation(
                    record=record,
                    reason="unresolved_measurement_source",
                )
            )

            continue

        field = resolve_ventilator_field(
            record,
            source,
        )

        if field is None:

            unresolved.append(

                UnresolvedVentilatorObservation(
                    record=record,
                    reason="unsupported_measurement_source",
                )
            )

            continue

        equipment_error = (
            validate_equipment_context(record)
        )

        if equipment_error is not None:

            unresolved.append(

                UnresolvedVentilatorObservation(
                    record=record,
                    reason=equipment_error,
                )
            )

            continue

        identity = build_ventilator_identity(
            record,
            source,
        )

        if identity is None:

            unresolved.append(

                UnresolvedVentilatorObservation(
                    record=record,
                    reason="unresolved_ventilator_module",
                )
            )

            continue

        eligibility = (
            evaluate_ventilator_observation(

                record,

                **context,
            )
        )

        candidates = grouped_candidates.setdefault(
            identity,
            {},
        )

        candidates.setdefault(field, []).append(

            ClinicalCandidate(
                record=record,
                eligibility=eligibility,
            )
        )

    identities = sorted(

        grouped_candidates,

        key=lambda identity: (

            identity.equipment_identifier_type,

            identity.equipment_instance_id,

            identity.equipment_namespace or "",

            identity.equipment_device_type_hint or "",

            identity.module_path,
        ),
    )

    groups = [

        aggregate_ventilator_device(

            identity,

            grouped_candidates[identity],
        )

        for identity in identities
    ]

    summary = {

        "recognized_observations": recognized_count,

        "measurement_groups": len(groups),

        "unresolved_observations": len(unresolved),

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

    return {

        "record_status": get_record_status(

            summary,

            unresolved=bool(unresolved),
        ),

        "groups": groups,

        "unresolved": unresolved,

        "summary": summary,
    }
