
from datetime import date, datetime
from uuid import UUID

from app.repositories.outbox_repository import (
    create_outbox_message,
)


ADT_MESSAGE_TYPES = {
    "ADMISSION": "ADT^A01",
    "TRANSFER": "ADT^A02",
    "DISCHARGE": "ADT^A03",
    "PATIENT_UPDATE": "ADT^A08",
}

DESTINATION_SYSTEM = "MINDRAY"


# ---------------------------------------------------------
# Serialization helpers
# ---------------------------------------------------------

def to_json_value(value):
    """
    Convert database values into JSON-compatible values.
    """

    if isinstance(value, UUID):
        return str(value)

    if isinstance(value, (datetime, date)):
        return value.isoformat()

    if isinstance(value, dict):
        return {
            key: to_json_value(item)
            for key, item in value.items()
        }

    if isinstance(value, (list, tuple)):
        return [
            to_json_value(item)
            for item in value
        ]

    return value


# ---------------------------------------------------------
# Canonical snapshots
# ---------------------------------------------------------

def build_patient_snapshot(patient):
    """
    Build the patient identity and demographic snapshot
    from the canonical CIS patient record.
    """

    return to_json_value({
        "patient_id": patient["patient_id"],
        "identifier_value": patient["identifier_value"],
        "assigning_authority": patient["assigning_authority"],
        "identifier_type": patient["identifier_type"],
        "display_name": patient["display_name"],
        "date_of_birth": patient["date_of_birth"],
        "administrative_sex": patient["administrative_sex"],
    })


def build_admission_snapshot(admission):
    """
    Build the canonical encounter snapshot.
    """

    if admission is None:
        return None

    return to_json_value({
        "admission_id": admission["admission_id"],
        "patient_id": admission["patient_id"],
        "external_visit_id": admission["external_visit_id"],
        "status": admission["status"],
        "admitted_at": admission["admitted_at"],
        "discharged_at": admission["discharged_at"],
        "source_system": admission["source_system"],
        "facility_code": admission["facility_code"],
    })


def build_location_snapshot(location):
    """
    Build the historical location snapshot.

    Canonical codes define location identity.
    Optional names preserve descriptive metadata
    supplied by the source system.
    """

    if location is None:
        return None

    return to_json_value({
        "admission_location_id": (
            location["admission_location_id"]
        ),
        "admission_id": location["admission_id"],
        "facility_code": location["facility_code"],

        "department_code": location["department_code"],
        "department_name": location.get(
            "department_name"
        ),

        "room_code": location["room_code"],
        "room_name": location.get(
            "room_name"
        ),

        "bed_code": location["bed_code"],
        "bed_name": location.get(
            "bed_name"
        ),

        "start_at": location["start_at"],
        "end_at": location["end_at"],
    })


