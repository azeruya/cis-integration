
import json

from uuid import uuid4


async def create_outbox_message(
    connection,
    adt_event_id,
    destination_system,
    message_type,
    event_snapshot,
    admission_id=None,
):
    """
    Create a pending outbound message.

    The caller owns the database transaction.

    The HL7 payload will be generated later from
    the stored event snapshot.
    """

    if not connection.is_in_transaction():
        raise RuntimeError(
            "Outbox creation requires a database transaction"
        )

    message_control_id = uuid4().hex

    snapshot_json = json.dumps(
        event_snapshot,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=False,
    )

    row = await connection.fetchrow(
        """
        INSERT INTO integration_outbox (
            adt_event_id,
            admission_id,
            destination_system,
            message_type,
            message_control_id,
            event_snapshot,
            status
        )
        VALUES (
            $1, $2, $3, $4, $5, $6::jsonb, 'pending'
        )
        RETURNING *;
        """,
        adt_event_id,
        admission_id,
        destination_system,
        message_type,
        message_control_id,
        snapshot_json,
    )

    return dict(row)


async def find_outbox_by_event(
    connection,
    adt_event_id,
):
    """
    Retrieve outbound records associated with
    a particular ADT event.
    """

    rows = await connection.fetch(
        """
        SELECT *
        FROM integration_outbox
        WHERE adt_event_id = $1
        ORDER BY created_at, outbox_id;
        """,
        adt_event_id,
    )

    return [dict(row) for row in rows]


async def find_outbox_by_id(
    connection,
    outbox_id,
):
    """
    Retrieve an individual outbound message.
    """

    row = await connection.fetchrow(
        """
        SELECT *
        FROM integration_outbox
        WHERE outbox_id = $1;
        """,
        outbox_id,
    )

    return dict(row) if row is not None else None


async def lock_outbox_by_id(
    connection,
    outbox_id,
):
    """
    Retrieve and lock an outbox record.

    The row remains locked until the caller's
    database transaction ends.
    """

    if not connection.is_in_transaction():

        raise RuntimeError(
            "Outbox row locking requires a transaction"
        )

    row = await connection.fetchrow(
        """
        SELECT *
        FROM integration_outbox
        WHERE outbox_id = $1
        FOR UPDATE;
        """,
        outbox_id,
    )

    return dict(row) if row is not None else None


async def persist_outbox_payload(
    connection,
    outbox_id,
    payload,
):
    """
    Persist the generated HL7 payload exactly once.

    Does not change delivery status or attempt count.
    """

    if not connection.is_in_transaction():

        raise RuntimeError(
            "Payload persistence requires a transaction"
        )

    if not isinstance(payload, str) or not payload:

        raise ValueError(
            "HL7 payload is required"
        )

    row = await connection.fetchrow(
        """
        UPDATE integration_outbox
        SET payload = $2
        WHERE outbox_id = $1
          AND payload IS NULL
          AND status = 'pending'
          AND attempt_count = 0
        RETURNING *;
        """,
        outbox_id,
        payload,
    )

    if row is None:

        raise RuntimeError(
            "Outbox payload could not be persisted"
        )

    return dict(row)
