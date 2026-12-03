
import asyncio
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from app.database.connection import (
    connect_to_db,
    close_db_connection,
    get_db_pool,
)
from app.integration.parser import parse_hl7_message
from app.integration.handlers.oru_handler import handle_oru
from app.integration.patient_matching import match_location


async def main():
    test_id = uuid4().hex

    mrn = f"TEST-MRN-{test_id}"
    visit_number = f"TEST-VISIT-{test_id}"
    message_control_id = f"LOCATION-{test_id}"

    patient_id = None
    admission_id = None
    pool = None

    await connect_to_db()

    try:
        pool = await get_db_pool()

        # -------------------------------------------------
        # 1. Create test patient and admission
        # -------------------------------------------------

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
                    VALUES ($1, $2, 'active', $3, 'CIS_TEST')
                    RETURNING admission_id;
                    """,
                    patient_id,
                    visit_number,
                    datetime(
                        2019, 5, 21, 13, 37, 15,
                        tzinfo=timezone(timedelta(hours=8)),
                    ),
                )

        print("Test patient created:", patient_id)
        print("Test admission created:", admission_id)

        # -------------------------------------------------
        # 2. Define historical location timestamps
        # -------------------------------------------------

        observed_at = datetime(
            2019, 5, 21, 15, 37, 15,
            tzinfo=timezone(timedelta(hours=8)),
        )

        transfer_at = observed_at - timedelta(minutes=30)
        first_location_start = observed_at - timedelta(hours=2)

        print("\nObservation timestamp:", observed_at)
        print("Transfer timestamp:", transfer_at)

        # -------------------------------------------------
        # 3. Insert two historical location records
        # -------------------------------------------------

        async with pool.acquire() as connection:
            async with connection.transaction():

                bed_01_id = await connection.fetchval(
                    """
                    INSERT INTO admission_locations (
                        admission_id,
                        facility_code,
                        department_code,
                        room_code,
                        bed_code,
                        start_at,
                        end_at,
                        source_system
                    )
                    VALUES (
                        $1, 'Facility', 'Department',
                        'Room', 'Bed01',
                        $2, $3, 'CIS_TEST'
                    )
                    RETURNING admission_location_id;
                    """,
                    admission_id,
                    first_location_start,
                    transfer_at,
                )

                bed_03_id = await connection.fetchval(
                    """
                    INSERT INTO admission_locations (
                        admission_id,
                        facility_code,
                        department_code,
                        room_code,
                        bed_code,
                        start_at,
                        end_at,
                        source_system
                    )
                    VALUES (
                        $1, 'Facility', 'Department',
                        'Room', 'Bed03',
                        $2, NULL, 'CIS_TEST'
                    )
                    RETURNING admission_location_id;
                    """,
                    admission_id,
                    transfer_at,
                )

        print("\nBed 01 location:", bed_01_id)
        print("Bed 03 location:", bed_03_id)

        # -------------------------------------------------
        # 4. Prepare the actual HL7 fixture
        # -------------------------------------------------

        raw_message = Path(
            "sample_messages/manual_oru_results.hl7"
        ).read_text()

        raw_message = raw_message.replace(
            "\r\n", "\r"
        ).replace("\n", "\r")

        segments = raw_message.split("\r")
        msh_fields = segments[0].split("|")

        if msh_fields[0] != "MSH" or len(msh_fields) <= 9:
            raise ValueError("Invalid MSH segment")

        msh_fields[9] = message_control_id
        segments[0] = "|".join(msh_fields)

        raw_message = "\r".join(segments)

        # Replace fixture patient identifier.
        raw_message = raw_message.replace(
            "PatientID^^^Hospital^PI",
            f"{mrn}^^^CIS_TEST^PI",
        )

        # Replace fixture visit number.
        raw_message = raw_message.replace(
            "VisitNumber",
            visit_number,
        )

        # Set PV1-3 to the new location: Bed03.
        segments = raw_message.split("\r")

        pv1_found = False

        for index, segment in enumerate(segments):
            if segment.startswith("PV1|"):
                fields = segment.split("|")

                if len(fields) <= 3:
                    raise ValueError("PV1 segment has no PV1-3 field")

                fields[3] = "Department^Room^Bed03^Facility"
                segments[index] = "|".join(fields)
                pv1_found = True
                break

        if not pv1_found:
            raise ValueError("PV1 segment not found in fixture")

        raw_message = "\r".join(segments)

        # Parse the modified HL7 message.
        parsed_data = parse_hl7_message(raw_message)
        patient = parsed_data["patient"]

        print("\nParsed location:")
        print(patient.get("patient_location_components"))

        # Verify the fixture actually contains Bed03.
        assert (
            patient["patient_location_components"]["bed"]
            == "Bed03"
        )

        # -------------------------------------------------
        # 5. Test location matching directly
        # -------------------------------------------------

        async with pool.acquire() as connection:

            # Before transfer: Bed01
            before_patient = dict(patient)
            before_patient["patient_location_components"] = {
                **patient["patient_location_components"],
                "bed": "Bed01",
            }

            before_transfer = await match_location(
                connection,
                admission_id,
                before_patient,
                transfer_at - timedelta(minutes=1),
            )

            print("\nBefore transfer:", before_transfer)

            assert before_transfer["status"] == "matched"
            assert (
                before_transfer["admission_location_id"]
                == bed_01_id
            )

            # Exactly at transfer: Bed03
            at_transfer = await match_location(
                connection,
                admission_id,
                patient,
                transfer_at,
            )

            print("\nAt transfer:", at_transfer)

            assert at_transfer["status"] == "matched"
            assert (
                at_transfer["admission_location_id"]
                == bed_03_id
            )

            # After transfer: Bed03
            after_transfer = await match_location(
                connection,
                admission_id,
                patient,
                observed_at,
            )

            print("\nAfter transfer:", after_transfer)

            assert after_transfer["status"] == "matched"
            assert (
                after_transfer["admission_location_id"]
                == bed_03_id
            )

        print("\nDirect historical location matching passed!")

        # -------------------------------------------------
        # 6. Submit through the actual ORU handler
        # -------------------------------------------------

        result = await handle_oru(
            parsed_data,
            raw_message,
        )

        print("\nHandler result:", result)

        assert result["status"] == "processed"
        assert result["observation_group_count"] == 1
        assert result["observation_count"] == 20

        location_matches = result["matching"]["location_matches"]

        assert len(location_matches) == 1
        assert location_matches[0]["status"] == "matched"
        assert (
            location_matches[0]["admission_location_id"]
            == bed_03_id
        )

        # -------------------------------------------------
        # 7. Verify persisted location matching
        # -------------------------------------------------

        async with pool.acquire() as connection:

            group = await connection.fetchrow(
                """
                SELECT
                    resolved_patient_id,
                    resolved_admission_id,
                    resolved_admission_location_id,
                    match_status,
                    match_method,
                    match_details
                FROM observation_groups
                WHERE integration_message_id = (
                    SELECT integration_message_id
                    FROM integration_messages
                    WHERE message_control_id = $1
                      AND direction = 'inbound'
                );
                """,
                message_control_id,
            )

        assert group is not None
        assert group["resolved_patient_id"] == patient_id
        assert group["resolved_admission_id"] == admission_id
        assert (
            group["resolved_admission_location_id"]
            == bed_03_id
        )
        assert group["match_status"] == "matched"
        assert group["match_method"] == "patient_and_encounter"

        print("\nPersisted matching result:")
        print("Patient ID:", group["resolved_patient_id"])
        print("Admission ID:", group["resolved_admission_id"])
        print(
            "Location ID:",
            group["resolved_admission_location_id"],
        )
        print("Match status:", group["match_status"])
        print("Match method:", group["match_method"])
        print("Match details:", group["match_details"])

        print("\nHistorical location matching test passed!")

    finally:
        # -------------------------------------------------
        # 8. Clean up test records
        # -------------------------------------------------

        if pool is not None:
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

                        ids = [
                            row["observation_group_id"]
                            for row in group_ids
                        ]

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
                            DELETE FROM admission_locations
                            WHERE admission_id = $1;
                            """,
                            admission_id,
                        )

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
