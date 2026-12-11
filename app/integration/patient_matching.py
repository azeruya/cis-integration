
import json


from app.mapping.alarm_containment import resolve_alarm_containment


def is_untimed_alarm_metadata(row):
    path = resolve_alarm_containment(row.get("sub_id"))
    if path is None or path.facet == 1 or row.get("observed_at") is not None:
        return False
    definition = path.definition
    if (row.get("observation_code"), row.get("coding_system"), row.get("value_type")) != (definition.observation_code, definition.coding_system, definition.value_type):
        return False
    raw = row.get("raw_obx_segment") or ""
    if not raw.startswith("OBX") or len(raw) < 4:
        return False
    fields = raw.split(raw[3])
    return len(fields) <= 14 or fields[14] == ""


async def match_patient(connection, patient):
    """
    Match an HL7 patient using PID-3:
      - identifier value
      - assigning authority
      - identifier type

    Does not create patients automatically.
    """

    identifier = patient.get("patient_identifier") or {}

    identifier_value = identifier.get("id")
    assigning_authority = identifier.get("assigning_authority")
    identifier_type = identifier.get("identifier_type_code")

    if not all([identifier_value, assigning_authority, identifier_type]):
        return {
            "status": "unmatched",
            "patient_id": None,
            "match_method": None,
            "match_details": {
                "reason": "missing_patient_identifier_components"
            },
        }

    query = """
        SELECT patient_id
        FROM patient_identifiers
        WHERE identifier_value = $1
          AND assigning_authority = $2
          AND identifier_type = $3
        LIMIT 2;
    """

    rows = await connection.fetch(
        query,
        identifier_value,
        assigning_authority,
        identifier_type,
    )

    if len(rows) == 0:
        return {
            "status": "unmatched",
            "patient_id": None,
            "match_method": None,
            "match_details": {
                "reason": "patient_identifier_not_found",
                "identifier_value": identifier_value,
                "assigning_authority": assigning_authority,
                "identifier_type": identifier_type,
            },
        }

    if len(rows) > 1:
        return {
            "status": "ambiguous",
            "patient_id": None,
            "match_method": None,
            "match_details": {
                "reason": "multiple_patients_match_identifier",
                "identifier_value": identifier_value,
                "assigning_authority": assigning_authority,
                "identifier_type": identifier_type,
            },
        }

    return {
        "status": "matched",
        "patient_id": rows[0]["patient_id"],
        "match_method": "pid3_exact",
        "match_details": {
            "identifier_value": identifier_value,
            "assigning_authority": assigning_authority,
            "identifier_type": identifier_type,
        },
    }


async def match_admission(connection, patient_id, patient):
    """
    Match PV1-19 against admissions.external_visit_id.

    A discharged admission is not automatically rejected.
    The observation timestamp is checked against the admission
    period during location matching.
    """

    visit_number = patient.get("visit_number")

    if not patient_id:
        return {
            "status": "unmatched",
            "admission_id": None,
            "match_method": None,
            "match_details": {
                "reason": "patient_not_matched"
            },
        }

    if not visit_number:
        return {
            "status": "unmatched",
            "admission_id": None,
            "match_method": None,
            "match_details": {
                "reason": "missing_visit_number"
            },
        }

    query = """
        SELECT
            admission_id,
            patient_id,
            status,
            admitted_at,
            discharged_at
        FROM admissions
        WHERE external_visit_id = $1
        LIMIT 2;
    """

    rows = await connection.fetch(query, visit_number)

    if len(rows) == 0:
        return {
            "status": "unmatched",
            "admission_id": None,
            "match_method": None,
            "match_details": {
                "reason": "admission_not_found",
                "visit_number": visit_number,
            },
        }

    if len(rows) > 1:
        return {
            "status": "ambiguous",
            "admission_id": None,
            "match_method": None,
            "match_details": {
                "reason": "multiple_admissions_match_visit_number",
                "visit_number": visit_number,
            },
        }

    admission = rows[0]

    if admission["patient_id"] != patient_id:
        return {
            "status": "conflict",
            "admission_id": None,
            "match_method": None,
            "match_details": {
                "reason": "admission_belongs_to_different_patient",
                "visit_number": visit_number,
                "matched_patient_id": str(patient_id),
                "admission_patient_id": str(admission["patient_id"]),
            },
        }

    if admission["status"] == "cancelled":
        return {
            "status": "conflict",
            "admission_id": None,
            "match_method": None,
            "match_details": {
                "reason": "admission_cancelled",
                "visit_number": visit_number,
            },
        }

    return {
        "status": "matched",
        "admission_id": admission["admission_id"],
        "match_method": "patient_and_encounter",
        "admitted_at": admission["admitted_at"],
        "discharged_at": admission["discharged_at"],
        "admission_status": admission["status"],
        "match_details": {
            "visit_number": visit_number,
            "admission_status": admission["status"],
            "admitted_at": admission["admitted_at"].isoformat(),
            "discharged_at": (
                admission["discharged_at"].isoformat()
                if admission["discharged_at"]
                else None
            ),
        },
    }


