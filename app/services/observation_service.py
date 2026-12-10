from datetime import datetime, timezone

from app.observations.clinical_aggregation import (
    aggregate_clinical_group,
)

from app.mapping.clinical_parameter_registry import (
    CLINICAL_PARAMETER_DEFINITIONS,
)

from app.mapping.unit_mapper import (
    UNIT_REGISTRY,
)

from app.repositories.observation_repository import (
    find_historical_observation_groups,
)

from app.observations.retrieval_utils import (
    DEFAULT_HISTORY_LIMIT,
    DEFAULT_HOSPITAL_TIMEZONE,
    MAX_HISTORY_OFFSET,
    build_observation_date_range,
    validate_history_pagination,
)

from app.database.connection import get_db_pool

from app.mapping.observation_mapper import (
    OBSERVATION_DEFINITIONS,
    get_observation_definition,
    map_observation,
)

from app.repositories.observation_repository import (
    find_retrieval_admission,
    find_latest_observation_group,
)


# =========================================================
# Exceptions
# =========================================================

class ObservationAdmissionNotFoundError(Exception):
    pass


class ObservationNotFoundError(Exception):
    pass


# =========================================================
# Serialization helpers
# =========================================================

def serialize_identifier(value):

    if value is None:
        return None

    return str(value)


def serialize_location(location):

    if location is None:
        return None

    return {
        "admission_location_id": serialize_identifier(
            location["admission_location_id"]
        ),
        "facility_code": location["facility_code"],
        "department_code": location["department_code"],
        "department_name": location["department_name"],
        "room_code": location["room_code"],
        "room_name": location["room_name"],
        "bed_code": location["bed_code"],
        "bed_name": location["bed_name"],
    }


# =========================================================
# Measurement metadata
# =========================================================

def build_measurement_metadata(
    definition,
    status,
    candidate_count=0,
    mapped=None,
    abnormal_flags=None,
):

    return {
        "status": status,

        "unit": definition.display_unit,

        "measurement_source": (
            definition.measurement_source
        ),

        "observation_code": (
            definition.observation_code
        ),

        "coding_system": (
            definition.coding_system
        ),

        "candidate_count": candidate_count,

        "observation_id": (
            mapped.observation_id
            if mapped is not None
            else None
        ),

        "observed_at": (
            mapped.observed_at
            if mapped is not None
            else None
        ),

        "equipment_instance_id": (
            mapped.equipment_instance_id
            if mapped is not None
            else None
        ),

        "sub_id": (
            mapped.sub_id
            if mapped is not None
            else None
        ),

        "resolved_admission_location_id": (
            mapped.resolved_admission_location_id
            if mapped is not None
            else None
        ),

        "abnormal_flags": (
            abnormal_flags
            if mapped is not None
            else None
        ),

        "result_status": (
            mapped.result_status
            if mapped is not None
            else None
        ),

        "confirmed_by_user": (
            mapped.confirmed_by_user
            if mapped is not None
            else None
        ),
    }


# =========================================================
# Strict clinical measurement metadata
# =========================================================

def build_strict_measurement_metadata(
    definition,
    measurement,
):

    unit = UNIT_REGISTRY[
        definition.target_unit
    ]

    selected = measurement.selected

    # If the field has multiple permitted sources,
    # do not claim that a particular source was used
    # unless a measurement was actually selected.

    default_source = (

        definition.accepted_sources[0]

        if len(definition.accepted_sources) == 1

        else "UNRESOLVED"
    )

    metadata = {

        "status": measurement.status,

        "unit": unit.display_unit,

        "measurement_source": default_source,

        "observation_code": (
            definition.observation_code
        ),

        "coding_system": (
            definition.coding_system
        ),

        "candidate_count": (
            measurement.candidate_count
        ),

        "observation_id": None,

        "observed_at": None,

        "equipment_instance_id": None,

        "sub_id": None,

        "resolved_admission_location_id": None,

        "abnormal_flags": None,

        "result_status": None,

        "confirmed_by_user": None,
    }

    if selected is None:

        return metadata

    record = selected.record

    eligibility = selected.eligibility

    mapped = eligibility.mapped

    metadata.update({

        "measurement_source": (
            mapped.measurement_source
        ),

        "observation_id": (
            record["observation_id"]
        ),

        "observed_at": (
            record["observed_at"]
        ),

        "equipment_instance_id": (
            mapped.equipment_instance_id
        ),

        "sub_id": mapped.sub_id,

        "resolved_admission_location_id": (
            serialize_identifier(
                record.get(
                    "resolved_admission_location_id"
                )
            )
        ),

        "abnormal_flags": (
            record.get("abnormal_flags")
        ),

        "result_status": (
            record["result_status"]
        ),

        "confirmed_by_user": (
            eligibility.confirmed_by_user
        ),
    })

    return metadata

