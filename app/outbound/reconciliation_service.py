import os
import pwd
import re

from app.database.connection import get_db_pool

from app.repositories.reconciliation_repository import (
    list_unresolved_deliveries,
    find_delivery_for_reconciliation,
    find_reconciliation_history,
    lock_reconciliation_queue_head,
    apply_reconciliation_decision,
    calculate_payload_fingerprint,
)

from app.outbound.adt_validator import (
    validate_adt_message,
)

from app.outbound.retry_config import (
    load_retry_policy,
)

from app.outbound.worker_config import (
    load_worker_config,
)


# =========================================================
# Configuration
# =========================================================

RECONCILIATION_DATABASE = "cis_db_delivery_test"

RECONCILABLE_STATUSES = {
    "needs_reconciliation",
    "failed",
}


# =========================================================
# Exceptions
# =========================================================

class ReconciliationServiceError(RuntimeError):
    pass


class ReconciliationAuthorizationError(
    ReconciliationServiceError
):
    pass


class ReconciliationNotFoundError(
    ReconciliationServiceError
):
    pass


class ReconciliationSafetyError(
    ReconciliationServiceError
):
    pass


# =========================================================
# Validation helpers
# =========================================================

def validate_delivery_sequence(delivery_sequence):

    if (
        type(delivery_sequence) is not int
        or delivery_sequence < 1
    ):

        raise ValueError(
            "Invalid delivery sequence"
        )


def validate_required_text(value, field, max_length):

    if not isinstance(value, str):

        raise ValueError(
            f"{field} must be a string"
        )

    value = value.strip()

    if not value:

        raise ValueError(
            f"{field} must not be empty"
        )

    if len(value) > max_length:

        raise ValueError(
            f"{field} exceeds maximum length"
        )

    if any(
        ord(char) < 32
        for char in value
    ):

        raise ValueError(
            f"{field} contains control characters"
        )

    return value


def get_local_operator_identity():

    # Obtain the actual effective OS account instead
    # of trusting an arbitrary operator argument.

    account = pwd.getpwuid(
        os.geteuid()
    ).pw_name

    return validate_required_text(
        f"os:{account}",
        "operator_identity",
        128,
    )


def require_reconciliation_enabled():

    if (
        os.environ.get(
            "CIS_RECONCILIATION_ENABLED"
        )
        != "true"
    ):

        raise ReconciliationAuthorizationError(
            "Administrative reconciliation is disabled"
        )


async def verify_reconciliation_database(connection):

    record = await connection.fetchrow(
        """
        SELECT
            current_database() AS database_name,
            host(inet_server_addr()) AS server_address
        """
    )

    if (
        record["database_name"]
        != RECONCILIATION_DATABASE
    ):

        raise ReconciliationSafetyError(
            "Reconciliation is restricted to "
            "cis_db_delivery_test"
        )

    if record["server_address"] not in {
        None,
        "127.0.0.1",
        "::1",
    }:

        raise ReconciliationSafetyError(
            "Reconciliation requires local PostgreSQL"
        )


# =========================================================
# 1. List reconciliation candidates
# =========================================================

async def list_reconciliation_candidates(
    limit: int = 50,
):

    pool = await get_db_pool()

    async with pool.acquire() as connection:

        await verify_reconciliation_database(
            connection
        )

        return await list_unresolved_deliveries(
            connection,
            limit=limit,
        )


# =========================================================
# 2. Inspect reconciliation candidate
# =========================================================

async def inspect_reconciliation_candidate(
    delivery_sequence: int,
):

    validate_delivery_sequence(
        delivery_sequence
    )

    pool = await get_db_pool()

    async with pool.acquire() as connection:

        await verify_reconciliation_database(
            connection
        )

        async with connection.transaction(
            isolation="repeatable_read",
            readonly=True,
        ):

            delivery = (
                await find_delivery_for_reconciliation(
                    connection,
                    delivery_sequence,
                )
            )

            if delivery is None:

                raise ReconciliationNotFoundError(
                    "Delivery was not found"
                )

            payload = await connection.fetchval(
                """
                SELECT payload
                FROM integration_outbox
                WHERE outbox_id = $1
                """,
                delivery["outbox_id"],
            )

            fingerprint = None

            if payload is not None:

                fingerprint = (
                    calculate_payload_fingerprint(
                        payload
                    )
                )

            history = (
                await find_reconciliation_history(
                    connection,
                    delivery["outbox_id"],
                )
            )

            delivery["payload_fingerprint"] = (
                fingerprint
            )

            return {
                "delivery": delivery,
                "history": history,
            }


# =========================================================
# 3. Validate operator's expected delivery state
# =========================================================

def validate_expected_state(
    *,
    expected_status,
    expected_attempt_count,
    expected_control_id,
    expected_payload_fingerprint,
):

    if expected_status not in RECONCILABLE_STATUSES:

        raise ReconciliationSafetyError(
            "Delivery is not in a reconcilable state"
        )

    if (
        type(expected_attempt_count) is not int
        or expected_attempt_count < 1
    ):

        raise ValueError(
            "Invalid expected attempt count"
        )

    validate_required_text(
        expected_control_id,
        "expected_control_id",
        1024,
    )

    if (
        not isinstance(
            expected_payload_fingerprint,
            str,
        )
        or not re.fullmatch(
            r"[0-9a-f]{64}",
            expected_payload_fingerprint,
        )
    ):

        raise ValueError(
            "Invalid SHA-256 payload fingerprint"
        )


