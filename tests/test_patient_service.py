
import asyncio
import os

from uuid import uuid4

import pytest

from app.api.schemas.adt import (
    PatientDemographics,
    PatientReference,
    PatientUpdate,
)

from app.database.connection import (
    connect_to_db,
    close_db_connection,
    get_db_pool,
)

from app.services.patient_service import (
    resolve_patient,
    resolve_or_create_patient,
    apply_patient_update,
    PatientNotFoundError,
    PatientIdentityConflictError,
)

from app.integration.patient_matching import match_patient


@pytest.fixture(autouse=True)
def configure_identity(monkeypatch):

    monkeypatch.setattr(
        "app.services.patient_service.SIMRS_ASSIGNING_AUTHORITY",
        "CIS_TEST",
    )

    monkeypatch.setattr(
        "app.services.patient_service.SIMRS_IDENTIFIER_TYPE",
        "PI",
    )


@pytest.fixture
def patient():

    return PatientDemographics(
        mrn=f"TEST-MRN-{uuid4().hex}",
        name="Test Patient",
        dob="1980-05-20",
        sex="M",
    )


def db_test(test_function):

    if os.getenv("CIS_RUN_DB_TESTS") != "1":
        pytest.skip(
            "Set CIS_RUN_DB_TESTS=1 to run database tests"
        )

    async def run():

        await connect_to_db()

        try:
            pool = await get_db_pool()

            async with pool.acquire() as connection:

                transaction = connection.transaction()

                await transaction.start()

                try:
                    await test_function(connection)

                finally:
                    await transaction.rollback()

        finally:
            await close_db_connection()

    asyncio.run(run())


# ---------------------------------------------------------
# Patient creation
# ---------------------------------------------------------

def test_create_patient(patient):

    async def scenario(connection):

        result = await resolve_or_create_patient(
            connection,
            patient,
        )

        assert result["created"] is True
        assert result["patient_id"] is not None

        record = await connection.fetchrow(
            """
            SELECT *
            FROM patients
            WHERE patient_id = $1;
            """,
            result["patient_id"],
        )

        assert record["display_name"] == patient.name
        assert record["date_of_birth"] == patient.dob
        assert record["administrative_sex"] == patient.sex

        identifier = await connection.fetchrow(
            """
            SELECT *
            FROM patient_identifiers
            WHERE patient_id = $1;
            """,
            result["patient_id"],
        )

        assert identifier["identifier_value"] == patient.mrn
        assert identifier["assigning_authority"] == "CIS_TEST"
        assert identifier["identifier_type"] == "PI"
        assert identifier["is_primary"] is True

    db_test(scenario)


def test_reuse_existing_patient(patient):

    async def scenario(connection):

        first = await resolve_or_create_patient(
            connection,
            patient,
        )

        second = await resolve_or_create_patient(
            connection,
            patient,
        )

        assert first["created"] is True
        assert second["created"] is False

        assert first["patient_id"] == second["patient_id"]

        count = await connection.fetchval(
            """
            SELECT COUNT(*)
            FROM patient_identifiers
            WHERE identifier_value = $1
              AND assigning_authority = 'CIS_TEST'
              AND identifier_type = 'PI';
            """,
            patient.mrn,
        )

        assert count == 1

    db_test(scenario)


def test_different_mrn_creates_different_patient(patient):

    async def scenario(connection):

        another_patient = patient.model_copy(
            update={
                "mrn": f"TEST-MRN-{uuid4().hex}",
            }
        )

        first = await resolve_or_create_patient(
            connection,
            patient,
        )

        second = await resolve_or_create_patient(
            connection,
            another_patient,
        )

        assert first["patient_id"] != second["patient_id"]

    db_test(scenario)


# ---------------------------------------------------------
# Patient resolution
# ---------------------------------------------------------

def test_resolve_existing_patient(patient):

    async def scenario(connection):

        created = await resolve_or_create_patient(
            connection,
            patient,
        )

        resolved = await resolve_patient(
            connection,
            PatientReference(mrn=patient.mrn),
        )

        assert (
            created["patient_id"]
            == resolved["patient_id"]
        )

    db_test(scenario)


def test_resolve_unknown_patient(patient):

    async def scenario(connection):

        with pytest.raises(PatientNotFoundError):

            await resolve_patient(
                connection,
                PatientReference(mrn=patient.mrn),
            )

    db_test(scenario)


# ---------------------------------------------------------
# Patient demographic updates
# ---------------------------------------------------------

def test_partial_patient_update(patient):

    async def scenario(connection):

        created = await resolve_or_create_patient(
            connection,
            patient,
        )

        updated = await apply_patient_update(
            connection,
            PatientUpdate(
                mrn=patient.mrn,
                name="Updated Test Patient",
            ),
        )

        assert (
            updated["patient_id"]
            == created["patient_id"]
        )

        assert updated["display_name"] == (
            "Updated Test Patient"
        )

        assert updated["date_of_birth"] == patient.dob
        assert updated["administrative_sex"] == patient.sex

    db_test(scenario)


def test_update_unknown_patient(patient):

    async def scenario(connection):

        with pytest.raises(PatientNotFoundError):

            await apply_patient_update(
                connection,
                PatientUpdate(
                    mrn=patient.mrn,
                    name="Updated Test Patient",
                ),
            )

    db_test(scenario)


def test_conflicting_date_of_birth(patient):

    async def scenario(connection):

        await resolve_or_create_patient(
            connection,
            patient,
        )

        conflicting = PatientDemographics(
            mrn=patient.mrn,
            name=patient.name,
            dob="1990-01-01",
            sex=patient.sex,
        )

        with pytest.raises(PatientIdentityConflictError):

            await resolve_or_create_patient(
                connection,
                conflicting,
            )

        existing = await resolve_patient(
            connection,
            PatientReference(mrn=patient.mrn),
        )

        assert existing["date_of_birth"] == patient.dob

    db_test(scenario)


# ---------------------------------------------------------
# Compatibility with the existing ORU matcher
# ---------------------------------------------------------

def test_adt_patient_matches_oru_identity(patient):

    async def scenario(connection):

        created = await resolve_or_create_patient(
            connection,
            patient,
        )

        oru_patient = {
            "patient_id": (
                f"{patient.mrn}^^^CIS_TEST^PI"
            ),
            "patient_identifier": {
                "id": patient.mrn,
                "assigning_authority": "CIS_TEST",
                "identifier_type_code": "PI",
            },
        }

        matched = await match_patient(
            connection,
            oru_patient,
        )

        assert matched["status"] == "matched"

        assert matched["patient_id"] == (
            created["patient_id"]
        )

        assert matched["match_method"] == "pid3_exact"

    db_test(scenario)