def build_event_snapshot(
    event,
    patient,
    admission=None,
    location=None,
    previous_location=None,
):
    """
    Capture the canonical patient and encounter state
    associated with this particular ADT event.
    """

    if event.event_type not in ADT_MESSAGE_TYPES:
        raise ValueError(
            "Unsupported ADT event type"
        )

    if event.event_type != "PATIENT_UPDATE":

        if admission is None or location is None:
            raise ValueError(
                "Admission and location are required"
            )

    if event.event_type == "TRANSFER":
        if previous_location is None:
            raise ValueError(
                "Transfer requires the previous location"
            )

    if patient["identifier_value"] != event.data.patient.mrn:
        raise ValueError(
            "Patient snapshot does not match event identity"
        )

    if admission is not None:

        if admission["patient_id"] != patient["patient_id"]:
            raise ValueError(
                "Admission does not belong to patient"
            )

        if (
            admission["facility_code"] != event.facility_code
            or admission["source_system"] != event.source_system
        ):
            raise ValueError(
                "Admission scope does not match event"
            )

        if event.event_type != "PATIENT_UPDATE":
            if (
                admission["external_visit_id"]
                != event.data.admission.visit_number
            ):
                raise ValueError(
                    "Admission visit does not match event"
                )

    for item in (location, previous_location):

        if item is not None:

            if admission is None:
                raise ValueError(
                    "Location requires an admission"
                )

            if item["admission_id"] != admission["admission_id"]:
                raise ValueError(
                    "Location does not belong to admission"
                )

            if item["facility_code"] != event.facility_code:
                raise ValueError(
                    "Location facility does not match event"
                )

    if event.event_type == "ADMISSION":

        if admission["status"] != "active":
            raise ValueError("Admission must be active")

        if location["end_at"] is not None:
            raise ValueError("Initial location must be open")

        if (
            admission["admitted_at"]
            != event.data.admission.admitted_at
            or location["start_at"]
            != admission["admitted_at"]
        ):
            raise ValueError("Admission timestamps do not match")

    elif event.event_type == "TRANSFER":

        if admission["status"] != "active":
            raise ValueError("Admission must be active")

        if (
            previous_location["end_at"]
            != event.data.effective_at
            or location["start_at"]
            != event.data.effective_at
            or location["end_at"] is not None
        ):
            raise ValueError("Transfer timestamps do not match")

    elif event.event_type == "DISCHARGE":

        if admission["status"] != "discharged":
            raise ValueError("Admission must be discharged")

        if (
            admission["discharged_at"]
            != event.data.admission.discharged_at
            or location["end_at"]
            != admission["discharged_at"]
        ):
            raise ValueError("Discharge timestamps do not match")

    if event.event_type in ("ADMISSION", "TRANSFER"):

        expected = event.data.location

        # Canonical location identity must match
        # the incoming ADT event.

        for field in (
            "department_code",
            "room_code",
            "bed_code",
        ):

            if location[field] != getattr(
                expected,
                field,
            ):

                raise ValueError(
                    "Location snapshot does not match event"
                )

        # Descriptive metadata must also match
        # the canonical location persisted for this event.

        for field in (
            "department_name",
            "room_name",
            "bed_name",
        ):

            if location.get(field) != getattr(
                expected,
                field,
                None,
            ):

                raise ValueError(
                    "Location name snapshot does not match event"
                )

    return {
        "snapshot_version": 1,
        "event": {
            "event_id": event.event_id,
            "event_type": event.event_type,
            "occurred_at": event.occurred_at.isoformat(),
            "source_system": event.source_system,
            "facility_code": event.facility_code,
        },
        "patient": build_patient_snapshot(patient),
        "admission": build_admission_snapshot(admission),
        "location": build_location_snapshot(location),
        "previous_location": build_location_snapshot(
            previous_location
        ),
    }


# ---------------------------------------------------------
# Outbox creation
# ---------------------------------------------------------

async def enqueue_adt_message(
    connection,
    adt_event_id,
    event,
    patient,
    admission=None,
    location=None,
    previous_location=None,
):
    """
    Create an outbound ADT message using the canonical
    state produced by the ADT services.
    """

    if not connection.is_in_transaction():
        raise RuntimeError(
            "Outbox creation requires a transaction"
        )

    registered = await connection.fetchrow(
        """
        SELECT
            event_id,
            event_type,
            source_system,
            facility_code,
            processing_status
        FROM adt_events
        WHERE adt_event_id = $1;
        """,
        adt_event_id,
    )

    if (
        registered is None
        or registered["processing_status"] != "processing"
        or registered["event_id"] != event.event_id
        or registered["event_type"] != event.event_type
        or registered["source_system"] != event.source_system
        or registered["facility_code"] != event.facility_code
    ):
        raise ValueError(
            "Outbox requires a matching processing ADT event"
        )

    snapshot = build_event_snapshot(
        event=event,
        patient=patient,
        admission=admission,
        location=location,
        previous_location=previous_location,
    )

    message_type = ADT_MESSAGE_TYPES[event.event_type]

    return await create_outbox_message(
        connection,
        adt_event_id=adt_event_id,
        destination_system=DESTINATION_SYSTEM,
        message_type=message_type,
        event_snapshot=snapshot,
        admission_id=(
            admission["admission_id"]
            if admission is not None
            else None
        ),
    )
