
import asyncio

from app.outbound.outbox_service import (
    claim_next_outbox_message,
)

from app.outbound.delivery_service import (
    record_delivery_ack,
    record_safe_delivery_failure,
)

from app.outbound.failure_service import (
    record_transport_failure,
)

from app.outbound.ack_parser import (
    ACKCorrelationError,
)

from app.outbound.retry_policy import (
    RetryPolicy,
    DEFAULT_RETRY_POLICY,
)


# ---------------------------------------------------------
# Outbound ADT worker
# ---------------------------------------------------------

class OutboundADTWorker:

    def __init__(
        self,
        client,
        worker_id,
        retry_policy=DEFAULT_RETRY_POLICY,
        sending_application="CIS",
        processing_id="T",
    ):

        if (
            not isinstance(worker_id, str)
            or not worker_id.strip()
            or len(worker_id.strip()) > 128
        ):

            raise ValueError(
                "Invalid worker ID"
            )

        if not isinstance(
            retry_policy,
            RetryPolicy,
        ):

            raise ValueError(
                "Valid retry policy is required"
            )

        if (
            not isinstance(
                sending_application,
                str,
            )
            or not sending_application.strip()
        ):

            raise ValueError(
                "Sending application is required"
            )

        if processing_id not in (
            "P",
            "T",
            "D",
        ):

            raise ValueError(
                "Invalid HL7 processing ID"
            )

        if not callable(
            getattr(
                client,
                "send_message",
                None,
            )
        ):

            raise ValueError(
                "Valid outbound TCP client is required"
            )

        self.client = client

        self.worker_id = worker_id.strip()

        self.retry_policy = retry_policy

        self.sending_application = (
            sending_application
        )

        self.processing_id = processing_id

        self._processing_lock = asyncio.Lock()


    # -----------------------------------------------------
    # Process a single outbound message
    # -----------------------------------------------------

    async def process_once(self):

        """
        Process at most one eligible outbox message.

        Returns operational result metadata.

        Does not sleep or continuously poll.
        """

        async with self._processing_lock:

            return await self._process_once()


    async def _process_once(self):

        # -------------------------------------------------
        # 1. Prepare and claim next message
        # -------------------------------------------------

        claimed = await claim_next_outbox_message(
            worker_id=self.worker_id,
            sending_application=(
                self.sending_application
            ),
            processing_id=self.processing_id,
        )

        if claimed is None:

            return {
                "processed": False,
                "outcome": "idle",
            }

        # -------------------------------------------------
        # 2. Enforce current runtime attempt limit
        # -------------------------------------------------

        if (
            claimed["attempt_count"]
            > self.retry_policy.max_attempts
        ):

            result = await record_safe_delivery_failure(
                claimed,
                reason="ATTEMPT_LIMIT_CHANGED",
                policy=self.retry_policy,
            )

            return {
                **result,
                "processed": True,
                "outcome": "attempt_limit_exceeded",
            }

        # -------------------------------------------------
        # 3. Perform the network exchange
        # -------------------------------------------------

        try:

            ack = await self.client.send_message(
                payload=claimed["payload"],
                expected_control_id=(
                    claimed["message_control_id"]
                ),
                expected_event_code=(
                    claimed["message_type"]
                    .split("^")[1]
                ),
            )

        # -------------------------------------------------
        # 4. Handle cancellation conservatively
        # -------------------------------------------------

        except asyncio.CancelledError as error:

            try:

                await record_transport_failure(
                    claimed,
                    error,
                    policy=self.retry_policy,
                )

            finally:

                # Never swallow task cancellation.
                raise error

        # -------------------------------------------------
        # 5. Handle transport failures
        # -------------------------------------------------

        except Exception as error:

            result = await record_transport_failure(
                claimed,
                error,
                policy=self.retry_policy,
            )

            if result["propagate_exception"]:

                raise

            return {
                **result,
                "processed": True,
                "outcome": "transport_failure",
            }

        # -------------------------------------------------
        # 6. Persist the gateway acknowledgement
        # -------------------------------------------------

        # This must remain outside the network try block.
        #
        # A database completion failure is not a
        # transport failure and must not trigger
        # another HL7 transmission.

        try:

            result = await record_delivery_ack(
                claimed,
                ack,
            )

        except ACKCorrelationError as error:

            # Defensive correlation check at the
            # persistence boundary has failed.

            result = await record_transport_failure(
                claimed,
                error,
                policy=self.retry_policy,
            )

            if result["propagate_exception"]:

                raise

            return {
                **result,
                "processed": True,
                "outcome": "transport_failure",
            }

        return {
            **result,
            "processed": True,
            "outcome": "ack_received",
        }