def extract_location_components(patient):
    location = patient.get("patient_location_components") or {}

    def clean(value):
        if value is None:
            return None

        value = str(value).strip()
        return value or None

    return {
        "department": clean(location.get("point_of_care")),
        "room": clean(location.get("room")),
        "bed": clean(location.get("bed")),
        "facility": clean(location.get("facility")),
    }


async def match_location(
    connection,
    admission_id,
    patient,
    observed_at,
    patient_id=None,
):
    """
    Match PV1-3 against admission_locations at the observation time.

    If admission_id is available, matching is restricted to that
    admission.

    If admission_id is unavailable, a location-only fallback is
    attempted. The fallback must identify exactly one valid
    admission/location candidate.

    A known patient_id restricts fallback candidates to that patient.
    """

    if not observed_at:
        return {
            "status": "unmatched",
            "admission_location_id": None,
            "admission_id": None,
            "patient_id": None,
            "match_method": None,
            "match_details": {
                "reason": "missing_observation_timestamp"
            },
        }

    location = extract_location_components(patient)

    department = location["department"]
    room = location["room"]
    bed = location["bed"]
    facility = location["facility"]

    if not department or not bed:
        return {
            "status": "unmatched",
            "admission_location_id": None,
            "admission_id": None,
            "patient_id": None,
            "match_method": None,
            "match_details": {
                "reason": "insufficient_location_components",
                **location,
            },
        }

    location_details = {
        **location,
        "observed_at": observed_at.isoformat(),
    }

    # Both queries enforce the historical admission and location
    # intervals. The intervals use [start, end) semantics.
    if admission_id:
        query = """
            SELECT
                al.admission_location_id,
                al.admission_id,
                al.facility_code,
                al.department_code,
                al.room_code,
                al.bed_code,
                al.start_at,
                al.end_at,
                a.patient_id
            FROM admission_locations al
            JOIN admissions a
              ON a.admission_id = al.admission_id
            WHERE al.admission_id = $1
              AND a.status <> 'cancelled'
              AND a.admitted_at <= $2
              AND (
                  a.discharged_at IS NULL
                  OR $2 < a.discharged_at
              )
              AND al.start_at <= $2
              AND (
                  al.end_at IS NULL
                  OR $2 < al.end_at
              )
              AND al.department_code = $3
              AND al.bed_code = $4
              AND (
                  $5::text IS NULL
                  OR al.room_code = $5
              )
              AND (
                  $6::text IS NULL
                  OR al.facility_code = $6
              )
            LIMIT 2;
        """

        rows = await connection.fetch(
            query,
            admission_id,
            observed_at,
            department,
            bed,
            room,
            facility,
        )

        match_method = "patient_and_location"

    else:
        # Location-only fallback. A matched patient, if available,
        # restricts the candidate search to that patient.
        query = """
            SELECT
                al.admission_location_id,
                al.admission_id,
                al.facility_code,
                al.department_code,
                al.room_code,
                al.bed_code,
                al.start_at,
                al.end_at,
                a.patient_id
            FROM admission_locations al
            JOIN admissions a
              ON a.admission_id = al.admission_id
            WHERE a.status <> 'cancelled'
              AND a.admitted_at <= $1
              AND (
                  a.discharged_at IS NULL
                  OR $1 < a.discharged_at
              )
              AND al.start_at <= $1
              AND (
                  al.end_at IS NULL
                  OR $1 < al.end_at
              )
              AND al.department_code = $2
              AND al.bed_code = $3
              AND (
                  $4::text IS NULL
                  OR al.room_code = $4
              )
              AND (
                  $5::text IS NULL
                  OR al.facility_code = $5
              )
              AND (
                  $6::uuid IS NULL
                  OR a.patient_id = $6
              )
            LIMIT 2;
        """

        rows = await connection.fetch(
            query,
            observed_at,
            department,
            bed,
            room,
            facility,
            patient_id,
        )

        match_method = "location_only"

    if len(rows) == 0:
        return {
            "status": "unmatched",
            "admission_location_id": None,
            "admission_id": None,
            "patient_id": None,
            "match_method": None,
            "match_details": {
                "reason": "location_not_found_at_observation_time",
                **location_details,
            },
        }

    if len(rows) > 1:
        return {
            "status": "ambiguous",
            "admission_location_id": None,
            "admission_id": None,
            "patient_id": None,
            "match_method": None,
            "match_details": {
                "reason": "multiple_locations_match",
                **location_details,
            },
        }

    matched = rows[0]

    return {
        "status": "matched",
        "admission_location_id": matched["admission_location_id"],
        "admission_id": matched["admission_id"],
        "patient_id": matched["patient_id"],
        "match_method": match_method,
        "match_details": {
            **location_details,
            "matched_location": {
                "facility_code": matched["facility_code"],
                "department_code": matched["department_code"],
                "room_code": matched["room_code"],
                "bed_code": matched["bed_code"],
                "start_at": matched["start_at"].isoformat(),
                "end_at": (
                    matched["end_at"].isoformat()
                    if matched["end_at"]
                    else None
                ),
            },
        },
    }