# =========================================================
# 4. Execute administrative reconciliation
# =========================================================

async def execute_reconciliation(
    *,
    delivery_sequence,
    expected_status,
    expected_attempt_count,
    expected_control_id,
    expected_payload_fingerprint,
    decision,
    reason,
    evidence_reference,
    evidence_verified=False,
):

    require_reconciliation_enabled()

    validate_delivery_sequence(
        delivery_sequence
    )

    if decision not in {
        "confirm_applied",
        "authorize_retry",
    }:

        raise ValueError(
            "Unsupported reconciliation decision"
        )

    if evidence_verified is not True:

        raise ReconciliationSafetyError(
            "Explicit evidence verification is required"
        )

    validate_expected_state(
        expected_status=expected_status,
        expected_attempt_count=(
            expected_attempt_count
        ),
        expected_control_id=expected_control_id,
        expected_payload_fingerprint=(
            expected_payload_fingerprint
        ),
    )

    reason = validate_required_text(
        reason,
        "reason",
        2000,
    )

    evidence_reference = validate_required_text(
        evidence_reference,
        "evidence_reference",
        2000,
    )

    operator_identity = (
        get_local_operator_identity()
    )

    retry_policy = load_retry_policy()
    worker_config = load_worker_config()

    pool = await get_db_pool()

    async with pool.acquire() as connection:

        await verify_reconciliation_database(
            connection
        )

        async with connection.transaction(
            isolation="read_committed"
        ):

            record = (
                await lock_reconciliation_queue_head(
                    connection
                )
            )

            if record is None:

                raise ReconciliationNotFoundError(
                    "No unresolved delivery exists"
                )

            if (
                record["delivery_sequence"]
                != delivery_sequence
            ):

                raise ReconciliationSafetyError(
                    "Only the current queue head "
                    "may be reconciled"
                )

            # Prevent stale administrative decisions.

            if record["status"] != expected_status:

                raise ReconciliationSafetyError(
                    "Delivery status has changed"
                )

            if (
                record["attempt_count"]
                != expected_attempt_count
            ):

                raise ReconciliationSafetyError(
                    "Delivery attempt count has changed"
                )

            if (
                record["message_control_id"]
                != expected_control_id
            ):

                raise ReconciliationSafetyError(
                    "Message control ID has changed"
                )

            fingerprint = (
                calculate_payload_fingerprint(
                    record["payload"]
                )
            )

            if (
                fingerprint
                != expected_payload_fingerprint
            ):

                raise ReconciliationSafetyError(
                    "Original HL7 payload has changed"
                )

            # ---------------------------------------------
            # Revalidate the stored HL7 before retry.
            # Do not regenerate the original payload.
            # ---------------------------------------------

            if decision == "authorize_retry":

                validation = validate_adt_message(
                    payload=record["payload"],
                    snapshot=record["event_snapshot"],
                    expected_control_id=(
                        record["message_control_id"]
                    ),
                    expected_sending_application=(
                        worker_config.sending_application
                    ),
                    expected_processing_id=(
                        worker_config.processing_id
                    ),
                )

                if validation.get("valid") is not True:

                    raise ReconciliationSafetyError(
                        "Stored HL7 payload is invalid"
                    )

                if (
                    validation.get("message_type")
                    != record["message_type"]
                ):

                    raise ReconciliationSafetyError(
                        "Stored HL7 message type mismatch"
                    )

            # ---------------------------------------------
            # Perform atomic state transition and audit.
            # ---------------------------------------------

            result = (
                await apply_reconciliation_decision(
                    connection,
                    outbox_id=record["outbox_id"],
                    expected_status=expected_status,
                    expected_attempt_count=(
                        expected_attempt_count
                    ),
                    expected_control_id=(
                        expected_control_id
                    ),
                    decision=decision,
                    operator_identity=(
                        operator_identity
                    ),
                    reason=reason,
                    evidence_reference=(
                        evidence_reference
                    ),
                    max_attempts=(
                        retry_policy.max_attempts
                    ),
                )
            )

            return result


# =========================================================
# 5. Confirm delivery applied
# =========================================================

async def confirm_delivery_applied(
    *,
    delivery_sequence,
    expected_status,
    expected_attempt_count,
    expected_control_id,
    expected_payload_fingerprint,
    reason,
    evidence_reference,
    evidence_verified=False,
):

    return await execute_reconciliation(
        delivery_sequence=delivery_sequence,
        expected_status=expected_status,
        expected_attempt_count=(
            expected_attempt_count
        ),
        expected_control_id=expected_control_id,
        expected_payload_fingerprint=(
            expected_payload_fingerprint
        ),
        decision="confirm_applied",
        reason=reason,
        evidence_reference=evidence_reference,
        evidence_verified=evidence_verified,
    )


# =========================================================
# 6. Authorize controlled retransmission
# =========================================================

async def authorize_delivery_retry(
    *,
    delivery_sequence,
    expected_status,
    expected_attempt_count,
    expected_control_id,
    expected_payload_fingerprint,
    reason,
    evidence_reference,
    evidence_verified=False,
):

    return await execute_reconciliation(
        delivery_sequence=delivery_sequence,
        expected_status=expected_status,
        expected_attempt_count=(
            expected_attempt_count
        ),
        expected_control_id=expected_control_id,
        expected_payload_fingerprint=(
            expected_payload_fingerprint
        ),
        decision="authorize_retry",
        reason=reason,
        evidence_reference=evidence_reference,
        evidence_verified=evidence_verified,
    )