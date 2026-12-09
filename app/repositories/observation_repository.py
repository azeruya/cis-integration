from app.mapping.observation_mapper import (
    OBSERVATION_DEFINITIONS,
)

from app.integration.obr_classifier import (
    PARAMETER_SERVICE_IDENTIFIERS,
    SUPPORTED_RESULT_MESSAGE_TYPES,
)


# =========================================================
# Scoped admission retrieval
# =========================================================

async def find_retrieval_admission(
    connection,
    *,
    source_system,
    facility_code,
    visit_number,
):
    """
    Retrieve an admission within the authorized SIMRS scope.

    Never resolve a visit number globally.
    """

    row = await connection.fetchrow(
        """
        SELECT
            admission_id,
            patient_id,
            external_visit_id,
            source_system,
            facility_code,
            status,
            admitted_at,
            discharged_at

        FROM admissions

        WHERE source_system = $1
          AND facility_code = $2
          AND external_visit_id = $3;
        """,
        source_system,
        facility_code,
        visit_number,
    )

    return dict(row) if row is not None else None


# =========================================================
# Location serialization
# =========================================================

def extract_group_location(record):

    if record["group_location_id"] is None:

        return None

    return {
        "admission_location_id": (
            record["group_location_id"]
        ),
        "facility_code": (
            record["location_facility_code"]
        ),
        "department_code": (
            record["location_department_code"]
        ),
        "department_name": (
            record["location_department_name"]
        ),
        "room_code": (
            record["location_room_code"]
        ),
        "room_name": (
            record["location_room_name"]
        ),
        "bed_code": (
            record["location_bed_code"]
        ),
        "bed_name": (
            record["location_bed_name"]
        ),
    }


# =========================================================
# Latest eligible observation retrieval
# =========================================================

