
import json

from app.config import (
    SIMRS_ASSIGNING_AUTHORITY,
    SIMRS_IDENTIFIER_TYPE,
)

from app.repositories.patient_repository import (
    find_patient_by_identifier,
    create_patient,
    create_patient_identifier,
    update_patient_demographics,
)


class PatientNotFoundError(Exception):
    pass


class PatientIdentityConflictError(Exception):
    pass


def get_patient_identity(patient):
    """
    Convert a SIMRS patient reference into the identifier
    structure used by CIS and the ORU matcher.
    """

    authority = SIMRS_ASSIGNING_AUTHORITY.strip()
    identifier_type = SIMRS_IDENTIFIER_TYPE.strip()

    if not authority or not identifier_type:
        raise RuntimeError(
            "SIMRS patient identity configuration is incomplete"
        )

    return {
        "identifier_value": patient.mrn,
        "assigning_authority": authority,
        "identifier_type": identifier_type,
    }


async def lock_patient_identity(
    connection,
    identity,
):
    """
    Serialize concurrent patient operations for the
    same identifier until the transaction ends.
    """

    if not connection.is_in_transaction():
        raise RuntimeError(
            "Patient operations require a database transaction"
        )

    lock_key = json.dumps(
        [
            identity["identifier_value"],
            identity["assigning_authority"],
            identity["identifier_type"],
        ],
        separators=(",", ":"),
    )

    await connection.execute(
        """
        SELECT pg_advisory_xact_lock(
            hashtextextended($1::text, 0)
        );
        """,
        lock_key,
    )


async def resolve_patient(
    connection,
    patient,
):
    """
    Resolve an existing patient without creating one.
    """

    identity = get_patient_identity(patient)

    existing = await find_patient_by_identifier(
        connection,
        **identity,
    )

    if existing is None:
        raise PatientNotFoundError(
            "Patient identifier was not found"
        )

    return existing


async def resolve_or_create_patient(
    connection,
    patient,
):
    """
    Resolve or create a patient for an ADMISSION event.

    The caller manages the transaction.
    """

    identity = get_patient_identity(patient)

    await lock_patient_identity(
        connection,
        identity,
    )

    existing = await find_patient_by_identifier(
        connection,
        **identity,
    )

    if existing is not None:

        # Do not silently overwrite conflicting identity
        # information during a subsequent admission.
        if (
            existing["date_of_birth"] is not None
            and existing["date_of_birth"] != patient.dob
        ):
            raise PatientIdentityConflictError(
                "Patient date of birth does not match "
                "the existing identifier"
            )

        return {
            **existing,
            "created": False,
        }

    patient_id = await create_patient(
        connection,
        display_name=patient.name,
        date_of_birth=patient.dob,
        administrative_sex=patient.sex,
    )

    await create_patient_identifier(
        connection,
        patient_id=patient_id,
        **identity,
    )

    return {
        "patient_id": patient_id,
        "display_name": patient.name,
        "date_of_birth": patient.dob,
        "administrative_sex": patient.sex,
        **identity,
        "created": True,
    }


async def apply_patient_update(
    connection,
    patient,
):
    """
    Apply an explicit PATIENT_UPDATE event.

    Only supplied, non-null demographic fields are updated.
    """

    identity = get_patient_identity(patient)

    await lock_patient_identity(
        connection,
        identity,
    )

    existing = await resolve_patient(
        connection,
        patient,
    )

    updated = await update_patient_demographics(
        connection,
        patient_id=existing["patient_id"],
        display_name=patient.name,
        date_of_birth=patient.dob,
        administrative_sex=patient.sex,
    )

    return {
        **updated,
        **identity,
        "created": False,
    }