# =========================================================
# Aggregate one observation group
# =========================================================

def aggregate_observation_group(group):
    """
    Convert one repository observation group into a
    structured clinical observation record.

    Never combine measurements from different groups.

    Missing, invalid or ambiguous parameters remain
    null and are explicitly identified in metadata.
    """

    candidates = {

        definition.field_name: []

        for definition in OBSERVATION_DEFINITIONS
    }

    # -----------------------------------------------------
    # 1. Collect recognized measurement candidates
    # -----------------------------------------------------

    for record in group["observations"]:

        definition = get_observation_definition(
            record.get("coding_system"),
            record.get("observation_code"),
        )

        if definition is None:

            continue

        # Structural OBXs are not clinical measurement
        # candidates and must not introduce ambiguity.

        is_structural = (
            record.get("result_status") == "X"
            and not record.get("value_type")
            and not record.get("value_raw")
        )

        if is_structural:

            continue

        candidates[
            definition.field_name
        ].append(record)

    # -----------------------------------------------------
    # 2. Initialize the structured response
    # -----------------------------------------------------

    vital_signs = {}

    units = {}

    measurements = {}

    available_count = 0

    missing_count = 0

    invalid_count = 0

    ambiguous_count = 0

    # -----------------------------------------------------
    # 3. Resolve each supported parameter
    # -----------------------------------------------------

    for definition in OBSERVATION_DEFINITIONS:

        field = definition.field_name

        field_candidates = candidates[field]

        candidate_count = len(
            field_candidates
        )

        vital_signs[field] = None

        units[field] = definition.display_unit

        # No measurement supplied.

        if candidate_count == 0:

            missing_count += 1

            measurements[field] = (
                build_measurement_metadata(
                    definition,
                    status="missing",
                )
            )

            continue

        # Multiple candidates cannot safely be reduced
        # to one measurement without a channel policy.

        if candidate_count > 1:

            ambiguous_count += 1

            measurements[field] = (
                build_measurement_metadata(
                    definition,
                    status="ambiguous",
                    candidate_count=candidate_count,
                )
            )

            continue

        # Exactly one measurement candidate.

        record = field_candidates[0]

        mapped = map_observation(record)

        if mapped is None:

            invalid_count += 1

            measurements[field] = (
                build_measurement_metadata(
                    definition,
                    status="invalid",
                    candidate_count=1,
                )
            )

            continue

        # One valid and unambiguous measurement.

        vital_signs[field] = mapped.value

        available_count += 1

        measurements[field] = (
            build_measurement_metadata(
                definition,
                status="available",
                candidate_count=1,
                mapped=mapped,
                abnormal_flags=record.get(
                    "abnormal_flags"
                ),
            )
        )

    # -----------------------------------------------------
    # 4. Determine overall record availability
    # -----------------------------------------------------

    if available_count == len(
        OBSERVATION_DEFINITIONS
    ):

        record_status = "complete"

    elif available_count > 0:

        record_status = "partial"

    else:

        record_status = "unavailable"

    # -----------------------------------------------------
    # 5. Construct the final internal response
    # -----------------------------------------------------

    return {
        "observation_group_id": serialize_identifier(
            group["observation_group_id"]
        ),

        "visit_number": group["visit_number"],

        "observed_at": group["group_observed_at"],

        "received_at": group["message_received_at"],

        "record_status": record_status,

        "location": serialize_location(
            group["location"]
        ),

        "location_status": (
            "resolved"
            if group["location"] is not None
            else "unresolved"
        ),

        "vital_signs": vital_signs,

        "units": units,

        "measurements": measurements,

        "summary": {
            "supported_parameters": len(
                OBSERVATION_DEFINITIONS
            ),
            "available": available_count,
            "missing": missing_count,
            "invalid": invalid_count,
            "ambiguous": ambiguous_count,
        },
    }


# =========================================================
# Strict clinical observation aggregation adapter
# =========================================================

