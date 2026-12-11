from app.mapping.alarm_registry import ALARM_FACET_DEFINITIONS, ALARM_MESSAGE_TYPE
from app.mapping.pump_parameter_registry import PUMP_CODES
from app.observations.ventilator_aggregation import VENTILATOR_CODES
from app.mapping.hemodynamic_parameter_registry import HEMODYNAMIC_PARAMETER_DEFINITIONS

from app.mapping.clinical_parameter_registry import (
    CLINICAL_PARAMETER_DEFINITIONS,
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
    category="monitor",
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

    # Include coded mode as well as numeric ventilator parameters.
    monitor_codes = tuple((d.coding_system, d.observation_code)
                          for d in CLINICAL_PARAMETER_DEFINITIONS)
    hemodynamic_codes = tuple((d.coding_system, d.observation_code)
                              for d in HEMODYNAMIC_PARAMETER_DEFINITIONS)
    ventilator_codes = tuple(sorted(VENTILATOR_CODES))
    codes = {
        "monitor": monitor_codes,
        "hemodynamics": hemodynamic_codes,
        "ventilator": ventilator_codes,
        "infusions": tuple(sorted(PUMP_CODES)),
        "alarms": (("MDC", "196616"),),
        "waveforms": (("MDC", "131330"), ("MDC", "150452"), ("MDC", "150032")),
    }.get(category)
    if codes is None:
        raise ValueError("Unsupported observation category")

    # All known clinical codes must remain subject to timestamp checks.
    known_codes = monitor_codes + hemodynamic_codes + ventilator_codes
    if category == "infusions":
        known_codes += tuple(sorted(PUMP_CODES))
    message_types = (["ORU^R42^ORU_R01"] if category == "infusions"
                     else list(SUPPORTED_RESULT_MESSAGE_TYPES))
    services = (("100000", "99MNDRY"),) if category == "infusions" else PARAMETER_SERVICE_IDENTIFIERS
    # Alarm metadata may be untimed; the dedicated mapper validates every facet.
    # No exemption is granted to other message types.
    alarm_columns = ""
    alarm_select = ""
    alarm_observation_columns = ""
    alarm_temporal_exemption = ""
    if category == "alarms":
        message_types = [ALARM_MESSAGE_TYPE]
        services = (("196616", "MDC"),)
        known_codes += tuple((d.coding_system, d.observation_code) for d in ALARM_FACET_DEFINITIONS)
        alarm_columns = "og.obr_filler_order_raw, og.obr_parent_raw, left(im.raw_message, 9) AS msh_prefix,"
        alarm_select = "g.obr_filler_order_raw, g.obr_parent_raw, g.msh_prefix,"
        alarm_observation_columns = "o.reference_range,"
        # Untimed metadata only: verify exact facet, code, type and original empty OBX-14.
        alarm_temporal_exemption = """
                    AND (
                        temporal_obx.observed_at IS NULL
                        AND left(temporal_obx.raw_obx_segment, 4) = 'OBX|'
                        AND split_part(temporal_obx.raw_obx_segment, '|', 15) = ''
                        AND temporal_obx.coding_system = 'MDC'
                        AND temporal_obx.sub_id ~ '^[1-9][0-9]*[.][0-9]+[.][0-9]+[.][0-9]+[.][2-7]$'
                        AND (
                            (temporal_obx.containment_extension_id = '2' AND temporal_obx.observation_code = '68480' AND temporal_obx.value_type = 'CWE')
                            OR (temporal_obx.value_type = 'ST' AND
                                (temporal_obx.containment_extension_id, temporal_obx.observation_code) IN
                                (('3','68481'),('4','68482'),('5','68483'),('6','68484'),('7','68485')))
                        )
                    ) IS NOT TRUE
        """
    waveform_scope = ""
    if category == "waveforms":
        message_types = [ALARM_MESSAGE_TYPE]
        services = (("BOUNDED WAVEFORM", ""),)
        known_codes += codes
        alarm_columns = """left(im.raw_message, 9) AS msh_prefix,
            (SELECT MIN(sibling.observation_group_id::text)
             FROM observation_groups sibling
             WHERE sibling.integration_message_id = og.integration_message_id
               AND sibling.observation_code = '196616' AND sibling.coding_system = 'MDC'
             HAVING COUNT(*) = 1 AND bool_and(
                (sibling.match_status = 'matched' AND sibling.match_method = 'patient_and_encounter'
                 AND sibling.match_conflict IS NULL AND sibling.resolved_patient_id = og.resolved_patient_id
                 AND sibling.resolved_admission_id = og.resolved_admission_id) IS TRUE)) AS associated_alarm_group_id,
            (SELECT CASE WHEN COUNT(*) = 1 THEN bool_and(
                (facet.result_status IN ('R','F')
                 AND facet.abnormal_flags ~ '^[HLEAN]~(PH|PM|PL|PN)~(SP|ST|SA)$'
                 AND facet.observed_at >= a.admitted_at
                 AND (a.discharged_at IS NULL OR facet.observed_at < a.discharged_at)
                 AND facet.observed_at >= og.group_observation_end_at) IS TRUE) ELSE FALSE END
             FROM observation_groups sibling JOIN observations facet
               ON facet.observation_group_id = sibling.observation_group_id
             WHERE sibling.integration_message_id = og.integration_message_id
               AND sibling.observation_code = '196616' AND sibling.coding_system = 'MDC'
               AND facet.observation_code = '196616' AND facet.coding_system = 'MDC'
               AND facet.value_type = 'CWE' AND facet.containment_extension_id = '1') AS alarm_context_valid,"""
        alarm_select = "g.msh_prefix, g.associated_alarm_group_id, g.alarm_context_valid,"
        waveform_scope = """AND og.group_observation_end_at > og.group_observed_at
            AND (a.discharged_at IS NULL OR og.group_observation_end_at <= a.discharged_at)"""
        alarm_temporal_exemption = """
            AND (temporal_obx.observed_at IS NULL
                AND left(temporal_obx.raw_obx_segment, 4) = 'OBX|'
                AND split_part(temporal_obx.raw_obx_segment, '|', 15) = ''
                AND temporal_obx.coding_system = 'MDC'
                AND temporal_obx.sub_id ~ '^[1-9][0-9]*[.][0-9]+[.][0-9]+[.][0-9]+([.][1-5])?$'
                AND ((temporal_obx.value_type = 'NA' AND temporal_obx.containment_extension_id IS NULL
                      AND temporal_obx.observation_code = temporal_obx.containment_metric_id)
                     OR (temporal_obx.observation_code, temporal_obx.value_type, temporal_obx.containment_extension_id) IN
                         (('0','NM','1'),('68320','NM','1'),('67917','NM','2'),('2381','NM','2'),
                          ('68323','NM','3'),('196660','NM','3'),('196660','NM','4'),
                          ('262196','NM','3'),('262196','NM','4'),('664069','NA','5')))
            ) IS NOT TRUE
        """
    coding_systems = [system for system, code in codes]
    observation_codes = [code for system, code in codes]

    service_identifiers = [
        identifier
        for identifier, coding_system
        in services
    ]

    service_coding_systems = [
        coding_system
        for identifier, coding_system
        in services
    ]

    rows = await connection.fetch(
        f"""
        WITH selected_groups AS (

            SELECT
                og.observation_group_id,
                og.integration_message_id,
                og.group_observed_at,
                og.observation_code AS service_identifier,
                og.observation_text AS service_text,
                og.coding_system AS service_coding_system,
                og.group_observation_end_at,
                {alarm_columns}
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
                      {"COALESCE(og.coding_system, '')" if category == "waveforms" else "og.coding_system"}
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

              {waveform_scope}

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

                        -- Structural containment nodes terminate
                        -- with a metric identifier of zero.

                        AND COALESCE(
                            temporal_obx.sub_id,
                            ''
                        ) ~ '^[0-9]+[.][0-9]+[.][0-9]+[.]0$'

                        -- A recognized clinical parameter cannot
                        -- be exempted as a structural observation.

                        AND NOT EXISTS (

                            SELECT 1

                            FROM unnest(
                                $15::text[],
                                $16::text[]
                            ) AS clinical_code(
                                coding_system,
                                observation_code
                            )

                            WHERE clinical_code.coding_system =
                                temporal_obx.coding_system

                            AND clinical_code.observation_code =
                                temporal_obx.observation_code
                        )
                    )

                    {alarm_temporal_exemption}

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
            g.service_identifier,
            g.service_text,
            g.service_coding_system,
            g.group_observation_end_at,
            {alarm_select}
            g.admitted_at,
            g.discharged_at,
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
            {alarm_observation_columns}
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

            -- Migration 008: Unit and method metadata.

            o.units_coding_system,
            o.observation_method_raw,
            o.observation_method_code,
            o.observation_method_text,
            o.observation_method_coding_system,
            o.equipment_identifier_raw,

            -- Migration 009: Equipment and containment metadata.

            o.equipment_resolution_status,
            o.equipment_identifier_type,
            o.equipment_namespace,
            o.equipment_device_type_hint,
            o.containment_system_id,
            o.containment_virtual_device_id,
            o.containment_channel_id,
            o.containment_metric_id,
            o.containment_extension_id,

            -- Migration 010: Decoded observation metadata.

            o.value_decode_status,
            o.value_decode_reason,
            o.value_decoded,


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
        message_types,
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
        [system for system, code in known_codes],
        [code for system, code in known_codes],
    )

    if not rows:

        return []


    observation_fields = (

        # Original observation metadata.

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

        # Migration 008.

        "units_coding_system",
        "observation_method_raw",
        "observation_method_code",
        "observation_method_text",
        "observation_method_coding_system",
        "equipment_identifier_raw",

        # Migration 009.

        "equipment_resolution_status",
        "equipment_identifier_type",
        "equipment_namespace",
        "equipment_device_type_hint",
        "containment_system_id",
        "containment_virtual_device_id",
        "containment_channel_id",
        "containment_metric_id",
        "containment_extension_id",

        # Migration 010.

        "value_decode_status",
        "value_decode_reason",
        "value_decoded",
    )


    if category == "alarms":
        observation_fields += ("reference_range",)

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

                "service_identifier": (
                    row["service_identifier"]
                ),

                "service_text": (
                    row["service_text"]
                ),

                "service_coding_system": (
                    row["service_coding_system"]
                ),

                "group_observation_end_at": (
                    row["group_observation_end_at"]
                ),

                "admitted_at": (
                    row["admitted_at"]
                ),

                "discharged_at": (
                    row["discharged_at"]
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

        if category == "alarms":
            groups[group_id].update(message_type=ALARM_MESSAGE_TYPE,
                obr_filler_order_raw=row["obr_filler_order_raw"],
                obr_parent_raw=row["obr_parent_raw"], msh_prefix=row["msh_prefix"])

        if category == "waveforms":
            groups[group_id].update(message_type=ALARM_MESSAGE_TYPE, msh_prefix=row["msh_prefix"],
                associated_alarm_group_id=row["associated_alarm_group_id"], alarm_context_valid=row["alarm_context_valid"])

        observation = {

            field: row[field]

            for field in observation_fields
        }

        groups[group_id]["observations"].append(
            observation
        )

    if category == "infusions":
        for group in groups.values():
            # The SQL allowlist for this category contains exactly one type.
            group["message_type"] = "ORU^R42^ORU_R01"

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
    category="monitor",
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
        category=category,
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
    category="monitor",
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
        category=category,
    )
