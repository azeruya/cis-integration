
async def find_admission_by_visit(
    connection,
    source_system,
    facility_code,
    visit_number,
):
    """
    Resolve an admission using its scoped external visit ID.
    """

    row = await connection.fetchrow(
        """
        SELECT
            admission_id,
            patient_id,
            external_visit_id,
            status,
            admitted_at,
            discharged_at,
            source_system,
            facility_code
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


async def create_admission(
    connection,
    patient_id,
    visit_number,
    admitted_at,
    source_system,
    facility_code,
):
    """
    Create a canonical hospital admission.
    """

    row = await connection.fetchrow(
        """
        INSERT INTO admissions (
            patient_id,
            external_visit_id,
            status,
            admitted_at,
            source_system,
            facility_code
        )
        VALUES ($1, $2, 'active', $3, $4, $5)
        RETURNING
            admission_id,
            patient_id,
            external_visit_id,
            status,
            admitted_at,
            discharged_at,
            source_system,
            facility_code;
        """,
        patient_id,
        visit_number,
        admitted_at,
        source_system,
        facility_code,
    )

    return dict(row)


async def discharge_admission(
    connection,
    admission_id,
    discharged_at,
):
    """
    Close an active hospital admission.
    """

    row = await connection.fetchrow(
        """
        UPDATE admissions
        SET
            status = 'discharged',
            discharged_at = $2,
            updated_at = NOW()
        WHERE admission_id = $1
          AND status = 'active'
          AND admitted_at < $2
        RETURNING
            admission_id,
            patient_id,
            external_visit_id,
            status,
            admitted_at,
            discharged_at,
            source_system,
            facility_code;
        """,
        admission_id,
        discharged_at,
    )

    if row is None:
        raise RuntimeError(
            "Failed to discharge admission"
        )

    return dict(row)
