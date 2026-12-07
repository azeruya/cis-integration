
from collections.abc import Mapping

from app.database.connection import (
    get_db_pool,
)

from app.repositories.outbox_repository import (
    find_stale_delivery_claims,
    recover_stale_outbox_claim,
)

from app.outbound.delivery_service import (
    DeliveryOwnershipError,
    build_delivery_result,
)


# ---------------------------------------------------------
# Recovery service exceptions
# ---------------------------------------------------------

class RecoverySafetyError(RuntimeError):
    pass


# ---------------------------------------------------------
# Public stale claim inspection
# ---------------------------------------------------------

async def inspect_interrupted_deliveries(
    stale_after_seconds=120.0,
):

    """
    Detect stale delivery claims.

    Does not modify database records.
    Does not prove a worker has stopped.
    """

    pool = await get_db_pool()

    async with pool.acquire() as connection:

        return await find_stale_delivery_claims(
            connection,
            stale_after_seconds=stale_after_seconds,
        )


# ---------------------------------------------------------
# Transactional interrupted delivery recovery
# ---------------------------------------------------------

async def apply_interrupted_delivery_recovery(
    connection,
    stale_claim,
    *,
    worker_confirmed_stopped=False,
    stale_after_seconds=120.0,
):

    """
    Recover an abandoned delivery claim.

    The caller must independently confirm that
    the owning worker has stopped and cannot
    continue transmitting the claimed message.

    The caller owns the database transaction.
    """

    if not connection.is_in_transaction():

        raise RuntimeError(
            "Interrupted delivery recovery requires "
            "a database transaction"
        )

    if worker_confirmed_stopped is not True:

        raise RecoverySafetyError(
            "Owning worker must be confirmed stopped "
            "before recovery"
        )

    if not isinstance(stale_claim, Mapping):

        raise ValueError(
            "Stale claim must be a mapping"
        )

    if stale_claim.get("status") != "sending":

        raise ValueError(
            "Only sending claims can be recovered"
        )

    if stale_claim.get("destination_system") != "MINDRAY":

        raise ValueError(
            "Unsupported recovery destination"
        )

    updated = await recover_stale_outbox_claim(
        connection,

        outbox_id=stale_claim.get(
            "outbox_id"
        ),

        worker_id=stale_claim.get(
            "claimed_by"
        ),

        claim_token=stale_claim.get(
            "claim_token"
        ),

        expected_control_id=stale_claim.get(
            "message_control_id"
        ),

        stale_after_seconds=stale_after_seconds,
    )

    if updated is None:

        raise DeliveryOwnershipError(
            "Claim is no longer eligible for recovery"
        )

    result = build_delivery_result(
        updated
    )

    result["recovered"] = True

    result["automatic_retry_allowed"] = False

    return result


# ---------------------------------------------------------
# Public interrupted delivery recovery
# ---------------------------------------------------------

async def recover_interrupted_delivery(
    stale_claim,
    *,
    worker_confirmed_stopped=False,
    stale_after_seconds=120.0,
):

    """
    Move a confirmed abandoned delivery to
    needs_reconciliation.

    Returns only after successful commit.

    Never retransmits the HL7 message.
    """

    pool = await get_db_pool()

    async with pool.acquire() as connection:

        async with connection.transaction(
            isolation="read_committed",
        ):

            result = (
                await apply_interrupted_delivery_recovery(
                    connection,

                    stale_claim=stale_claim,

                    worker_confirmed_stopped=(
                        worker_confirmed_stopped
                    ),

                    stale_after_seconds=(
                        stale_after_seconds
                    ),
                )
            )

    return result
