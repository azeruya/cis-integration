
import json

from app.outbound.hl7_utils import (
    format_hl7_datetime,
    format_hl7_date,
)


ADT_EVENT_CODES = {
    "ADMISSION": "A01",
    "TRANSFER": "A02",
    "DISCHARGE": "A03",
    "PATIENT_UPDATE": "A08",
}


class ADTMappingError(ValueError):
    pass


def require_mapping(value, label):

    if not isinstance(value, dict):
        raise ADTMappingError(
            f"{label} must be an object"
        )

    return value


def require_value(mapping, key):

    value = mapping.get(key)

    if value is None:
        raise ADTMappingError(
            f"Missing required field: {key}"
        )

    if isinstance(value, str) and not value.strip():
        raise ADTMappingError(
            f"Empty required field: {key}"
        )

    return value


def decode_snapshot(snapshot):

    if isinstance(snapshot, str):

        try:
            snapshot = json.loads(snapshot)

        except json.JSONDecodeError as exc:

            raise ADTMappingError(
                "Invalid event snapshot JSON"
            ) from exc

    return require_mapping(
        snapshot,
        "Event snapshot",
    )


def map_patient(patient):

    patient = require_mapping(
        patient,
        "Patient snapshot",
    )

    sex = patient.get("administrative_sex")

    if sex not in (None, "M", "F", "O", "U"):
        raise ADTMappingError(
            "Unsupported administrative sex"
        )

    return {
        "patient_id": str(
            require_value(patient, "patient_id")
        ),
        "identifier_value": require_value(
            patient,
            "identifier_value",
        ),
        "assigning_authority": require_value(
            patient,
            "assigning_authority",
        ),
        "identifier_type": require_value(
            patient,
            "identifier_type",
        ),
        "display_name": require_value(
            patient,
            "display_name",
        ),
        "date_of_birth": format_hl7_date(
            patient.get("date_of_birth")
        ),
        "administrative_sex": sex or "U",
    }


def map_admission(admission):

    if admission is None:
        return None

    admission = require_mapping(
        admission,
        "Admission snapshot",
    )

    return {
        "admission_id": str(
            require_value(
                admission,
                "admission_id",
            )
        ),
        "patient_id": str(
            require_value(
                admission,
                "patient_id",
            )
        ),
        "visit_number": require_value(
            admission,
            "external_visit_id",
        ),
        "status": require_value(
            admission,
            "status",
        ),
        "admitted_at": format_hl7_datetime(
            require_value(
                admission,
                "admitted_at",
            )
        ),
        "discharged_at": format_hl7_datetime(
            admission.get("discharged_at")
        ),
        "facility_code": require_value(
            admission,
            "facility_code",
        ),
    }


def map_location(location):

    if location is None:
        return None

    location = require_mapping(
        location,
        "Location snapshot",
    )

    return {
        "admission_location_id": str(
            require_value(
                location,
                "admission_location_id",
            )
        ),
        "admission_id": str(
            require_value(
                location,
                "admission_id",
            )
        ),
        "facility_code": require_value(
            location,
            "facility_code",
        ),
        "department_code": require_value(
            location,
            "department_code",
        ),
        "room_code": location.get("room_code"),
        "bed_code": require_value(
            location,
            "bed_code",
        ),
        "start_at": format_hl7_datetime(
            require_value(
                location,
                "start_at",
            )
        ),
        "end_at": format_hl7_datetime(
            location.get("end_at")
        ),
    }


def map_adt_snapshot(snapshot):

    """
    Convert a version-1 outbox snapshot into
    canonical outbound ADT data.

    Does not construct or transmit an HL7 message.
    """

    snapshot = decode_snapshot(snapshot)

    if snapshot.get("snapshot_version") != 1:

        raise ADTMappingError(
            "Unsupported snapshot version"
        )

    event = require_mapping(
        snapshot.get("event"),
        "Event",
    )

    event_type = require_value(
        event,
        "event_type",
    )

    event_code = ADT_EVENT_CODES.get(event_type)

    if event_code is None:

        raise ADTMappingError(
            "Unsupported ADT event type"
        )

    patient = map_patient(
        snapshot.get("patient")
    )

    admission = map_admission(
        snapshot.get("admission")
    )

    location = map_location(
        snapshot.get("location")
    )

    previous_location = map_location(
        snapshot.get("previous_location")
    )

    facility_code = require_value(
        event,
        "facility_code",
    )

    if event_type != "PATIENT_UPDATE":

        if admission is None or location is None:

            raise ADTMappingError(
                "Admission and location are required"
            )

    if admission is not None:

        if (
            admission["patient_id"]
            != patient["patient_id"]
        ):

            raise ADTMappingError(
                "Admission belongs to another patient"
            )

        if (
            admission["facility_code"]
            != facility_code
        ):

            raise ADTMappingError(
                "Admission facility mismatch"
            )

    for item in (location, previous_location):

        if item is None:
            continue

        if admission is None:

            raise ADTMappingError(
                "Location requires an admission"
            )

        if (
            item["admission_id"]
            != admission["admission_id"]
        ):

            raise ADTMappingError(
                "Location admission mismatch"
            )

        if item["facility_code"] != facility_code:

            raise ADTMappingError(
                "Location facility mismatch"
            )

    if event_type == "ADMISSION":

        if admission["status"] != "active":

            raise ADTMappingError(
                "A01 requires an active admission"
            )

        if location["end_at"]:

            raise ADTMappingError(
                "A01 location must be open"
            )

    elif event_type == "TRANSFER":

        if previous_location is None:

            raise ADTMappingError(
                "A02 requires a previous location"
            )

        if admission["status"] != "active":

            raise ADTMappingError(
                "A02 requires an active admission"
            )

        if (
            not previous_location["end_at"]
            or location["end_at"]
        ):

            raise ADTMappingError(
                "Invalid transfer location states"
            )

    elif event_type == "DISCHARGE":

        if admission["status"] != "discharged":

            raise ADTMappingError(
                "A03 requires a discharged admission"
            )

        if not admission["discharged_at"]:

            raise ADTMappingError(
                "Missing discharge timestamp"
            )

        if not location["end_at"]:

            raise ADTMappingError(
                "A03 location must be closed"
            )

    return {
        "event_id": require_value(
            event,
            "event_id",
        ),
        "event_type": event_type,
        "event_code": event_code,
        "message_type": f"ADT^{event_code}",
        "message_structure": (
            "ADT_A01"
            if event_code in ("A01", "A08")
            else "ADT_A02"
            if event_code == "A02"
            else "ADT_A03"
        ),
        "occurred_at": format_hl7_datetime(
            require_value(
                event,
                "occurred_at",
            )
        ),
        "source_system": require_value(
            event,
            "source_system",
        ),
        "facility_code": facility_code,
        "patient": patient,
        "admission": admission,
        "location": location,
        "previous_location": previous_location,
    }