def admission_time_conflict(admission_result, observed_at):
    """
    Validate an observation timestamp against a matched
    admission using [admitted_at, discharged_at) semantics.
    """

    if admission_result["status"] != "matched":
        return None

    if observed_at is None:
        return "missing_observation_timestamp"

    admitted_at = admission_result["admitted_at"]
    discharged_at = admission_result["discharged_at"]

    if observed_at < admitted_at:
        return "observation_before_admission"

    if (
        discharged_at is not None
        and observed_at >= discharged_at
    ):
        return "observation_at_or_after_discharge"

    return None

def is_untimed_waveform_metadata(row):
    # In a bounded waveform block timing is supplied by OBR-7/8.
    # Do not exempt a malformed, nonempty OBX-14.
    raw = row.get("raw_obx_segment") or ""
    if not raw.startswith("OBX") or len(raw) < 4 or row.get("observed_at") is not None:
        return False
    fields = raw.split(raw[3])
    if len(fields) > 14 and fields[14]:
        return False
    from app.integration.equipment_resolver import parse_containment_path
    path = parse_containment_path(row.get("sub_id"))
    if path is None or row.get("coding_system") != "MDC":
        return False
    code, kind, ext = row.get("observation_code"), row.get("value_type"), path["extension_id"]
    if ext is None:
        return kind == "NA" and code == path["metric_id"]
    return (code, kind, ext) in {
        ("0", "NM", "1"), ("68320", "NM", "1"),
        ("67917", "NM", "2"), ("2381", "NM", "2"),
        ("68323", "NM", "3"), ("196660", "NM", "3"),
        ("196660", "NM", "4"), ("262196", "NM", "3"),
        ("262196", "NM", "4"), ("664069", "NA", "5"),
    }


def group_time_conflict(admission_result, group_observed_at, observation_rows, *, alarm_block=False,
                        waveform_block=False, group_end_at=None):
    """Validate the OBR and all clinical OBXs against one encounter."""
    conflict = admission_time_conflict(admission_result, group_observed_at)
    if conflict is not None:
        return conflict

    if waveform_block:
        if group_observed_at is None or group_end_at is None or group_end_at <= group_observed_at:
            return "invalid_waveform_interval"
        if admission_result["status"] == "matched":
            discharge = admission_result["discharged_at"]
            # OBR-8 is the exclusive end of the last sample interval.
            if discharge is not None and group_end_at > discharge:
                return "waveform_interval_after_discharge"

    if alarm_block and admission_result["status"] == "matched":
        events = [r for r in observation_rows if r.get("observation_code") == "196616"
                  and r.get("coding_system") == "MDC" and (r.get("sub_id") or "").endswith(".1")]
        if len(events) != 1 or events[0].get("observed_at") is None:
            return "missing_or_ambiguous_alarm_event_timestamp"

    for row in observation_rows:
        if waveform_block and is_untimed_waveform_metadata(row):
            continue
        if alarm_block and is_untimed_alarm_metadata(row):
            continue
        is_structural = (
            row["result_status"] == "X"
            and not row["value_type"]
            and not row["value_raw"]
        )
        if is_structural:
            continue
        conflict = admission_time_conflict(admission_result, row["observed_at"])
        if conflict is not None:
            return conflict
    return None


