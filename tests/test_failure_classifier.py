
import asyncio

import pytest

from app.outbound.failure_classifier import (
    DeliveryFailure,
    classify_transport_failure,
)

from app.outbound.tcp_client import (
    TCPClientError,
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
# Known transport failures
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "exception_type,category,reason,propagate",
    [
        (
            TCPConnectionError,
            "safe_retry",
            "CONNECTION_FAILED",
            False,
        ),
        (
            TCPAckTimeoutError,
            "uncertain",
            "ACK_TIMEOUT",
            False,
        ),
        (
            TCPAckProtocolError,
            "uncertain",
            "ACK_PROTOCOL_ERROR",
            False,
        ),
        (
            TCPDeliveryUncertainError,
            "uncertain",
            "CONNECTION_LOST",
            False,
        ),
        (
            ACKCorrelationError,
            "uncertain",
            "ACK_PROTOCOL_ERROR",
            False,
        ),
        (
            ACKParseError,
            "uncertain",
            "ACK_PROTOCOL_ERROR",
            False,
        ),
        (
            MLLPProtocolError,
            "uncertain",
            "ACK_PROTOCOL_ERROR",
            False,
        ),
        (
            asyncio.CancelledError,
            "uncertain",
            "DELIVERY_CANCELLED",
            True,
        ),
    ],
)
def test_known_failure_classification(
    exception_type,
    category,
    reason,
    propagate,
):

    error = exception_type(
        "Synthetic test failure"
    )

    failure = classify_transport_failure(
        error
    )

    assert isinstance(
        failure,
        DeliveryFailure,
    )

    assert failure.category == category

    assert failure.reason == reason

    assert failure.propagate is propagate

    assert failure.safe_to_retry is (
        category == "safe_retry"
    )


# ---------------------------------------------------------
# Generic exceptions must not authorize retries
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "error",
    [
        TimeoutError("Timeout"),
        asyncio.TimeoutError("Timeout"),
        ConnectionRefusedError("Refused"),
        ConnectionResetError("Reset"),
        OSError("Network error"),
        RuntimeError("Unexpected error"),
        ValueError("Invalid value"),
        TCPClientError("Generic TCP error"),
    ],
)
def test_unknown_failure_is_conservative(error):

    failure = classify_transport_failure(
        error
    )

    assert failure.category == "uncertain"

    assert (
        failure.reason
        == "UNKNOWN_DELIVERY_OUTCOME"
    )

    assert failure.safe_to_retry is False

    assert failure.propagate is True


# ---------------------------------------------------------
# Invalid input
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "error",
    [
        None,
        "Connection error",
        123,
        {},
        KeyboardInterrupt(),
        SystemExit(),
    ],
)
def test_invalid_failure_input(error):

    with pytest.raises(TypeError):

        classify_transport_failure(
            error
        )


# ---------------------------------------------------------
# Operational information privacy
# ---------------------------------------------------------

def test_exception_message_not_in_classification():

    sensitive_text = (
        "Synthetic patient information"
    )

    error = TCPConnectionError(
        sensitive_text
    )

    failure = classify_transport_failure(
        error
    )

    assert sensitive_text not in repr(
        failure
    )


# ---------------------------------------------------------
# Exception subclass handling
# ---------------------------------------------------------

def test_specialized_ack_timeout_classification():

    error = TCPAckTimeoutError(
        "Timeout"
    )

    assert isinstance(
        error,
        TCPDeliveryUncertainError,
    )

    failure = classify_transport_failure(
        error
    )

    assert failure.reason == "ACK_TIMEOUT"


def test_specialized_ack_protocol_classification():

    error = TCPAckProtocolError(
        "Invalid ACK"
    )

    assert isinstance(
        error,
        TCPDeliveryUncertainError,
    )

    failure = classify_transport_failure(
        error
    )

    assert (
        failure.reason
        == "ACK_PROTOCOL_ERROR"
    )
