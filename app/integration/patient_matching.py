import json

async def match_patient(connection, patient):
    """
    Match an HL7 patient against patient_identifiers.

    Uses PID-3:
      - identifier value
      - assigning authority
      - identifier type

    Does not create patients automatically.

    Returns:
        {
            "status": "matched" | "unmatched" | "ambiguous",
            "patient_id": UUID | None,
            "match_method": str | None,
            "match_details": dict
        }
    """

    identifier = patient.get("patient_identifier") or {}

    identifier_value = identifier.get("id")
    assigning_authority = identifier.get("assigning_authority")
    identifier_type = identifier.get("identifier_type_code")

    # Need all three components for an exact match.
    if not all([
        identifier_value,
        assigning_authority,
        identifier_type,
    ]):
        return {
            "status": "unmatched",
            "patient_id": None,
            "match_method": None,
            "match_details": {
                "reason": "missing_patient_identifier_components",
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

    # No matching identifier.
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

    # More than one patient has this identifier.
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

    # Exactly one patient matched.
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
    Match an HL7 visit against an admission.

    Uses PV1-19 (visit number) and verifies that the
    admission belongs to the already-matched patient.

    Does not create admissions automatically.
    """

    visit_number = patient.get("visit_number")

    if not patient_id:
        return {
            "status": "unmatched",
            "admission_id": None,
            "match_method": None,
            "match_details": {
                "reason": "patient_not_matched",
            },
        }

    if not visit_number:
        return {
            "status": "unmatched",
            "admission_id": None,
            "match_method": None,
            "match_details": {
                "reason": "missing_visit_number",
            },
        }

    query = """
        SELECT
            admission_id,
            patient_id,
            status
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

    # Never associate an observation with another patient's admission.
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

    if admission["status"] != "active":
        return {
            "status": "conflict",
            "admission_id": None,
            "match_method": None,
            "match_details": {
                "reason": "admission_not_active",
                "visit_number": visit_number,
                "admission_status": admission["status"],
            },
        }

    return {
        "status": "matched",
        "admission_id": admission["admission_id"],
        "match_method": "patient_and_encounter",
        "match_details": {
            "visit_number": visit_number,
        },
    }

async def match_location(
    connection,
    admission_id,
    patient,
    observed_at,
):
    """
    Match an HL7 patient location (PV1-3) against admission_locations.

    Uses:
      - admission_id
      - department / point of care
      - bed
      - optional room
      - optional facility
      - observation group timestamp

    Requires department and bed to avoid overly broad matches.

    Returns:
        {
            "status": "matched" | "unmatched" | "ambiguous",
            "admission_location_id": UUID | None,
            "match_details": dict
        }
    """

    if not admission_id:
        return {
            "status": "unmatched",
            "admission_location_id": None,
            "match_details": {
                "reason": "admission_not_matched",
            },
        }

    if not observed_at:
        return {
            "status": "unmatched",
            "admission_location_id": None,
            "match_details": {
                "reason": "missing_observation_timestamp",
            },
        }

    location = patient.get("patient_location_components") or {}

    def clean(value):
        if value is None:
            return None

        value = str(value).strip()
        return value or None

    department = clean(location.get("point_of_care"))
    room = clean(location.get("room"))
    bed = clean(location.get("bed"))
    facility = clean(location.get("facility"))

    # Department and bed are required for a sufficiently specific match.
    if not department or not bed:
        return {
            "status": "unmatched",
            "admission_location_id": None,
            "match_details": {
                "reason": "insufficient_location_components",
                "department": department,
                "room": room,
                "bed": bed,
                "facility": facility,
            },
        }

    query = """
        SELECT
            admission_location_id,
            facility_code,
            department_code,
            room_code,
            bed_code,
            start_at,
            end_at
        FROM admission_locations
        WHERE admission_id = $1
          AND start_at <= $2
          AND (
              end_at IS NULL
              OR $2 < end_at
          )
          AND department_code = $3
          AND bed_code = $4
          AND (
              $5::text IS NULL
              OR room_code = $5
          )
          AND (
              $6::text IS NULL
              OR facility_code = $6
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

    location_details = {
        "department": department,
        "room": room,
        "bed": bed,
        "facility": facility,
        "observed_at": observed_at.isoformat(),
    }

    if len(rows) == 0:
        return {
            "status": "unmatched",
            "admission_location_id": None,
            "match_details": {
                "reason": "location_not_found_at_observation_time",
                **location_details,
            },
        }

    if len(rows) > 1:
        return {
            "status": "ambiguous",
            "admission_location_id": None,
            "match_details": {
                "reason": "multiple_locations_match",
                **location_details,
            },
        }

    matched_location = rows[0]

    return {
        "status": "matched",
        "admission_location_id": matched_location[
            "admission_location_id"
        ],
        "match_details": {
            **location_details,
            "matched_location": {
                "facility_code": matched_location["facility_code"],
                "department_code": matched_location["department_code"],
                "room_code": matched_location["room_code"],
                "bed_code": matched_location["bed_code"],
                "start_at": matched_location["start_at"].isoformat(),
                "end_at": (
                    matched_location["end_at"].isoformat()
                    if matched_location["end_at"]
                    else None
                ),
            },
        },
    }

async def match_and_update_observation_groups(
    connection,
    observation_group_ids,
    patient,
):
    """
    Match patient, admission, and historical location
    for every observation group.

    The caller manages the database transaction.
    """

    patient_result = await match_patient(connection, patient)

    patient_id = patient_result["patient_id"]

    admission_result = await match_admission(
        connection,
        patient_id,
        patient,
    )

    # Determine patient/admission matching status.
    # Location matching is recorded separately.
    if admission_result["status"] == "conflict":
        match_status = "conflict"
        match_method = None

    elif patient_result["status"] == "ambiguous":
        match_status = "ambiguous"
        match_method = None

    elif admission_result["status"] == "ambiguous":
        match_status = "ambiguous"
        match_method = None

    elif (
        patient_result["status"] == "matched"
        and admission_result["status"] == "matched"
    ):
        match_status = "matched"
        match_method = "patient_and_encounter"

    else:
        match_status = "unmatched"
        match_method = "unmatched"

    resolved_patient_id = patient_id
    resolved_admission_id = admission_result["admission_id"]

    match_conflict = None

    if match_status == "conflict":
        match_conflict = admission_result["match_details"].get(
            "reason"
        )

    patient_admission_details = {
        "patient_match": {
            "status": patient_result["status"],
            "details": patient_result["match_details"],
        },
        "admission_match": {
            "status": admission_result["status"],
            "details": admission_result["match_details"],
        },
    }

    # Retrieve each group's timestamp before resolving its location.
    group_query = """
        SELECT group_observed_at
        FROM observation_groups
        WHERE observation_group_id = $1;
    """

    update_query = """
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

    updated_count = 0
    location_matches = []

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

        observed_at = group["group_observed_at"]

        location_result = await match_location(
            connection,
            resolved_admission_id,
            patient,
            observed_at,
        )

        resolved_location_id = location_result[
            "admission_location_id"
        ]

        # Store the matching results independently.
        match_details = {
            **patient_admission_details,
            "location_match": {
                "status": location_result["status"],
                "details": location_result["match_details"],
            },
        }

        result = await connection.execute(
            update_query,
            observation_group_id,
            resolved_patient_id,
            resolved_admission_id,
            resolved_location_id,
            match_status,
            match_method,
            match_conflict,
            json.dumps(match_details),
        )

        if result != "UPDATE 1":
            raise RuntimeError(
                "Failed to update observation group "
                f"{observation_group_id}: {result}"
            )

        updated_count += 1

        location_matches.append({
            "observation_group_id": observation_group_id,
            **location_result,
        })

    return {
        "patient_match": patient_result,
        "admission_match": admission_result,
        "location_matches": location_matches,
        "match_status": match_status,
        "match_method": match_method,
        "updated_group_count": updated_count,
    }