async def match_and_update_observation_groups(
    connection,
    observation_group_ids,
    patient,
):
    """
    Match patient, admission, and location for every OBR group.

    Group-level location matching uses OBR-7.
    Individual observation location matching uses each OBX-14
    timestamp stored in observations.observed_at.

    The caller manages the database transaction.
    """

    patient_result = await match_patient(connection, patient)
    patient_id = patient_result["patient_id"]

    admission_result = await match_admission(
        connection,
        patient_id,
        patient,
    )

    admission_id = admission_result["admission_id"]

    # Pilot policy: never infer patient identity from bed occupancy alone.
    # A known patient with no visit number may use restricted fallback.
    allow_location_fallback = (
        admission_result["status"] == "unmatched"
        and not patient.get("visit_number")
        and patient_result["status"] == "matched"
    )

    group_query = """
        SELECT og.group_observed_at, og.group_observation_end_at, og.observation_code, og.coding_system, im.message_type
        FROM observation_groups og
        JOIN integration_messages im USING (integration_message_id)
        WHERE og.observation_group_id = $1;
    """

    observations_query = """
        SELECT
            observation_id,
            observed_at,
            result_status,
            value_type,
            value_raw, observation_code, coding_system, sub_id, raw_obx_segment
        FROM observations
        WHERE observation_group_id = $1
        ORDER BY observation_id;
    """

    group_update_query = """
        UPDATE observation_groups
        SET
            resolved_patient_id = $2,
            resolved_admission_id = $3,
            resolved_admission_location_id = $4,
            match_status = $5,
            match_method = $6,
            match_conflict = $7,
            match_details = $8::jsonb
        WHERE observation_group_id = $1;
    """

    observation_update_query = """
        UPDATE observations
        SET resolved_admission_location_id = $2
        WHERE observation_id = $1;
    """

    updated_count = 0
    location_matches = []
    observation_location_matches = []

    for observation_group_id in observation_group_ids:

        group = await connection.fetchrow(
            group_query,
            observation_group_id,
        )

        if group is None:
            raise RuntimeError(
                "Observation group not found: "
                f"{observation_group_id}"
            )

        group_observed_at = group["group_observed_at"]

        observation_rows = await connection.fetch(
            observations_query,
            observation_group_id,
        )

        alarm_block = (group["message_type"] == "ORU^R40^ORU_R40"
                       and group["observation_code"] == "196616"
                       and group["coding_system"] == "MDC")
        waveform_block = (group["message_type"] == "ORU^R40^ORU_R40"
                          and group["observation_code"] == "BOUNDED WAVEFORM"
                          and group["coding_system"] in (None, ""))
        temporal_conflict = group_time_conflict(
            admission_result, group_observed_at, observation_rows,
            alarm_block=alarm_block, waveform_block=waveform_block,
            group_end_at=group["group_observation_end_at"],
        )

        # First resolve the OBR group using OBR-7.
        group_location_result = {
            "status": "unmatched",
            "admission_location_id": None,
            "admission_id": None,
            "patient_id": None,
            "match_method": None,
            "match_details": {
                "reason": "location_matching_not_attempted"
            },
        }

        if temporal_conflict is None and (
            admission_result["status"] == "matched"
            or allow_location_fallback
        ):
            group_location_result = await match_location(
                connection,
                admission_id,
                patient,
                group_observed_at,
                patient_id=patient_id,
            )

        # Validate the encounter found by restricted location fallback.
        if (
            allow_location_fallback
            and group_location_result["status"] == "matched"
        ):
            fallback_admission = await connection.fetchrow(
                """
                SELECT admitted_at, discharged_at
                FROM admissions
                WHERE admission_id = $1;
                """,
                group_location_result["admission_id"],
            )
            if fallback_admission is None:
                raise RuntimeError("Fallback admission disappeared")
            temporal_conflict = group_time_conflict(
                {"status": "matched", **dict(fallback_admission)},
                group_observed_at,
                observation_rows,
                alarm_block=alarm_block, waveform_block=waveform_block,
                group_end_at=group["group_observation_end_at"],
            )
            if temporal_conflict is not None:
                group_location_result = {
                    "status": "unmatched",
                    "admission_location_id": None,
                    "admission_id": None,
                    "patient_id": None,
                    "match_method": None,
                    "match_details": {"reason": temporal_conflict},
                }

        resolved_location_id = group_location_result[
            "admission_location_id"
        ]

        resolved_patient_id = patient_id
        resolved_admission_id = admission_id

        match_status = "unmatched"
        match_method = "unmatched"
        match_conflict = None

        if temporal_conflict is not None:
            match_status = "conflict"
            match_method = None
            match_conflict = temporal_conflict

            resolved_patient_id = None
            resolved_admission_id = None
            resolved_location_id = None

        elif admission_result["status"] == "conflict":
            match_status = "conflict"
            match_method = None
            match_conflict = admission_result[
                "match_details"
            ].get("reason")

        elif (
            patient_result["status"] == "ambiguous"
            or admission_result["status"] == "ambiguous"
        ):
            match_status = "ambiguous"
            match_method = None

        elif (
            patient_result["status"] == "matched"
            and admission_result["status"] == "matched"
        ):
            match_status = "matched"
            match_method = "patient_and_encounter"

        # A unique location-only result can resolve the group when
        # PID-3 or PV1-19 could not resolve it.
        if (
            group_location_result["status"] == "matched"
            and group_location_result["match_method"] == "location_only"
        ):
            resolved_patient_id = group_location_result["patient_id"]
            resolved_admission_id = group_location_result["admission_id"]
            match_status = "matched"
            match_method = "location_only"

        # Match each OBX only within the group-resolved encounter.
        # Do not re-query observation rows or infer another encounter.
        group_observation_matches = []

        for observation_row in observation_rows:
            observation_id = observation_row["observation_id"]
            observation_observed_at = observation_row["observed_at"]

            observation_location_result = {
                "status": "unmatched",
                "admission_location_id": None,
                "admission_id": None,
                "patient_id": None,
                "match_method": None,
                "match_details": {
                    "reason": "location_matching_not_attempted"
                },
            }

            if (
                temporal_conflict is None
                and match_status == "matched"
                and resolved_admission_id is not None
            ):
                observation_location_result = await match_location(
                    connection,
                    resolved_admission_id,
                    patient,
                    observation_observed_at,
                    patient_id=resolved_patient_id,
                )

            observation_location_id = observation_location_result[
                "admission_location_id"
            ]

            result = await connection.execute(
                observation_update_query,
                observation_id,
                observation_location_id,
            )

            if result != "UPDATE 1":
                raise RuntimeError(
                    "Failed to update observation location for "
                    f"observation {observation_id}: {result}"
                )

            observation_match = {
                "observation_id": observation_id,
                **observation_location_result,
            }

            group_observation_matches.append(observation_match)
            observation_location_matches.append(observation_match)

        patient_admission_details = {
            "patient_match": {
                "status": patient_result["status"],
                "details": patient_result["match_details"],
            },
            "admission_match": {
                "status": admission_result["status"],
                "details": admission_result["match_details"],
            },
            "location_match": {
                "status": group_location_result["status"],
                "details": group_location_result["match_details"],
            },
            "observation_location_match_summary": {
                "total": len(group_observation_matches),
                "matched": sum(
                    1 for item in group_observation_matches
                    if item["status"] == "matched"
                ),
                "unmatched": sum(
                    1 for item in group_observation_matches
                    if item["status"] == "unmatched"
                ),
                "ambiguous": sum(
                    1 for item in group_observation_matches
                    if item["status"] == "ambiguous"
                ),
            },
            "temporal_validation": {
                "conflict": temporal_conflict,
            },
        }

        result = await connection.execute(
            group_update_query,
            observation_group_id,
            resolved_patient_id,
            resolved_admission_id,
            resolved_location_id,
            match_status,
            match_method,
            match_conflict,
            json.dumps(patient_admission_details),
        )

        if result != "UPDATE 1":
            raise RuntimeError(
                "Failed to update observation group "
                f"{observation_group_id}: {result}"
            )

        updated_count += 1

        location_matches.append({
            "observation_group_id": observation_group_id,
            **group_location_result,
        })

    return {
        "patient_match": patient_result,
        "admission_match": admission_result,
        "location_matches": location_matches,
        "observation_location_matches": observation_location_matches,
        "match_status": match_status,
        "match_method": match_method,
        "updated_group_count": updated_count,
    }