async def _find_observation_groups(
    connection,
    *,
    source_system,
    facility_code,
    visit_number,
    sender_application,
    sender_facility,
    start_at=None,
    end_at_exclusive=None,
    limit=1,
    offset=0,
    ascending=False,
):
    """
    Shared retrieval implementation for latest
    and historical observation groups.

    Clinical eligibility and authorization scope
    are identical for both retrieval operations.
    """

    if type(limit) is not int or not 1 <= limit <= 501:

        raise ValueError(
            "Invalid observation group limit"
        )

    if type(offset) is not int or offset < 0:

        raise ValueError(
            "Invalid observation group offset"
        )

    if type(ascending) is not bool:

        raise ValueError(
            "Invalid observation group ordering"
        )

    if (start_at is None) != (end_at_exclusive is None):

        raise ValueError(
            "Both date-range boundaries are required"
        )

    if start_at is not None:

        if start_at >= end_at_exclusive:

            raise ValueError(
                "Invalid observation time range"
            )

    order_direction = (
        "ASC" if ascending else "DESC"
    )

    coding_systems = [
        definition.coding_system
        for definition in OBSERVATION_DEFINITIONS
    ]

    observation_codes = [
        definition.observation_code
        for definition in OBSERVATION_DEFINITIONS
    ]

    service_identifiers = [
        identifier
        for identifier, coding_system
        in PARAMETER_SERVICE_IDENTIFIERS
    ]

    service_coding_systems = [
        coding_system
        for identifier, coding_system
        in PARAMETER_SERVICE_IDENTIFIERS
    ]

    rows = await connection.fetch(
        f"""
        WITH selected_groups AS (

            SELECT
                og.observation_group_id,
                og.integration_message_id,
                og.group_observed_at,
                og.match_status,
                og.match_method,
                og.resolved_patient_id,
                og.resolved_admission_id,
                og.resolved_admission_location_id,

                a.external_visit_id,
                a.facility_code,
                a.source_system,
                a.admitted_at,
                a.discharged_at,

                im.message_control_id,
                im.received_at AS message_received_at

            FROM observation_groups og

            JOIN integration_messages im
              ON im.integration_message_id =
                 og.integration_message_id

            JOIN admissions a
              ON a.admission_id =
                 og.resolved_admission_id

            WHERE a.source_system = $1
              AND a.facility_code = $2
              AND a.external_visit_id = $3

              AND a.status IN (
                  'active',
                  'discharged'
              )

              AND im.direction = 'inbound'

              AND im.processing_status = 'processed'

              AND im.message_type = ANY(
                  $4::text[]
              )

              AND im.sending_application = $5

              AND im.sending_facility = $6

              -- Only recognized clinical parameter blocks
              -- are eligible for basic observation retrieval.

              AND EXISTS (

                  SELECT 1

                  FROM unnest(
                      $13::text[],
                      $14::text[]
                  ) AS allowed_service(
                      service_identifier,
                      coding_system
                  )

                  WHERE allowed_service.service_identifier =
                      og.observation_code

                  AND allowed_service.coding_system =
                      og.coding_system
              )

              AND og.match_status = 'matched'

              AND og.match_method =
                  'patient_and_encounter'

              AND og.match_conflict IS NULL

              AND og.resolved_patient_id =
                  a.patient_id

              AND og.group_observed_at IS NOT NULL

              AND (
                  $9::timestamptz IS NULL
                  OR og.group_observed_at >= $9
              )

              AND (
                  $10::timestamptz IS NULL
                  OR og.group_observed_at < $10
              )

              AND og.group_observed_at >=
                  a.admitted_at

              AND (
                  a.discharged_at IS NULL
                  OR og.group_observed_at <
                     a.discharged_at
              )

              -- Recheck all clinical observation
              -- timestamps against the encounter.

              AND NOT EXISTS (

                  SELECT 1

                  FROM observations temporal_obx

                  WHERE temporal_obx.observation_group_id =
                        og.observation_group_id

                    -- Structural OBXs do not represent
                    -- individual clinical measurements.

                    AND NOT (
                        temporal_obx.result_status
                            IS NOT DISTINCT FROM 'X'

                        AND COALESCE(
                            temporal_obx.value_type,
                            ''
                        ) = ''

                        AND COALESCE(
                            temporal_obx.value_raw,
                            ''
                        ) = ''
                    )

                    AND (
                        temporal_obx.observed_at IS NULL

                        OR temporal_obx.observed_at <
                           a.admitted_at

                        OR (
                            a.discharged_at IS NOT NULL

                            AND temporal_obx.observed_at >=
                                a.discharged_at
                        )
                    )
              )

              -- Require at least one recognized parameter.
              -- Do not silently fall back to an older group
              -- merely because a newer value is invalid.

              AND EXISTS (

                  SELECT 1

                  FROM observations candidate

                  JOIN unnest(
                      $7::text[],
                      $8::text[]
                  ) AS supported(
                      coding_system,
                      observation_code
                  )

                    ON supported.coding_system =
                       candidate.coding_system

                   AND supported.observation_code =
                       candidate.observation_code

                  WHERE candidate.observation_group_id =
                        og.observation_group_id
              )

            ORDER BY
                og.group_observed_at {order_direction},
                im.received_at {order_direction},
                og.observation_group_id {order_direction}

            LIMIT $11::integer
            OFFSET $12::bigint
        )

        SELECT
            g.observation_group_id,
            g.integration_message_id,
            g.group_observed_at,
            g.match_status,
            g.match_method,
            g.resolved_patient_id,
            g.resolved_admission_id,
            g.external_visit_id,
            g.facility_code,
            g.source_system,
            g.message_control_id,
            g.message_received_at,

            -- Historical group location.

            gl.admission_location_id
                AS group_location_id,

            gl.facility_code
                AS location_facility_code,

            gl.department_code
                AS location_department_code,

            gl.department_name
                AS location_department_name,

            gl.room_code
                AS location_room_code,

            gl.room_name
                AS location_room_name,

            gl.bed_code
                AS location_bed_code,

            gl.bed_name
                AS location_bed_name,

            -- Individual observation.

            o.observation_id,
            o.obx_set_id,
            o.observation_code,
            o.observation_text,
            o.coding_system,
            o.sub_id,
            o.value_type,
            o.value_raw,
            o.value_numeric,
            o.units_code,
            o.units_text,
            o.result_status,
            o.observed_at,
            o.equipment_instance_id,
            o.abnormal_flags,

            -- Only expose verified historical
            -- observation-level location associations.

            ol.admission_location_id
                AS resolved_admission_location_id

        FROM selected_groups g

        JOIN observations o
          ON o.observation_group_id =
             g.observation_group_id

        LEFT JOIN admission_locations gl

          ON gl.admission_location_id =
             g.resolved_admission_location_id

         AND gl.admission_id =
             g.resolved_admission_id

         AND gl.facility_code =
             g.facility_code

         AND gl.source_system =
             g.source_system

         AND gl.start_at <=
             g.group_observed_at

         AND (
             gl.end_at IS NULL
             OR g.group_observed_at < gl.end_at
         )

        LEFT JOIN admission_locations ol

          ON ol.admission_location_id =
             o.resolved_admission_location_id

         AND ol.admission_id =
             g.resolved_admission_id

         AND ol.facility_code =
             g.facility_code

         AND ol.source_system =
             g.source_system

         AND ol.start_at <=
             o.observed_at

         AND (
             ol.end_at IS NULL
             OR o.observed_at < ol.end_at
         )

        ORDER BY
            g.group_observed_at {order_direction},
            g.message_received_at {order_direction},
            g.observation_group_id {order_direction},
            o.observation_id ASC;
        """,
        source_system,
        facility_code,
        visit_number,
        list(SUPPORTED_RESULT_MESSAGE_TYPES),
        sender_application,
        sender_facility,
        coding_systems,
        observation_codes,
        start_at,
        end_at_exclusive,
        limit,
        offset,
        service_identifiers,
        service_coding_systems,
    )

    if not rows:

        return []

    observation_fields = (
        "observation_id",
        "obx_set_id",
        "observation_code",
        "observation_text",
        "coding_system",
        "sub_id",
        "value_type",
        "value_raw",
        "value_numeric",
        "units_code",
        "units_text",
        "result_status",
        "observed_at",
        "equipment_instance_id",
        "abnormal_flags",
        "resolved_admission_location_id",
    )

    groups = {}

    for row in rows:

        group_id = row["observation_group_id"]

        if group_id not in groups:

            groups[group_id] = {

                "observation_group_id": group_id,

                "integration_message_id": (
                    row["integration_message_id"]
                ),

                "visit_number": (
                    row["external_visit_id"]
                ),

                "patient_id": (
                    row["resolved_patient_id"]
                ),

                "admission_id": (
                    row["resolved_admission_id"]
                ),

                "source_system": (
                    row["source_system"]
                ),

                "facility_code": (
                    row["facility_code"]
                ),

                "group_observed_at": (
                    row["group_observed_at"]
                ),

                "message_control_id": (
                    row["message_control_id"]
                ),

                "message_received_at": (
                    row["message_received_at"]
                ),

                "match_status": (
                    row["match_status"]
                ),

                "match_method": (
                    row["match_method"]
                ),

                "location": extract_group_location(
                    row
                ),

                "observations": [],
            }

        observation = {

            field: row[field]

            for field in observation_fields
        }

        groups[group_id]["observations"].append(
            observation
        )

    return list(groups.values())

