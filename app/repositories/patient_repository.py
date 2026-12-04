
async def find_patient_by_identifier(
    connection,
    identifier_value,
    assigning_authority,
    identifier_type,
):
    """
    Resolve a patient using the same identifier components
    as the existing ORU matching implementation.
    """

    rows = await connection.fetch(
        """
        SELECT
            p.patient_id,
            p.display_name,
            p.date_of_birth,
            p.administrative_sex,
            pi.identifier_value,
            pi.assigning_authority,
            pi.identifier_type
        FROM patient_identifiers pi
        JOIN patients p
          ON p.patient_id = pi.patient_id
        WHERE pi.identifier_value = $1
          AND pi.assigning_authority = $2
          AND pi.identifier_type = $3
        LIMIT 2;
        """,
        identifier_value,
        assigning_authority,
        identifier_type,
    )

    if len(rows) > 1:
        raise RuntimeError(
            "Multiple patients match the same identifier"
        )

    if not rows:
        return None

    return dict(rows[0])


async def create_patient(
    connection,
    display_name,
    date_of_birth,
    administrative_sex,
):
    """
    Create a canonical CIS patient record.
    """

    return await connection.fetchval(
        """
        INSERT INTO patients (
            display_name,
            date_of_birth,
            administrative_sex
        )
        VALUES ($1, $2, $3)
        RETURNING patient_id;
        """,
        display_name,
        date_of_birth,
        administrative_sex,
    )


async def create_patient_identifier(
    connection,
    patient_id,
    identifier_value,
    assigning_authority,
    identifier_type,
):
    """
    Associate an external patient identifier with
    a canonical CIS patient.
    """

    return await connection.fetchval(
        """
        INSERT INTO patient_identifiers (
            patient_id,
            identifier_value,
            assigning_authority,
            identifier_type,
            is_primary
        )
        VALUES ($1, $2, $3, $4, TRUE)
        RETURNING patient_identifier_id;
        """,
        patient_id,
        identifier_value,
        assigning_authority,
        identifier_type,
    )


async def update_patient_demographics(
    connection,
    patient_id,
    display_name=None,
    date_of_birth=None,
    administrative_sex=None,
):
    """
    Update supplied demographic fields.
    None means preserve the existing value.
    """

    row = await connection.fetchrow(
        """
        UPDATE patients
        SET
            display_name = COALESCE(
                $2, display_name
            ),
            date_of_birth = COALESCE(
                $3, date_of_birth
            ),
            administrative_sex = COALESCE(
                $4, administrative_sex
            ),
            updated_at = NOW()
        WHERE patient_id = $1
        RETURNING
            patient_id,
            display_name,
            date_of_birth,
            administrative_sex;
        """,
        patient_id,
        display_name,
        date_of_birth,
        administrative_sex,
    )

    if row is None:
        raise RuntimeError(
            "Patient demographic update failed"
        )

    return dict(row)
