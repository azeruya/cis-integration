
import json

from app.repositories.admission_repository import (
    find_admission_by_visit,
    create_admission,
    discharge_admission,
)

from app.repositories.location_repository import (
    find_current_location,
    find_location_conflicts,
    create_admission_location,
    close_admission_location,
)



class AdmissionNotFoundError(Exception):
    pass


class AdmissionConflictError(Exception):
    pass


class LocationConflictError(Exception):
    pass


async def lock_admission_identity(
    connection,
    source_system,
    facility_code,
    visit_number,
):
    """
    Serialize operations for the same external visit.
    """

    if not connection.is_in_transaction():
        raise RuntimeError(
            "Admission operations require a transaction"
        )

    lock_key = json.dumps(
        [
            "admission",
            source_system,
            facility_code,
            visit_number,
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


async def lock_location_identity(
    connection,
    facility_code,
    department_code,
    bed_code,
):
    """
    Serialize operations affecting the same bed code.

    Room is deliberately omitted from the lock key
    because missing room codes may overlap with
    explicitly specified rooms.
    """

    if not connection.is_in_transaction():
        raise RuntimeError(
            "Location operations require a transaction"
        )

    lock_key = json.dumps(
        [
            "location",
            facility_code,
            department_code,
            bed_code,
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


async def resolve_admission(
    connection,
    patient_id,
    source_system,
    facility_code,
    visit_number,
):
    """
    Resolve an existing admission and verify that
    it belongs to the specified patient.
    """

    admission = await find_admission_by_visit(
        connection,
        source_system,
        facility_code,
        visit_number,
    )

    if admission is None:
        raise AdmissionNotFoundError(
            "Admission was not found"
        )

    if admission["patient_id"] != patient_id:
        raise AdmissionConflictError(
            "Visit number belongs to another patient"
        )

    return admission


async def create_initial_admission(
    connection,
    patient_id,
    event,
):
    """
    Process the admission and initial location
    components of an ADMISSION event.

    The caller owns the transaction.
    """

    if event.event_type != "ADMISSION":
        raise ValueError(
            "Expected an ADMISSION event"
        )

    admission_data = event.data.admission
    location_data = event.data.location

    visit_number = admission_data.visit_number

    await lock_admission_identity(
        connection,
        event.source_system,
        event.facility_code,
        visit_number,
    )

    existing = await find_admission_by_visit(
        connection,
        event.source_system,
        event.facility_code,
        visit_number,
    )

    if existing is not None:

        if existing["patient_id"] != patient_id:
            raise AdmissionConflictError(
                "Visit number belongs to another patient"
            )

        raise AdmissionConflictError(
            "Admission already exists for this visit"
        )

    await lock_location_identity(
        connection,
        event.facility_code,
        location_data.department_code,
        location_data.bed_code,
    )

    conflicts = await find_location_conflicts(
        connection,
        facility_code=event.facility_code,
        department_code=location_data.department_code,
        room_code=location_data.room_code,
        bed_code=location_data.bed_code,
        start_at=admission_data.admitted_at,
    )

    if conflicts:
        raise LocationConflictError(
            "Requested bed has an overlapping assignment"
        )

    admission = await create_admission(
        connection,
        patient_id=patient_id,
        visit_number=visit_number,
        admitted_at=admission_data.admitted_at,
        source_system=event.source_system,
        facility_code=event.facility_code,
    )

    location = await create_admission_location(
        connection,
        admission_id=admission["admission_id"],
        facility_code=event.facility_code,
        department_code=location_data.department_code,
        room_code=location_data.room_code,
        bed_code=location_data.bed_code,
        start_at=admission_data.admitted_at,
        source_system=event.source_system,
        department_name=location_data.department_name,
        room_name=location_data.room_name,
        bed_name=location_data.bed_name,
    )

    return {
        "admission": admission,
        "location": location,
    }


class AdmissionStateError(Exception):
    pass


class EventTimeConflictError(Exception):
    pass


def ensure_active_admission(admission):
    """
    Only active admissions can be transferred
    or discharged.
    """

    if admission["status"] != "active":
        raise AdmissionStateError(
            "Admission is not active"
        )


def validate_location_event_time(
    admission,
    current_location,
    effective_at,
):
    """
    Prevent retrospective or zero-length changes
    to the current location assignment.
    """

    if effective_at < admission["admitted_at"]:
        raise EventTimeConflictError(
            "Event occurred before admission"
        )

    if effective_at <= current_location["start_at"]:
        raise EventTimeConflictError(
            "Event time must be later than "
            "the current location start time"
        )


def is_same_location(
    current_location,
    facility_code,
    new_location,
):
    """
    Compare canonical location components.
    """

    return (
        current_location["facility_code"] == facility_code
        and current_location["department_code"]
        == new_location.department_code
        and current_location["room_code"]
        == new_location.room_code
        and current_location["bed_code"]
        == new_location.bed_code
    )


async def lock_location_pair(
    connection,
    current_location,
    facility_code,
    new_location,
):
    """
    Lock old and new beds in a deterministic order.

    This reduces deadlock risk when multiple admissions
    are transferred concurrently.
    """

    keys = {
        (
            current_location["facility_code"],
            current_location["department_code"],
            current_location["bed_code"],
        ),
        (
            facility_code,
            new_location.department_code,
            new_location.bed_code,
        ),
    }

    if any(
        not component
        for key in keys
        for component in key
    ):
        raise LocationConflictError(
            "Location identity is incomplete"
        )

    for facility, department, bed in sorted(keys):

        await lock_location_identity(
            connection,
            facility,
            department,
            bed,
        )


async def transfer_admission(
    connection,
    patient_id,
    event,
):
    """
    Process a TRANSFER event.

    Close the previous location and create a new one.
    The caller owns the database transaction.
    """

    if event.event_type != "TRANSFER":
        raise ValueError(
            "Expected a TRANSFER event"
        )

    visit_number = event.data.admission.visit_number
    effective_at = event.data.effective_at
    new_location = event.data.location

    # Serialize operations for this visit.
    await lock_admission_identity(
        connection,
        event.source_system,
        event.facility_code,
        visit_number,
    )

    # Resolve and verify patient ownership.
    admission = await resolve_admission(
        connection,
        patient_id=patient_id,
        source_system=event.source_system,
        facility_code=event.facility_code,
        visit_number=visit_number,
    )

    ensure_active_admission(admission)

    current_location = await find_current_location(
        connection,
        admission["admission_id"],
    )

    if current_location is None:
        raise LocationConflictError(
            "Active admission has no current location"
        )

    validate_location_event_time(
        admission,
        current_location,
        effective_at,
    )

    if is_same_location(
        current_location,
        event.facility_code,
        new_location,
    ):
        raise LocationConflictError(
            "Patient is already assigned to "
            "the requested location"
        )

    # Lock both locations before changing either.
    await lock_location_pair(
        connection,
        current_location,
        event.facility_code,
        new_location,
    )

    conflicts = await find_location_conflicts(
        connection,
        facility_code=event.facility_code,
        department_code=new_location.department_code,
        room_code=new_location.room_code,
        bed_code=new_location.bed_code,
        start_at=effective_at,
    )

    # The patient's current location may appear as
    # a potential conflict when room codes are incomplete.
    # It will be closed during this same transaction.
    conflicts = [
        row
        for row in conflicts
        if row["admission_location_id"]
        != current_location["admission_location_id"]
    ]

    if conflicts:
        raise LocationConflictError(
            "Destination bed has an overlapping assignment"
        )

    # Close the original location.
    previous_location = await close_admission_location(
        connection,
        current_location["admission_location_id"],
        effective_at,
    )

    # Create the new location.
    location = await create_admission_location(
        connection,
        admission_id=admission["admission_id"],
        facility_code=event.facility_code,
        department_code=new_location.department_code,
        room_code=new_location.room_code,
        bed_code=new_location.bed_code,
        start_at=effective_at,
        source_system=event.source_system,
        department_name=new_location.department_name,
        room_name=new_location.room_name,
        bed_name=new_location.bed_name,
    )

    return {
        "admission": admission,
        "previous_location": previous_location,
        "location": location,
    }


async def process_discharge(
    connection,
    patient_id,
    event,
):
    """
    Process a DISCHARGE event.

    Close the current location and the admission.
    The caller owns the database transaction.
    """

    if event.event_type != "DISCHARGE":
        raise ValueError(
            "Expected a DISCHARGE event"
        )

    visit_number = event.data.admission.visit_number

    discharged_at = (
        event.data.admission.discharged_at
    )

    await lock_admission_identity(
        connection,
        event.source_system,
        event.facility_code,
        visit_number,
    )

    admission = await resolve_admission(
        connection,
        patient_id=patient_id,
        source_system=event.source_system,
        facility_code=event.facility_code,
        visit_number=visit_number,
    )

    ensure_active_admission(admission)

    current_location = await find_current_location(
        connection,
        admission["admission_id"],
    )

    if current_location is None:
        raise LocationConflictError(
            "Active admission has no current location"
        )

    validate_location_event_time(
        admission,
        current_location,
        discharged_at,
    )

    if not all(
        current_location[field]
        for field in (
            "facility_code",
            "department_code",
            "bed_code",
        )
    ):
        raise LocationConflictError(
            "Current location identity is incomplete"
        )

    await lock_location_identity(
        connection,
        current_location["facility_code"],
        current_location["department_code"],
        current_location["bed_code"],
    )

    location = await close_admission_location(
        connection,
        current_location["admission_location_id"],
        discharged_at,
    )

    discharged_admission = await discharge_admission(
        connection,
        admission["admission_id"],
        discharged_at,
    )

    return {
        "admission": discharged_admission,
        "location": location,
    }
