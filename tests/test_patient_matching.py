
import asyncio
from pathlib import Path
from uuid import uuid4

from app.database.connection import (
    connect_to_db,
    close_db_connection,
    get_db_pool,
)
from app.integration.parser import parse_hl7_message
from app.integration.handlers.oru_handler import handle_oru


async def main():
    test_id = uuid4().hex

    mrn = f"TEST-MRN-{test_id}"
    visit_number = f"TEST-VISIT-{test_id}"
    message_control_id = f"MATCH-{test_id}"

    patient_id = None
    admission_id = None

    await connect_to_db()

    try:
        pool = await get_db_pool()

        # 1. Create a test patient and admission.
        async with pool.acquire() as connection:
            async with connection.transaction():

                patient_id = await connection.fetchval(
                    """
                    INSERT INTO patients (display_name)
                    VALUES ($1)
                    RETURNING patient_id;
                    """,
                    f"Test Patient {test_id}",
                )

                await connection.execute(
                    """
                    INSERT INTO patient_identifiers (
                        patient_id,
                        identifier_value,
                        assigning_authority,
                        identifier_type,
                        is_primary
                    )
                    VALUES ($1, $2, $3, $4, TRUE);
                    """,
                    patient_id,
                    mrn,
                    "CIS_TEST",
                    "PI",
                )

                admission_id = await connection.fetchval(
                    """
                    INSERT INTO admissions (
                        patient_id,
                        external_visit_id,
                        status,
                        admitted_at,
                        source_system
                    )
                    VALUES (
                        $1, $2, 'active',
                        '2000-01-01T00:00:00+00:00'::timestamptz,
                        'CIS_TEST'
                    )
                    RETURNING admission_id;
                    """,
                    patient_id,
                    visit_number,
                )

        print("Test patient created:", patient_id)
        print("Test admission created:", admission_id)

        # 2. Read the existing Mindray ORU fixture.
        raw_message = Path(
            "sample_messages/manual_oru_results.hl7"
        ).read_text()

        raw_message = raw_message.replace(
            "\r\n", "\r"
        ).replace("\n", "\r")

        # 3. Replace MSH-10 with a unique control ID.
        segments = raw_message.split("\r")
        msh_fields = segments[0].split("|")

        if msh_fields[0] != "MSH" or len(msh_fields) <= 9:
            raise ValueError("Invalid MSH segment")

        msh_fields[9] = message_control_id
        segments[0] = "|".join(msh_fields)

        raw_message = "\r".join(segments)

        # 4. Replace the fixture's placeholder patient identifiers.
        raw_message = raw_message.replace(
            "PatientID^^^Hospital^PI",
            f"{mrn}^^^CIS_TEST^PI",
        )

        raw_message = raw_message.replace(
            "VisitNumber",
            visit_number,
        )

        # 5. Parse and submit through the actual ORU handler.
        parsed_data = parse_hl7_message(raw_message)

        result = await handle_oru(parsed_data, raw_message)

        print("\nHandler result:", result)

        assert result["status"] == "processed"
        assert result["observation_group_count"] == 1
        assert result["observation_count"] == 20

        # 6. Verify the persisted matching result.
        async with pool.acquire() as connection:
            group = await connection.fetchrow(
                """
                SELECT
                    resolved_patient_id,
                    resolved_admission_id,
                    match_status,
                    match_method,
                    match_conflict,
                    match_details
                FROM observation_groups
                WHERE integration_message_id = $1;
                """,
                result["message_id"],
            )

        assert group is not None
        assert group["resolved_patient_id"] == patient_id
        assert group["resolved_admission_id"] == admission_id
        assert group["match_status"] == "matched"
        assert group["match_method"] == "patient_and_encounter"
        assert group["match_conflict"] is None

        print("\nPersisted matching result:")
        print("Patient ID:", group["resolved_patient_id"])
        print("Admission ID:", group["resolved_admission_id"])
        print("Match status:", group["match_status"])
        print("Match method:", group["match_method"])
        print("Match details:", group["match_details"])

        print("\nPatient and admission matching test passed!")

    finally:
        # 7. Remove only the records created by this test.
        async with pool.acquire() as connection:
            async with connection.transaction():

                message_id = await connection.fetchval(
                    """
                    SELECT integration_message_id
                    FROM integration_messages
                    WHERE message_control_id = $1
                      AND direction = 'inbound';
                    """,
                    message_control_id,
                )

                if message_id:
                    group_ids = await connection.fetch(
                        """
                        SELECT observation_group_id
                        FROM observation_groups
                        WHERE integration_message_id = $1;
                        """,
                        message_id,
                    )

                    ids = [row["observation_group_id"] for row in group_ids]

                    if ids:
                        await connection.execute(
                            """
                            DELETE FROM observations
                            WHERE observation_group_id = ANY($1::uuid[]);
                            """,
                            ids,
                        )

                    await connection.execute(
                        """
                        DELETE FROM observation_groups
                        WHERE integration_message_id = $1;
                        """,
                        message_id,
                    )

                    await connection.execute(
                        """
                        DELETE FROM integration_messages
                        WHERE integration_message_id = $1;
                        """,
                        message_id,
                    )

                if admission_id:
                    await connection.execute(
                        """
                        DELETE FROM admissions
                        WHERE admission_id = $1;
                        """,
                        admission_id,
                    )

                if patient_id:
                    await connection.execute(
                        """
                        DELETE FROM patient_identifiers
                        WHERE patient_id = $1;
                        """,
                        patient_id,
                    )

                    await connection.execute(
                        """
                        DELETE FROM patients
                        WHERE patient_id = $1;
                        """,
                        patient_id,
                    )

        print("\nTest records cleaned up.")

        await close_db_connection()


if __name__ == "__main__":
    asyncio.run(main())
