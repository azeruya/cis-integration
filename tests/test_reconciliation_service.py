import asyncio

from unittest.mock import AsyncMock

import pytest

from app.outbound import reconciliation_service as service


# =========================================================
# Helpers
# =========================================================

def run_async(coroutine):

    return asyncio.run(coroutine)


@pytest.fixture
def valid_arguments():

    return {
        "delivery_sequence": 1837,
        "expected_status": "needs_reconciliation",
        "expected_attempt_count": 1,
        "expected_control_id": "test-control-id",
        "expected_payload_fingerprint": "a" * 64,
        "reason": "Synthetic reconciliation test",
        "evidence_reference": "TEST-EVIDENCE-001",
        "evidence_verified": True,
    }


@pytest.fixture
def enabled_reconciliation(monkeypatch):

    monkeypatch.setenv(
        "CIS_RECONCILIATION_ENABLED",
        "true",
    )


@pytest.fixture
def blocked_database(monkeypatch):

    mock = AsyncMock(
        side_effect=AssertionError(
            "Database access should not occur"
        )
    )

    monkeypatch.setattr(
        service,
        "get_db_pool",
        mock,
    )

    return mock


# =========================================================
# A. Administrative authorization
# =========================================================

@pytest.mark.parametrize(
    "enabled",
    [
        None,
        "",
        "false",
        "False",
        "TRUE",
        "1",
        "yes",
    ],
)
def test_reconciliation_disabled(
    monkeypatch,
    valid_arguments,
    blocked_database,
    enabled,
):

    if enabled is None:

        monkeypatch.delenv(
            "CIS_RECONCILIATION_ENABLED",
            raising=False,
        )

    else:

        monkeypatch.setenv(
            "CIS_RECONCILIATION_ENABLED",
            enabled,
        )

    with pytest.raises(
        service.ReconciliationAuthorizationError
    ):

        run_async(
            service.confirm_delivery_applied(
                **valid_arguments
            )
        )

    blocked_database.assert_not_awaited()


def test_retry_disabled(
    monkeypatch,
    valid_arguments,
    blocked_database,
):

    monkeypatch.setenv(
        "CIS_RECONCILIATION_ENABLED",
        "false",
    )

    with pytest.raises(
        service.ReconciliationAuthorizationError
    ):

        run_async(
            service.authorize_delivery_retry(
                **valid_arguments
            )
        )

    blocked_database.assert_not_awaited()


# =========================================================
# B. Explicit evidence verification
# =========================================================

@pytest.mark.parametrize(
    "verified",
    [
        False,
        None,
        1,
        "true",
    ],
)
def test_unverified_evidence_rejected(
    enabled_reconciliation,
    valid_arguments,
    blocked_database,
    verified,
):

    valid_arguments["evidence_verified"] = verified

    with pytest.raises(
        service.ReconciliationSafetyError,
        match="Explicit evidence verification",
    ):

        run_async(
            service.confirm_delivery_applied(
                **valid_arguments
            )
        )

    blocked_database.assert_not_awaited()


# =========================================================
# C. Delivery sequence validation
# =========================================================

@pytest.mark.parametrize(
    "sequence",
    [
        0,
        -1,
        True,
        "1837",
        1.5,
        None,
    ],
)
def test_invalid_delivery_sequence(sequence):

    with pytest.raises(ValueError):

        service.validate_delivery_sequence(
            sequence
        )


@pytest.mark.parametrize(
    "sequence",
    [1, 1837, 999999],
)
def test_valid_delivery_sequence(sequence):

    service.validate_delivery_sequence(
        sequence
    )


# =========================================================
# D. Expected delivery status
# =========================================================

@pytest.mark.parametrize(
    "status",
    [
        "pending",
        "sending",
        "sent",
        "retry",
        "acknowledged",
        "resolved",
        "",
        None,
    ],
)
def test_invalid_expected_status(
    enabled_reconciliation,
    valid_arguments,
    blocked_database,
    status,
):

    valid_arguments["expected_status"] = status

    with pytest.raises(
        service.ReconciliationSafetyError
    ):

        run_async(
            service.confirm_delivery_applied(
                **valid_arguments
            )
        )

    blocked_database.assert_not_awaited()


# =========================================================
# E. Expected attempt count
# =========================================================

@pytest.mark.parametrize(
    "attempt_count",
    [
        0,
        -1,
        True,
        "1",
        1.5,
        None,
    ],
)
def test_invalid_expected_attempt_count(
    enabled_reconciliation,
    valid_arguments,
    blocked_database,
    attempt_count,
):

    valid_arguments[
        "expected_attempt_count"
    ] = attempt_count

    with pytest.raises(ValueError):

        run_async(
            service.confirm_delivery_applied(
                **valid_arguments
            )
        )

    blocked_database.assert_not_awaited()


# =========================================================
# F. Payload fingerprint validation
# =========================================================

@pytest.mark.parametrize(
    "fingerprint",
    [
        "",
        "a" * 63,
        "a" * 65,
        "g" * 64,
        "A" * 64,
        None,
        123,
    ],
)
def test_invalid_payload_fingerprint(
    enabled_reconciliation,
    valid_arguments,
    blocked_database,
    fingerprint,
):

    valid_arguments[
        "expected_payload_fingerprint"
    ] = fingerprint

    with pytest.raises(
        ValueError,
        match="Invalid SHA-256",
    ):

        run_async(
            service.confirm_delivery_applied(
                **valid_arguments
            )
        )

    blocked_database.assert_not_awaited()


