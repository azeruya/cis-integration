import math

from dataclasses import dataclass
from datetime import datetime
from typing import Optional

from app.integration.obr_classifier import (
    is_parameter_block,
)

from app.mapping.clinical_parameter_mapper import (
    MappedClinicalNumericValue,
    map_clinical_numeric_value,
)

from app.integration.equipment_resolver import (
    parse_containment_path,
    parse_equipment_identity,
)


# =========================================================
# Clinical eligibility policy
# Reference: Mindray eGateway HL7 Manual v35.0
# Sections 4.3.1.1.1.6.2.8–12
# =========================================================

VALID_RESULT_STATUSES = frozenset({
    "F",
    "R",
})

VALID_EQUIPMENT_STATUSES = frozenset({
    "explicit",
    "inherited",
})


# =========================================================
# Eligibility result
# =========================================================

@dataclass(frozen=True)
class ClinicalEligibilityResult:

    eligible: bool

    reason: Optional[str] = None

    mapped: Optional[
        MappedClinicalNumericValue
    ] = None

    confirmed_by_user: Optional[bool] = None


def reject(reason):

    return ClinicalEligibilityResult(
        eligible=False,
        reason=reason,
    )


# =========================================================
# Timestamp validation
# =========================================================

def is_aware_datetime(value):

    return (
        isinstance(value, datetime)

        and value.tzinfo is not None

        and value.utcoffset() is not None
    )


def validate_observation_time(
    observed_at,
    admitted_at,
    discharged_at=None,
    *,
    as_of,
):

    if not is_aware_datetime(admitted_at):

        return "invalid_admission_timestamp"

    if not is_aware_datetime(as_of):

        return "invalid_reference_timestamp"

    if discharged_at is not None:

        if not is_aware_datetime(
            discharged_at
        ):

            return "invalid_discharge_timestamp"

        if discharged_at <= admitted_at:

            return "invalid_admission_interval"

    if not is_aware_datetime(observed_at):

        return "invalid_observation_timestamp"

    if observed_at < admitted_at:

        return "observation_before_admission"

    # Admission interval: [admitted_at, discharged_at)

    if (
        discharged_at is not None

        and observed_at >= discharged_at
    ):

        return "observation_after_discharge"

    if observed_at > as_of:

        return "observation_in_future"

    return None


# =========================================================
# Abnormal flag validation
# =========================================================

def validate_abnormal_flags(flags):

    # Blank is the documented ordinary valid state.

    if flags is None or flags == "":

        return None

    if not isinstance(flags, str):

        return "invalid_abnormal_flags"

    normalized = {
        value.strip().upper()

        for value in flags.split("~")
    }

    if "DEMO" in normalized:

        return "demonstration_data"

    if "INV" in normalized:

        return "invalid_observation_flag"

    # Conservative initial policy:
    # Unrecognized non-empty flags require review.

    return "unsupported_abnormal_flags"


# =========================================================
# Equipment context validation
# =========================================================

def validate_equipment_context(record):

    status = record.get(
        "equipment_resolution_status"
    )

    if status not in (
        VALID_EQUIPMENT_STATUSES
    ):

        return "unresolved_equipment"

    equipment_id = record.get(
        "equipment_instance_id"
    )

    if not isinstance(equipment_id, str):

        return "missing_equipment_identifier"

    if not equipment_id:

        return "missing_equipment_identifier"

    identifier_type = record.get(
        "equipment_identifier_type"
    )

    namespace = record.get(
        "equipment_namespace"
    )

    device_hint = record.get(
        "equipment_device_type_hint"
    )

    if identifier_type == "EUI-64":

        if namespace is not None:

            return "invalid_equipment_identity"

        components = {
            "identifier": equipment_id,
            "identifier_value": equipment_id,
            "identifier_type": identifier_type,
            "assigning_authority": device_hint,
        }

    elif identifier_type == "DNS":

        components = {
            "identifier": equipment_id,
            "identifier_value": namespace,
            "identifier_type": identifier_type,
            "assigning_authority": device_hint,
        }

    else:

        return "invalid_equipment_identity"

    identity = parse_equipment_identity(
        components
    )

    if identity is None:

        return "invalid_equipment_identity"

    containment = parse_containment_path(
        record.get("sub_id")
    )

    if containment is None:

        return "invalid_containment"

    # Check that persisted containment metadata
    # agrees with the original OBX-4 path.

    component_fields = {
        "containment_system_id": "system_id",

        "containment_virtual_device_id":
            "virtual_device_id",

        "containment_channel_id": "channel_id",

        "containment_metric_id": "metric_id",

        "containment_extension_id":
            "extension_id",
    }

    for database_field, component in (
        component_fields.items()
    ):

        if record.get(database_field) != (
            containment[component]
        ):

            return "inconsistent_containment"

    return None


# =========================================================
# Public API numerical representation safety
# =========================================================

def is_json_numeric_safe(value):

    try:

        numeric = float(value)

    except (
        OverflowError,
        ValueError,
        TypeError,
    ):

        return False

    if not math.isfinite(numeric):

        return False

    # A non-zero Decimal must not silently
    # become zero through floating-point underflow.

    if numeric == 0.0 and value != 0:

        return False

    return True

# =========================================================
# Main clinical eligibility evaluation
# =========================================================

def evaluate_clinical_observation(
    record,
    *,
    service_identifier,
    service_coding_system,
    admitted_at,
    discharged_at=None,
    as_of,
    parameter_resolver=None,
    value_mapper=None,
):

    """
    Evaluate an individual numeric observation.

    The caller must already establish a valid
    patient and encounter association.

    This function does not independently establish
    a physical device-to-patient relationship.
    """

    if not is_parameter_block(
        service_identifier,
        service_coding_system,
    ):

        return reject(
            "ineligible_obr_block"
        )

    result_status = record.get(
        "result_status"
    )

    if result_status not in (
        VALID_RESULT_STATUSES
    ):

        return reject(
            "invalid_result_status"
        )

    flags_error = validate_abnormal_flags(
        record.get("abnormal_flags")
    )

    if flags_error is not None:

        return reject(flags_error)

    timestamp_error = validate_observation_time(
        record.get("observed_at"),

        admitted_at,

        discharged_at,

        as_of=as_of,
    )

    if timestamp_error is not None:

        return reject(timestamp_error)

    equipment_error = (
        validate_equipment_context(record)
    )

    if equipment_error is not None:

        return reject(equipment_error)

    if record.get(
        "value_decode_status"
    ) != "decoded":

        return reject(
            "value_not_decoded"
        )

    if value_mapper is not None:

        mapped = value_mapper(record)

    elif parameter_resolver is None:

        mapped = map_clinical_numeric_value(record)

    else:

        mapped = map_clinical_numeric_value(
            record,
            parameter_resolver=parameter_resolver,
        )

    if mapped is None:

        return reject(
            "clinical_mapping_failed"
        )

    if value_mapper is None:

        if not is_json_numeric_safe(
            mapped.value
        ):

            return reject(
                "numeric_serialization_unsafe"
            )

    return ClinicalEligibilityResult(
        eligible=True,

        mapped=mapped,

        confirmed_by_user=(
            result_status == "F"
        ),
    )
