
import asyncio

from dataclasses import dataclass

from app.outbound.tcp_client import (
    TCPConnectionError,
    TCPDeliveryUncertainError,
    TCPAckTimeoutError,
    TCPAckProtocolError,
)

from app.outbound.ack_parser import (
    ACKCorrelationError,
    ACKParseError,
)

from app.outbound.mllp import (
    MLLPProtocolError,
)


# ---------------------------------------------------------
# Classified delivery failure
# ---------------------------------------------------------

@dataclass(frozen=True)
class DeliveryFailure:

    category: str

    reason: str

    propagate: bool = False

    @property
    def safe_to_retry(self):

        return self.category == "safe_retry"


# ---------------------------------------------------------
# Transport failure classification
# ---------------------------------------------------------

def classify_transport_failure(error):

    """
    Classify an exception raised during an outbound
    delivery operation.

    Only confirmed pre-transmission connection
    failures authorize automatic retry.

    Unknown exceptions are handled conservatively.
    """

    if not isinstance(
        error,
        (Exception, asyncio.CancelledError),
    ):

        raise TypeError(
            "A delivery exception is required"
        )

    # -----------------------------------------------------
    # 1. Task cancellation
    # -----------------------------------------------------

    if isinstance(
        error,
        asyncio.CancelledError,
    ):

        return DeliveryFailure(
            category="uncertain",
            reason="DELIVERY_CANCELLED",
            propagate=True,
        )

    # -----------------------------------------------------
    # 2. ACK timeout
    # -----------------------------------------------------

    if isinstance(
        error,
        TCPAckTimeoutError,
    ):

        return DeliveryFailure(
            category="uncertain",
            reason="ACK_TIMEOUT",
        )

    # -----------------------------------------------------
    # 3. Invalid or mismatched acknowledgement
    # -----------------------------------------------------

    if isinstance(
        error,
        (
            TCPAckProtocolError,
            ACKCorrelationError,
            ACKParseError,
            MLLPProtocolError,
        ),
    ):

        return DeliveryFailure(
            category="uncertain",
            reason="ACK_PROTOCOL_ERROR",
        )

    # -----------------------------------------------------
    # 4. Other uncertain TCP delivery failures
    # -----------------------------------------------------

    if isinstance(
        error,
        TCPDeliveryUncertainError,
    ):

        return DeliveryFailure(
            category="uncertain",
            reason="CONNECTION_LOST",
        )

    # -----------------------------------------------------
    # 5. Confirmed pre-transmission connection failure
    # -----------------------------------------------------

    if isinstance(
        error,
        TCPConnectionError,
    ):

        return DeliveryFailure(
            category="safe_retry",
            reason="CONNECTION_FAILED",
        )

    # -----------------------------------------------------
    # 6. Unexpected exceptions
    # -----------------------------------------------------

    return DeliveryFailure(
        category="uncertain",
        reason="UNKNOWN_DELIVERY_OUTCOME",
        propagate=True,
    )