def aggregate_strict_observation_group(
    group,
    *,
    as_of=None,
):
    """
    Convert source-aware clinical aggregation into
    the existing SIMRS observation response contract.

    The repository must already have validated
    patient, encounter and message association.

    No measurements are combined across OBR groups.
    """

    if as_of is None:

        as_of = datetime.now(timezone.utc)

    # -----------------------------------------------------
    # 1. Apply strict clinical aggregation
    # -----------------------------------------------------

    aggregated = aggregate_clinical_group(

        group["observations"],

        service_identifier=(
            group["service_identifier"]
        ),

        service_coding_system=(
            group["service_coding_system"]
        ),

        admitted_at=group["admitted_at"],

        discharged_at=group["discharged_at"],

        as_of=as_of,
    )

    # -----------------------------------------------------
    # 2. Construct API-compatible measurement metadata
    # -----------------------------------------------------

    units = {}

    measurements = {}

    for definition in (
        CLINICAL_PARAMETER_DEFINITIONS
    ):

        field = definition.field_name

        measurement = aggregated[
            "measurements"
        ][field]

        unit = UNIT_REGISTRY[
            definition.target_unit
        ]

        units[field] = unit.display_unit

        measurements[field] = (
            build_strict_measurement_metadata(
                definition,
                measurement,
            )
        )

    # -----------------------------------------------------
    # 3. Convert internal summary keys
    # -----------------------------------------------------

    internal_summary = aggregated["summary"]

    summary = {

        "supported_parameters": (
            internal_summary[
                "supported_parameters"
            ]
        ),

        "available": (
            internal_summary[
                "available_parameters"
            ]
        ),

        "missing": (
            internal_summary[
                "missing_parameters"
            ]
        ),

        "invalid": (
            internal_summary[
                "invalid_parameters"
            ]
        ),

        "ambiguous": (
            internal_summary[
                "ambiguous_parameters"
            ]
        ),
    }

    # -----------------------------------------------------
    # 4. Preserve existing API response structure
    # -----------------------------------------------------

    return {

        "observation_group_id": (
            serialize_identifier(
                group["observation_group_id"]
            )
        ),

        "visit_number": (
            group["visit_number"]
        ),

        "observed_at": (
            group["group_observed_at"]
        ),

        "received_at": (
            group["message_received_at"]
        ),

        "record_status": (
            aggregated["record_status"]
        ),

        "location": serialize_location(
            group["location"]
        ),

        "location_status": (

            "resolved"

            if group["location"] is not None

            else "unresolved"
        ),

        "vital_signs": (
            aggregated["vital_signs"]
        ),

        "units": units,

        "measurements": measurements,

        "summary": summary,
    }

# =========================================================
# Latest observation retrieval
# =========================================================

def _category_arguments(category):
    # Preserve existing basic repository/service call signatures.
    if category == "monitor":
        return {}
    if category in ("hemodynamics", "ventilator", "infusions", "alarms", "waveforms"):
        return {"category": category}
    raise ValueError("Unsupported observation category")


def _category_aggregator(category):
    if category == "monitor":
        return aggregate_strict_observation_group
    if category == "hemodynamics":
        from app.services.hemodynamics_service import aggregate_hemodynamic_record
        return aggregate_hemodynamic_record
    if category == "ventilator":
        from app.services.ventilator_service import aggregate_ventilator_record
        return aggregate_ventilator_record
    if category == "infusions":
        from app.services.infusion_service import aggregate_infusion_record
        return aggregate_infusion_record
    if category == "alarms":
        from app.services.alarm_service import aggregate_alarm_record
        return aggregate_alarm_record
    if category == "waveforms":
        from app.services.waveform_service import aggregate_waveform_record
        return aggregate_waveform_record
    raise ValueError("Unsupported observation category")


async def retrieve_latest_observation(
    connection,
    *,
    source_system,
    facility_code,
    visit_number,
    sender_application,
    sender_facility,
    category="monitor",
):
    """
    Retrieve and aggregate the latest observation group
    for an authorized encounter.

    The caller manages the database transaction.
    """

    if not connection.is_in_transaction():

        raise RuntimeError(
            "Observation retrieval requires a transaction"
        )

    as_of = datetime.now(timezone.utc)

    admission = await find_retrieval_admission(
        connection,
        source_system=source_system,
        facility_code=facility_code,
        visit_number=visit_number,
    )

    if (
        admission is None
        or admission["status"] not in (
            "active",
            "discharged",
        )
    ):

        raise ObservationAdmissionNotFoundError(
            "Admission not found"
        )

    group = await find_latest_observation_group(
        connection,
        source_system=source_system,
        facility_code=facility_code,
        visit_number=visit_number,
        sender_application=sender_application,
        sender_facility=sender_facility,
        **_category_arguments(category),
    )

    if group is None:

        raise ObservationNotFoundError(
            "No eligible observations found"
        )

    return _category_aggregator(category)(
        group,
        as_of=as_of,
    )