# =========================================================
# G. Required administrative information
# =========================================================

@pytest.mark.parametrize(
    "field",
    [
        "expected_control_id",
        "reason",
        "evidence_reference",
    ],
)
@pytest.mark.parametrize(
    "value",
    [
        "",
        "   ",
        None,
        123,
        "Invalid\nvalue",
        "Invalid\rvalue",
        "Invalid\x00value",
    ],
)
def test_invalid_required_fields(
    enabled_reconciliation,
    valid_arguments,
    blocked_database,
    field,
    value,
):

    valid_arguments[field] = value

    with pytest.raises(ValueError):

        run_async(
            service.confirm_delivery_applied(
                **valid_arguments
            )
        )

    blocked_database.assert_not_awaited()


@pytest.mark.parametrize(
    "field,value",
    [
        ("expected_control_id", "x" * 1025),
        ("reason", "x" * 2001),
        ("evidence_reference", "x" * 2001),
    ],
)
def test_required_field_length_limit(
    enabled_reconciliation,
    valid_arguments,
    blocked_database,
    field,
    value,
):

    valid_arguments[field] = value

    with pytest.raises(ValueError):

        run_async(
            service.confirm_delivery_applied(
                **valid_arguments
            )
        )

    blocked_database.assert_not_awaited()


def test_required_text_normalization():

    result = service.validate_required_text(
        "  Verified evidence  ",
        "reason",
        2000,
    )

    assert result == "Verified evidence"


# =========================================================
# H. Unsupported reconciliation decision
# =========================================================

@pytest.mark.parametrize(
    "decision",
    [
        "skip",
        "force_ack",
        "delete",
        "",
        None,
    ],
)
def test_unsupported_decision(
    enabled_reconciliation,
    valid_arguments,
    blocked_database,
    decision,
):

    with pytest.raises(
        ValueError,
        match="Unsupported reconciliation decision",
    ):

        run_async(
            service.execute_reconciliation(
                decision=decision,
                **valid_arguments,
            )
        )

    blocked_database.assert_not_awaited()


# =========================================================
# I. Database safety restriction
# =========================================================

@pytest.mark.parametrize(
    "database_name",
    [
        "cis_db",
        "cis_db_concurrency",
        "cis_db_simrs_uat",
        "postgres",
        "hospital_production",
    ],
)
def test_wrong_database_rejected(database_name):

    connection = AsyncMock()

    connection.fetchrow.return_value = {
        "database_name": database_name,
        "server_address": "127.0.0.1",
    }

    with pytest.raises(
        service.ReconciliationSafetyError,
        match="restricted",
    ):

        run_async(
            service.verify_reconciliation_database(
                connection
            )
        )


@pytest.mark.parametrize(
    "server_address",
    [
        "192.168.1.10",
        "10.0.0.5",
        "172.16.0.10",
        "8.8.8.8",
        "2001:db8::1",
    ],
)
def test_remote_database_rejected(server_address):

    connection = AsyncMock()

    connection.fetchrow.return_value = {
        "database_name": "cis_db_delivery_test",
        "server_address": server_address,
    }

    with pytest.raises(
        service.ReconciliationSafetyError,
        match="local PostgreSQL",
    ):

        run_async(
            service.verify_reconciliation_database(
                connection
            )
        )


@pytest.mark.parametrize(
    "server_address",
    [
        "127.0.0.1",
        "::1",
        None,
    ],
)
def test_local_database_accepted(server_address):

    connection = AsyncMock()

    connection.fetchrow.return_value = {
        "database_name": "cis_db_delivery_test",
        "server_address": server_address,
    }

    run_async(
        service.verify_reconciliation_database(
            connection
        )
    )

    query = (
        connection.fetchrow.call_args.args[0]
    )

    # Regression test for PostgreSQL inet address
    # normalization.

    assert "host(inet_server_addr())" in query


# =========================================================
# J. Operator identity
# =========================================================

def test_operator_identity_from_os_account(
    monkeypatch,
):

    class Account:

        pw_name = "synthetic-admin"

    monkeypatch.setattr(
        service.os,
        "geteuid",
        lambda: 1001,
    )

    monkeypatch.setattr(
        service.pwd,
        "getpwuid",
        lambda uid: Account(),
    )

    identity = (
        service.get_local_operator_identity()
    )

    assert identity == "os:synthetic-admin"


# =========================================================
# K. Public service wrapper behavior
# =========================================================

@pytest.mark.parametrize(
    "function_name,expected_decision",
    [
        (
            "confirm_delivery_applied",
            "confirm_applied",
        ),
        (
            "authorize_delivery_retry",
            "authorize_retry",
        ),
    ],
)
def test_public_service_wrapper(
    monkeypatch,
    valid_arguments,
    function_name,
    expected_decision,
):

    expected_result = {
        "decision": expected_decision,
        "status": (
            "resolved"
            if expected_decision == "confirm_applied"
            else "retry"
        ),
    }

    mock = AsyncMock(
        return_value=expected_result
    )

    monkeypatch.setattr(
        service,
        "execute_reconciliation",
        mock,
    )

    function = getattr(
        service,
        function_name,
    )

    result = run_async(
        function(**valid_arguments)
    )

    assert result == expected_result

    mock.assert_awaited_once_with(
        decision=expected_decision,
        **valid_arguments,
    )