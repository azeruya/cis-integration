
import hashlib
import json

from app.api.schemas.adt import ADTEvent


# ---------------------------------------------------------
# Payload normalization and hashing
# ---------------------------------------------------------

def normalize_event_payload(event: ADTEvent) -> str:
    """
    Serialize a validated ADT event consistently.

    JSON key ordering and formatting differences should not
    affect duplicate detection.
    """

    payload = event.model_dump(
        mode="json",
        exclude_unset=True,
    )

    return json.dumps(
        payload,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )


def calculate_payload_hash(payload: str) -> str:
    """
    Generate a deterministic SHA-256 hash.
    """

    return hashlib.sha256(
        payload.encode("utf-8")
    ).hexdigest()


# ---------------------------------------------------------
# ADT event registration and idempotency
# ---------------------------------------------------------

async def register_adt_event(connection, event: ADTEvent):
    """
    Register an incoming ADT event.

    Possible outcomes:
      - new: event inserted successfully
      - duplicate: existing event has identical payload
      - conflict: event ID reused with different payload

    The caller manages the database transaction.
    """

    payload = normalize_event_payload(event)
    payload_hash = calculate_payload_hash(payload)

    insert_query = """
        INSERT INTO adt_events (
            event_id,
            event_type,
            source_system,
            facility_code,
            occurred_at,
            payload,
            payload_hash,
            processing_status
        )
        VALUES (
            $1, $2, $3, $4, $5,
            $6::jsonb, $7, 'received'
        )
        ON CONFLICT (
            source_system,
            facility_code,
            event_id
        )
        DO NOTHING
        RETURNING adt_event_id;
    """

    adt_event_id = await connection.fetchval(
        insert_query,
        event.event_id,
        event.event_type,
        event.source_system,
        event.facility_code,
        event.occurred_at,
        payload,
        payload_hash,
    )

    # New event successfully inserted.
    if adt_event_id is not None:
        return {
            "status": "new",
            "adt_event_id": adt_event_id,
            "event_id": event.event_id,
            "processing_status": "received",
        }

    # An event with this identity already exists.
    existing_query = """
        SELECT
            adt_event_id,
            event_id,
            payload_hash,
            processing_status,
            patient_id,
            admission_id
        FROM adt_events
        WHERE source_system = $1
          AND facility_code = $2
          AND event_id = $3;
    """

    existing = await connection.fetchrow(
        existing_query,
        event.source_system,
        event.facility_code,
        event.event_id,
    )

    if existing is None:
        raise RuntimeError(
            "ADT event conflict detected but existing "
            "event could not be retrieved"
        )

    if existing["payload_hash"] != payload_hash:
        return {
            "status": "conflict",
            "adt_event_id": existing["adt_event_id"],
            "event_id": existing["event_id"],
            "processing_status": (
                existing["processing_status"]
            ),
            "reason": "event_id_reused_with_different_payload",
        }

    return {
        "status": "duplicate",
        "adt_event_id": existing["adt_event_id"],
        "event_id": existing["event_id"],
        "processing_status": existing["processing_status"],
        "patient_id": existing["patient_id"],
        "admission_id": existing["admission_id"],
    }


# ---------------------------------------------------------
# ADT event processing status
# ---------------------------------------------------------

async def mark_adt_event_processing(
    connection,
    adt_event_id,
):
    """
    Mark an event as currently being processed.
    """

    result = await connection.execute(
        """
        UPDATE adt_events
        SET processing_status = 'processing'
        WHERE adt_event_id = $1
          AND processing_status = 'received';
        """,
        adt_event_id,
    )

    if result != "UPDATE 1":
        raise RuntimeError(
            f"Failed to mark ADT event as processing: "
            f"{adt_event_id}"
        )


async def mark_adt_event_processed(
    connection,
    adt_event_id,
    patient_id,
    admission_id=None,
):
    """
    Mark an event as successfully processed.

    Patient and admission IDs refer to the canonical
    records created or resolved by the ADT service.
    """

    result = await connection.execute(
        """
        UPDATE adt_events
        SET
            processing_status = 'processed',
            patient_id = $2,
            admission_id = $3,
            processed_at = NOW(),
            error_detail = NULL
        WHERE adt_event_id = $1
          AND processing_status = 'processing';
        """,
        adt_event_id,
        patient_id,
        admission_id,
    )

    if result != "UPDATE 1":
        raise RuntimeError(
            f"Failed to mark ADT event as processed: "
            f"{adt_event_id}"
        )


async def find_latest_demographic_event(
    connection,
    patient_id,
):
    """
    Retrieve the latest processed event containing
    patient demographic information.
    """

    row = await connection.fetchrow(
        """
        SELECT
            adt_event_id,
            event_id,
            event_type,
            occurred_at
        FROM adt_events
        WHERE patient_id = $1
          AND processing_status = 'processed'
          AND event_type IN (
              'ADMISSION',
              'PATIENT_UPDATE'
          )
        ORDER BY
            occurred_at DESC,
            received_at DESC
        LIMIT 1;
        """,
        patient_id,
    )

    return dict(row) if row is not None else None