# =========================================================
# Public service operation
# =========================================================

async def get_latest_observation(
    *,
    source_system,
    facility_code,
    visit_number,
    sender_application,
    sender_facility,
    category="monitor",
):
    """
    Public service operation used by the API layer.

    Admission lookup and observation retrieval use
    one consistent read-only database snapshot.
    """

    pool = await get_db_pool()

    async with pool.acquire() as connection:

        async with connection.transaction(
            isolation="repeatable_read",
            readonly=True,
        ):

            return await retrieve_latest_observation(
                connection,
                source_system=source_system,
                facility_code=facility_code,
                visit_number=visit_number,
                sender_application=sender_application,
                sender_facility=sender_facility,
                **_category_arguments(category),
            )

# =========================================================
# Historical observation retrieval
# =========================================================

async def retrieve_historical_observations(
    connection,
    *,
    source_system,
    facility_code,
    visit_number,
    sender_application,
    sender_facility,
    start_date,
    end_date,
    timezone_name=DEFAULT_HOSPITAL_TIMEZONE,
    limit=DEFAULT_HISTORY_LIMIT,
    offset=0,
    category="monitor",
):
    """
    Retrieve eligible historical observations
    for an authorized encounter.

    Date-range filtering uses the group observation
    timestamp, not the message receipt timestamp.

    The caller manages the database transaction.
    """

    if not connection.is_in_transaction():

        raise RuntimeError(
            "Observation retrieval requires a transaction"
        )

    as_of = datetime.now(timezone.utc)

    date_range = build_observation_date_range(
        start_date,
        end_date,
        timezone_name,
    )

    validate_history_pagination(
        limit,
        offset,
    )

    # Verify encounter existence and authorization.

    admission = await find_retrieval_admission(
        connection,
        source_system=source_system,
        facility_code=facility_code,
        visit_number=visit_number,
    )

    if (
        admission is None
        or admission["status"] not in (
            "active",
            "discharged",
        )
    ):

        raise ObservationAdmissionNotFoundError(
            "Admission not found"
        )

    # Retrieve one extra group to determine whether
    # another page is available.

    groups = await find_historical_observation_groups(
        connection,
        source_system=source_system,
        facility_code=facility_code,
        visit_number=visit_number,
        sender_application=sender_application,
        sender_facility=sender_facility,
        start_at=date_range.start_at,
        end_at_exclusive=(
            date_range.end_at_exclusive
        ),
        limit=limit + 1,
        offset=offset,
        **_category_arguments(category),
    )

    has_more = len(groups) > limit

    page_groups = groups[:limit]

    records = [
        _category_aggregator(category)(
            group,
            as_of=as_of,
        )
        for group in page_groups
    ]

    candidate_next_offset = (
        offset + len(records)
    )

    offset_limit_reached = (
        has_more
        and candidate_next_offset > MAX_HISTORY_OFFSET
    )

    next_offset = (
        candidate_next_offset
        if has_more and not offset_limit_reached
        else None
    )

    return {
        "visit_number": visit_number,

        "start_date": date_range.start_date,

        "end_date": date_range.end_date,

        "timezone": date_range.timezone,

        "pagination": {
            "limit": limit,
            "offset": offset,
            "returned": len(records),
            "has_more": has_more,
            "next_offset": next_offset,
            "offset_limit_reached": (
                offset_limit_reached
            ),
        },

        "records": records,
    }


# =========================================================
# Public historical service operation
# =========================================================

async def get_historical_observations(
    *,
    source_system,
    facility_code,
    visit_number,
    sender_application,
    sender_facility,
    start_date,
    end_date,
    timezone_name=DEFAULT_HOSPITAL_TIMEZONE,
    limit=DEFAULT_HISTORY_LIMIT,
    offset=0,
    category="monitor",
):

    # Validate before acquiring a database connection.

    build_observation_date_range(
        start_date,
        end_date,
        timezone_name,
    )

    validate_history_pagination(
        limit,
        offset,
    )

    pool = await get_db_pool()

    async with pool.acquire() as connection:

        async with connection.transaction(
            isolation="repeatable_read",
            readonly=True,
        ):

            return await retrieve_historical_observations(
                connection,
                source_system=source_system,
                facility_code=facility_code,
                visit_number=visit_number,
                sender_application=sender_application,
                sender_facility=sender_facility,
                start_date=start_date,
                end_date=end_date,
                timezone_name=timezone_name,
                limit=limit,
                offset=offset,
                **_category_arguments(category),
            )