# =========================================================
# Latest observation
# =========================================================

async def find_latest_observation_group(
    connection,
    *,
    source_system,
    facility_code,
    visit_number,
    sender_application,
    sender_facility,
):
    """
    Return the latest eligible observation group.

    Preserve the original public repository interface.
    """

    groups = await _find_observation_groups(
        connection,
        source_system=source_system,
        facility_code=facility_code,
        visit_number=visit_number,
        sender_application=sender_application,
        sender_facility=sender_facility,
        limit=1,
        offset=0,
        ascending=False,
    )

    return groups[0] if groups else None


# =========================================================
# Historical observations
# =========================================================

async def find_historical_observation_groups(
    connection,
    *,
    source_system,
    facility_code,
    visit_number,
    sender_application,
    sender_facility,
    start_at,
    end_at_exclusive,
    limit=100,
    offset=0,
):
    """
    Return eligible historical observation groups
    in chronological order.
    """

    if start_at is None or end_at_exclusive is None:

        raise ValueError(
            "Historical retrieval requires a date range"
        )

    return await _find_observation_groups(
        connection,
        source_system=source_system,
        facility_code=facility_code,
        visit_number=visit_number,
        sender_application=sender_application,
        sender_facility=sender_facility,
        start_at=start_at,
        end_at_exclusive=end_at_exclusive,
        limit=limit,
        offset=offset,
        ascending=True,
    )