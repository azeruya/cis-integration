
from app.api.schemas.adt import ADTEvent

from app.database.connection import get_db_pool

from app.repositories.adt_event_repository import (
    register_adt_event,
    mark_adt_event_processing,
    mark_adt_event_processed,
    find_latest_demographic_event,
)

from app.services.patient_service import (
    get_patient_identity,
    lock_patient_identity,
    resolve_patient,
    resolve_or_create_patient,
    apply_patient_update,
)

from app.services.admission_service import (
    create_initial_admission,
    transfer_admission,
    process_discharge,
    EventTimeConflictError,
)

from app.services.outbox_service import (
    enqueue_adt_message,
)


# ---------------------------------------------------------
# ADT processing exceptions
# ---------------------------------------------------------

class ADTEventConflictError(Exception):
    pass


class ADTEventStateError(Exception):
    pass


# ---------------------------------------------------------
# Event ordering
# ---------------------------------------------------------

async def validate_demographic_event_order(
    connection,
    patient_id,
    event,
):
    """
    Prevent older or ambiguously ordered demographic
    updates from overwriting newer patient information.
    """

    latest = await find_latest_demographic_event(
        connection,
        patient_id,
    )

    if latest is None:
        return

    if event.occurred_at <= latest["occurred_at"]:
        raise EventTimeConflictError(
            "Demographic event is older than or "
            "equal to the latest processed "
            "demographic event"
        )


# ---------------------------------------------------------
# Transactional ADT processing
# ---------------------------------------------------------

async def process_adt_event(
    connection,
    event: ADTEvent,
):
    """
    Process one validated ADT event atomically.

    The caller must provide a connection with an
    active database transaction.

    This function does not commit independently.
    """

    if not connection.is_in_transaction():
        raise RuntimeError(
            "ADT processing requires a database transaction"
        )

    # -----------------------------------------------------
    # 1. Register event and check idempotency
    # -----------------------------------------------------

    registered = await register_adt_event(
        connection,
        event,
    )

    adt_event_id = registered["adt_event_id"]

    if registered["status"] == "conflict":
        raise ADTEventConflictError(
            "Event ID was reused with a different payload"
        )

    if registered["status"] == "duplicate":

        if registered["processing_status"] != "processed":
            raise ADTEventStateError(
                "Existing event is not fully processed"
            )

        return {
            "status": "duplicate",
            "persisted": True,
            "event_id": event.event_id,
            "event_type": event.event_type,
            "adt_event_id": adt_event_id,
            "patient_id": registered["patient_id"],
            "admission_id": registered["admission_id"],
        }

    if registered["status"] != "new":
        raise RuntimeError(
            "Unexpected ADT registration result"
        )

    await mark_adt_event_processing(
        connection,
        adt_event_id,
    )

    # -----------------------------------------------------
    # 2. Lock patient identity
    # -----------------------------------------------------

    identity = get_patient_identity(
        event.data.patient,
    )

    await lock_patient_identity(
        connection,
        identity,
    )

    admission = None
    location = None
    previous_location = None

    # -----------------------------------------------------
    # 3. Dispatch the event to the appropriate service
    # -----------------------------------------------------

    if event.event_type == "ADMISSION":

        patient = await resolve_or_create_patient(
            connection,
            event.data.patient,
        )

        result = await create_initial_admission(
            connection,
            patient["patient_id"],
            event,
        )

        admission = result["admission"]
        location = result["location"]

    elif event.event_type == "TRANSFER":

        patient = await resolve_patient(
            connection,
            event.data.patient,
        )

        result = await transfer_admission(
            connection,
            patient["patient_id"],
            event,
        )

        admission = result["admission"]
        location = result["location"]
        previous_location = result["previous_location"]

    elif event.event_type == "DISCHARGE":

        patient = await resolve_patient(
            connection,
            event.data.patient,
        )

        result = await process_discharge(
            connection,
            patient["patient_id"],
            event,
        )

        admission = result["admission"]
        location = result["location"]

    elif event.event_type == "PATIENT_UPDATE":

        existing = await resolve_patient(
            connection,
            event.data.patient,
        )

        await validate_demographic_event_order(
            connection,
            existing["patient_id"],
            event,
        )

        patient = await apply_patient_update(
            connection,
            event.data.patient,
        )

    else:
        raise ValueError(
            "Unsupported ADT event type"
        )

    # -----------------------------------------------------
    # 4. Create immutable outbound event snapshot
    # -----------------------------------------------------

    outbox = await enqueue_adt_message(
        connection,
        adt_event_id=adt_event_id,
        event=event,
        patient=patient,
        admission=admission,
        location=location,
        previous_location=previous_location,
    )

    admission_id = (
        admission["admission_id"]
        if admission is not None
        else None
    )

    # -----------------------------------------------------
    # 5. Mark event successfully processed
    # -----------------------------------------------------

    await mark_adt_event_processed(
        connection,
        adt_event_id,
        patient_id=patient["patient_id"],
        admission_id=admission_id,
    )

    # -----------------------------------------------------
    # 6. Return processing result
    # -----------------------------------------------------

    return {
        "status": "accepted",
        "persisted": True,
        "event_id": event.event_id,
        "event_type": event.event_type,
        "adt_event_id": adt_event_id,
        "patient_id": patient["patient_id"],
        "admission_id": admission_id,
        "outbox_id": outbox["outbox_id"],
        "delivery_status": outbox["status"],
    }


# ---------------------------------------------------------
# Public service entry point
# ---------------------------------------------------------

async def handle_adt_event(event: ADTEvent):
    """
    Public entry point for the API.

    Owns the database connection and transaction.

    The result is returned to the caller only after
    the transaction has successfully committed.
    """

    pool = await get_db_pool()

    async with pool.acquire() as connection:

        async with connection.transaction(
            isolation="read_committed",
        ):

            result = await process_adt_event(
                connection,
                event,
            )

    return result
