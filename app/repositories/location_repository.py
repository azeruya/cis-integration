
async def find_current_location(
    connection,
    admission_id,
):
    """
    Find the currently open location for an admission.
    """

    row = await connection.fetchrow(
        """
        SELECT *
        FROM admission_locations
        WHERE admission_id = $1
          AND end_at IS NULL;
        """,
        admission_id,
    )

    return dict(row) if row is not None else None


async def find_location_conflicts(
    connection,
    facility_code,
    department_code,
    room_code,
    bed_code,
    start_at,
):
    """
    Find overlapping assignments to the requested bed.

    A missing room code is treated conservatively as
    a potential match.
    """

    rows = await connection.fetch(
        """
        SELECT
            admission_location_id,
            admission_id,
            facility_code,
            department_code,
            room_code,
            bed_code,
            start_at,
            end_at
        FROM admission_locations
        WHERE facility_code = $1
          AND department_code = $2
          AND bed_code = $4
          AND (
              room_code IS NULL
              OR $3::text IS NULL
              OR room_code = $3
          )
          AND tstzrange(
              start_at,
              COALESCE(
                  end_at,
                  'infinity'::timestamptz
              ),
              '[)'
          ) && tstzrange(
              $5::timestamptz,
              'infinity'::timestamptz,
              '[)'
          );
        """,
        facility_code,
        department_code,
        room_code,
        bed_code,
        start_at,
    )

    return [dict(row) for row in rows]


async def create_admission_location(
    connection,
    admission_id,
    facility_code,
    department_code,
    room_code,
    bed_code,
    start_at,
    source_system,
    *,
    department_name=None,
    room_name=None,
    bed_name=None,
):
    """
    Create an open-ended historical location record.

    Location codes define canonical identity.

    Optional names are descriptive metadata
    supplied by the source system.
    """

    row = await connection.fetchrow(
        """
        INSERT INTO admission_locations (
            admission_id,
            facility_code,
            department_code,
            room_code,
            bed_code,
            start_at,
            source_system,
            department_name,
            room_name,
            bed_name
        )
        VALUES (
            $1, $2, $3, $4, $5,
            $6, $7, $8, $9, $10
        )
        RETURNING *;
        """,
        admission_id,
        facility_code,
        department_code,
        room_code,
        bed_code,
        start_at,
        source_system,
        department_name,
        room_name,
        bed_name,
    )

    return dict(row)


async def close_admission_location(
    connection,
    admission_location_id,
    end_at,
):
    """
    Close an existing open location assignment.
    Preserve the historical record.
    """

    row = await connection.fetchrow(
        """
        UPDATE admission_locations
        SET end_at = $2
        WHERE admission_location_id = $1
          AND end_at IS NULL
          AND start_at < $2
        RETURNING *;
        """,
        admission_location_id,
        end_at,
    )

    if row is None:
        raise RuntimeError(
            "Failed to close admission location"
        )

    return dict(row)
