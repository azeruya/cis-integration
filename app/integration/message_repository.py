from app.integration.timestamp_utils import parse_hl7_timestamp


async def save_incoming_message(
    connection,
    raw_message: str,
    metadata: dict
):
    """
    Save an incoming HL7 message with idempotency protection.

    The caller supplies the database connection and manages
    the transaction.

    Returns:
        {
            "message_id": UUID,
            "status": "new" | "duplicate" | "conflict"
        }

    A duplicate has the same sender identity, MSH-10, and raw payload.
    A conflict has the same sender identity and MSH-10 but a different payload.
    """

    sending_application = metadata.get("sending_application") or None
    sending_facility = metadata.get("sending_facility") or None
    message_control_id = metadata.get("message_control_id") or None

    query = """
        INSERT INTO integration_messages (
            direction,
            source_system,
            destination_system,
            message_type,
            message_control_id,
            sending_application,
            sending_facility,
            receiving_application,
            receiving_facility,
            message_timestamp,
            raw_message
        )
        VALUES (
            'inbound',
            $1, $2, $3, $4, $5, $6, $7, $8, $9, $10
        )
        ON CONFLICT (
            sending_application,
            sending_facility,
            message_control_id
        )
        WHERE direction = 'inbound'
          AND sending_application IS NOT NULL
          AND sending_facility IS NOT NULL
          AND message_control_id IS NOT NULL
        DO NOTHING
        RETURNING integration_message_id;
    """

    message_id = await connection.fetchval(
        query,
        sending_application,
        metadata.get("receiving_application") or None,
        metadata.get("message_type") or None,
        message_control_id,
        sending_application,
        sending_facility,
        metadata.get("receiving_application") or None,
        metadata.get("receiving_facility") or None,
        parse_hl7_timestamp(metadata.get("message_timestamp")),
        raw_message,
    )

    # A returned ID means this is a newly inserted message.
    if message_id is not None:
        return {
            "message_id": message_id,
            "status": "new",
        }

    # No ID means the unique index prevented insertion.
    # Retrieve the existing message using the idempotency key.
    existing = await connection.fetchrow(
        """
        SELECT integration_message_id, raw_message
        FROM integration_messages
        WHERE direction = 'inbound'
          AND sending_application = $1
          AND sending_facility = $2
          AND message_control_id = $3;
        """,
        sending_application,
        sending_facility,
        message_control_id,
    )

    if existing is None:
        raise RuntimeError(
            "Message insertion was skipped, but the existing "
            "message could not be found."
        )

    existing_id = existing["integration_message_id"]

    if existing["raw_message"] == raw_message:
        return {
            "message_id": existing_id,
            "status": "duplicate",
        }

    # Same sender and control ID, but different message content.
    await connection.execute(
        """
        UPDATE integration_messages
        SET
            processing_status = 'needs_reconciliation',
            error_detail = CONCAT_WS(
                E'\\n',
                NULLIF(error_detail, ''),
                'Conflicting inbound message: same sender identity '
                'and MSH-10 received with different raw payload.'
            )
        WHERE integration_message_id = $1;
        """,
        existing_id,
    )

    return {
        "message_id": existing_id,
        "status": "conflict",
    }

async def mark_message_processed(connection, message_id):
    """
    Mark an inbound message as successfully processed.
    """

    result = await connection.execute(
        """
        UPDATE integration_messages
        SET
            processing_status = 'processed',
            processed_at = NOW(),
            error_detail = NULL
        WHERE integration_message_id = $1;
        """,
        message_id,
    )

    if result != "UPDATE 1":
        raise RuntimeError(
            f"Could not mark message {message_id} as processed."
        )