import asyncio
import json

from unittest.mock import AsyncMock

import pytest

from app.outbound import reconcile as cli

from app.outbound.adt_validator import (
    ADTValidationError,
)

from app.outbound.reconciliation_service import (
    ReconciliationServiceError,
    ReconciliationAuthorizationError,
)

from app.repositories.reconciliation_repository import (
    ReconciliationStateError,
)


# =========================================================
# Helpers
# =========================================================

def run_async(coroutine):

    return asyncio.run(coroutine)


def parse_arguments(arguments):

    return cli.build_parser().parse_args(arguments)


@pytest.fixture
def delivery():

    return {
        "delivery_sequence": 1837,
        "message_type": "ADT^A02",
        "message_control_id": "synthetic-control-id",
        "status": "needs_reconciliation",
        "attempt_count": 1,
        "payload_available": True,
        "payload_fingerprint": "a" * 64,
    }


@pytest.fixture
def mutation_arguments():

    return [
        "--reason",
        "Synthetic reconciliation test",
        "--evidence",
        "SYNTHETIC-EVIDENCE-001",
        "--evidence-verified",
    ]


@pytest.fixture
def safe_environment(monkeypatch):

    monkeypatch.setenv(
        "DB_NAME",
        "cis_db_delivery_test",
    )

    monkeypatch.setenv(
        "CIS_RECONCILIATION_ENABLED",
        "true",
    )


# =========================================================
# A. Argument parsing
# =========================================================

def test_list_default_limit():

    args = parse_arguments(["list"])

    assert args.command == "list"

    assert args.limit == 50


@pytest.mark.parametrize(
    "limit",
    [1, 50, 200],
)
def test_valid_list_limit(limit):

    args = parse_arguments(
        ["list", "--limit", str(limit)]
    )

    assert args.limit == limit


@pytest.mark.parametrize(
    "limit",
    ["0", "-1", "201", "abc", "1.5"],
)
def test_invalid_list_limit(limit):

    with pytest.raises(SystemExit) as exc:

        parse_arguments(
            ["list", "--limit", limit]
        )

    assert exc.value.code == 2


def test_inspect_valid_sequence():

    args = parse_arguments(
        ["inspect", "1837"]
    )

    assert args.delivery_sequence == 1837


@pytest.mark.parametrize(
    "sequence",
    ["0", "-1", "abc", "1.5"],
)
def test_invalid_delivery_sequence(sequence):

    with pytest.raises(SystemExit) as exc:

        parse_arguments(
            ["inspect", sequence]
        )

    assert exc.value.code == 2


@pytest.mark.parametrize(
    "command",
    ["confirm-applied", "authorize-retry"],
)
def test_valid_mutation_arguments(
    command,
    mutation_arguments,
):

    args = parse_arguments(
        [command, "1837"]
        + mutation_arguments
    )

    assert args.command == command

    assert args.delivery_sequence == 1837

    assert args.evidence_verified is True


@pytest.mark.parametrize(
    "command",
    ["confirm-applied", "authorize-retry"],
)
@pytest.mark.parametrize(
    "missing_argument",
    ["--reason", "--evidence"],
)
def test_missing_required_mutation_argument(
    command,
    missing_argument,
    mutation_arguments,
):

    arguments = list(mutation_arguments)

    index = arguments.index(missing_argument)

    del arguments[index:index + 2]

    with pytest.raises(SystemExit) as exc:

        parse_arguments(
            [command, "1837"] + arguments
        )

    assert exc.value.code == 2


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        ["skip", "1837"],
        ["force-ack", "1837"],
        ["delete", "1837"],
    ],
)
def test_unsupported_commands(arguments):

    with pytest.raises(SystemExit) as exc:

        parse_arguments(arguments)

    assert exc.value.code == 2

# =========================================================
# B. CLI environment safety
# =========================================================

@pytest.mark.parametrize(
    "database_name",
    [
        None,
        "cis_db",
        "cis_db_simrs_uat",
        "cis_db_concurrency",
        "cis_db_reconciliation_test",
        "hospital_production",
    ],
)
def test_wrong_database_rejected(
    monkeypatch,
    database_name,
):

    if database_name is None:

        monkeypatch.delenv(
            "DB_NAME",
            raising=False,
        )

    else:

        monkeypatch.setenv(
            "DB_NAME",
            database_name,
        )

    args = parse_arguments(["list"])

    with pytest.raises(
        ReconciliationServiceError,
        match="CLI requires",
    ):

        cli.validate_cli_environment(args)


@pytest.mark.parametrize(
    "command",
    ["confirm-applied", "authorize-retry"],
)
def test_disabled_mutation_rejected(
    monkeypatch,
    safe_environment,
    mutation_arguments,
    command,
):

    monkeypatch.setenv(
        "CIS_RECONCILIATION_ENABLED",
        "false",
    )

    args = parse_arguments(
        [command, "1837"]
        + mutation_arguments
    )

    with pytest.raises(
        ReconciliationAuthorizationError,
        match="disabled",
    ):

        cli.validate_cli_environment(args)


@pytest.mark.parametrize(
    "command",
    ["confirm-applied", "authorize-retry"],
)
def test_missing_evidence_verification(
    safe_environment,
    mutation_arguments,
    command,
):

    arguments = [
        value
        for value in mutation_arguments
        if value != "--evidence-verified"
    ]

    args = parse_arguments(
        [command, "1837"] + arguments
    )

    with pytest.raises(
        ReconciliationServiceError,
        match="evidence-verified",
    ):

        cli.validate_cli_environment(args)


@pytest.mark.parametrize(
    "command",
    ["confirm-applied", "authorize-retry"],
)
def test_valid_mutation_environment(
    safe_environment,
    mutation_arguments,
    command,
):

    args = parse_arguments(
        [command, "1837"]
        + mutation_arguments
    )

    cli.validate_cli_environment(args)


@pytest.mark.parametrize(
    "arguments",
    [
        ["list"],
        ["inspect", "1837"],
    ],
)
def test_read_only_commands_allowed_when_disabled(
    monkeypatch,
    safe_environment,
    arguments,
):

    monkeypatch.setenv(
        "CIS_RECONCILIATION_ENABLED",
        "false",
    )

    args = parse_arguments(arguments)

    cli.validate_cli_environment(args)

# =========================================================
# C. Interactive confirmation
# =========================================================

@pytest.mark.parametrize(
    "command,response",
    [
        (
            "confirm-applied",
            "CONFIRM APPLIED 1837",
        ),
        (
            "authorize-retry",
            "AUTHORIZE RETRY 1837",
        ),
    ],
)
def test_exact_confirmation_accepted(
    monkeypatch,
    delivery,
    mutation_arguments,
    command,
    response,
):

    args = parse_arguments(
        [command, "1837"]
        + mutation_arguments
    )

    monkeypatch.setattr(
        "builtins.input",
        lambda prompt: response,
    )

    assert cli.request_confirmation(
        args,
        delivery,
    ) is True


@pytest.mark.parametrize(
    "response",
    [
        "",
        "cancel",
        "yes",
        "confirm applied 1837",
        "CONFIRM APPLIED 1838",
        "AUTHORIZE RETRY 1837",
        "CONFIRM APPLIED 1837 ",
    ],
)
def test_incorrect_confirmation_rejected(
    monkeypatch,
    delivery,
    mutation_arguments,
    response,
):

    args = parse_arguments(
        ["confirm-applied", "1837"]
        + mutation_arguments
    )

    monkeypatch.setattr(
        "builtins.input",
        lambda prompt: response,
    )

    assert cli.request_confirmation(
        args,
        delivery,
    ) is False


def test_confirmation_eof_cancels_operation(
    monkeypatch,
    delivery,
    mutation_arguments,
):

    args = parse_arguments(
        ["authorize-retry", "1837"]
        + mutation_arguments
    )

    def raise_eof(prompt):

        raise EOFError

    monkeypatch.setattr(
        "builtins.input",
        raise_eof,
    )

    assert cli.request_confirmation(
        args,
        delivery,
    ) is False

# =========================================================
# D. Read-only command dispatch
# =========================================================

def test_list_command_dispatch(
    monkeypatch,
    delivery,
    capsys,
):

    mock = AsyncMock(
        return_value=[delivery]
    )

    monkeypatch.setattr(
        cli,
        "list_reconciliation_candidates",
        mock,
    )

    args = parse_arguments(
        ["list", "--limit", "20"]
    )

    result = run_async(
        cli.execute_command(args)
    )

    assert result == 0

    mock.assert_awaited_once_with(
        limit=20
    )

    output = capsys.readouterr().out

    assert "1837" in output

    assert "needs_reconciliation" in output

    assert "Candidates returned: 1" in output


def test_empty_candidate_list(
    monkeypatch,
    capsys,
):

    mock = AsyncMock(return_value=[])

    monkeypatch.setattr(
        cli,
        "list_reconciliation_candidates",
        mock,
    )

    args = parse_arguments(["list"])

    result = run_async(
        cli.execute_command(args)
    )

    assert result == 0

    assert (
        "No reconciliation candidates found."
        in capsys.readouterr().out
    )


def test_inspect_command_dispatch(
    monkeypatch,
    delivery,
    capsys,
):

    mock = AsyncMock(
        return_value={
            "delivery": delivery,
            "history": [],
        }
    )

    monkeypatch.setattr(
        cli,
        "inspect_reconciliation_candidate",
        mock,
    )

    args = parse_arguments(
        ["inspect", "1837"]
    )

    result = run_async(
        cli.execute_command(args)
    )

    assert result == 0

    mock.assert_awaited_once_with(1837)

    output = json.loads(
        capsys.readouterr().out
    )

    assert output["delivery"] == delivery

    assert output["history"] == []

    assert "payload" not in output["delivery"]

    assert (
        "event_snapshot"
        not in output["delivery"]
    )


# =========================================================
# E. Mutation dispatch
# =========================================================

@pytest.mark.parametrize(
    "command,function_name,other_function,status",
    [
        (
            "confirm-applied",
            "confirm_delivery_applied",
            "authorize_delivery_retry",
            "resolved",
        ),
        (
            "authorize-retry",
            "authorize_delivery_retry",
            "confirm_delivery_applied",
            "retry",
        ),
    ],
)
def test_mutation_dispatch_preserves_expected_state(
    monkeypatch,
    delivery,
    mutation_arguments,
    capsys,
    command,
    function_name,
    other_function,
    status,
):

    inspect_mock = AsyncMock(
        return_value={
            "delivery": delivery,
            "history": [],
        }
    )

    mutation_mock = AsyncMock(
        return_value={
            "delivery_sequence": 1837,
            "status": status,
        }
    )

    other_mock = AsyncMock()

    monkeypatch.setattr(
        cli,
        "inspect_reconciliation_candidate",
        inspect_mock,
    )

    monkeypatch.setattr(
        cli,
        function_name,
        mutation_mock,
    )

    monkeypatch.setattr(
        cli,
        other_function,
        other_mock,
    )

    monkeypatch.setattr(
        cli,
        "request_confirmation",
        lambda args, record: True,
    )

    args = parse_arguments(
        [command, "1837"]
        + mutation_arguments
    )

    result = run_async(
        cli.execute_command(args)
    )

    assert result == 0

    inspect_mock.assert_awaited_once_with(
        1837
    )

    mutation_mock.assert_awaited_once_with(
        delivery_sequence=1837,
        expected_status="needs_reconciliation",
        expected_attempt_count=1,
        expected_control_id="synthetic-control-id",
        expected_payload_fingerprint="a" * 64,
        reason="Synthetic reconciliation test",
        evidence_reference="SYNTHETIC-EVIDENCE-001",
        evidence_verified=True,
    )

    other_mock.assert_not_awaited()

    assert (
        "Reconciliation committed successfully."
        in capsys.readouterr().out
    )


@pytest.mark.parametrize(
    "command",
    ["confirm-applied", "authorize-retry"],
)
def test_cancelled_mutation_does_not_call_service(
    monkeypatch,
    delivery,
    mutation_arguments,
    capsys,
    command,
):

    monkeypatch.setattr(
        cli,
        "inspect_reconciliation_candidate",
        AsyncMock(
            return_value={
                "delivery": delivery,
                "history": [],
            }
        ),
    )

    confirm_mock = AsyncMock()

    retry_mock = AsyncMock()

    monkeypatch.setattr(
        cli,
        "confirm_delivery_applied",
        confirm_mock,
    )

    monkeypatch.setattr(
        cli,
        "authorize_delivery_retry",
        retry_mock,
    )

    monkeypatch.setattr(
        cli,
        "request_confirmation",
        lambda args, record: False,
    )

    args = parse_arguments(
        [command, "1837"]
        + mutation_arguments
    )

    result = run_async(
        cli.execute_command(args)
    )

    assert result == 1

    confirm_mock.assert_not_awaited()

    retry_mock.assert_not_awaited()

    assert (
        "No changes were made."
        in capsys.readouterr().out
    )


@pytest.mark.parametrize(
    "field,value,error_message",
    [
        (
            "status",
            "acknowledged",
            "not in a reconcilable state",
        ),
        (
            "status",
            "resolved",
            "not in a reconcilable state",
        ),
        (
            "status",
            "sending",
            "not in a reconcilable state",
        ),
        (
            "status",
            "pending",
            "not in a reconcilable state",
        ),
        (
            "payload_available",
            False,
            "payload is unavailable",
        ),
        (
            "payload_fingerprint",
            None,
            "fingerprint is unavailable",
        ),
        (
            "attempt_count",
            0,
            "no recorded attempts",
        ),
    ],
)
def test_invalid_delivery_rejected_before_confirmation(
    monkeypatch,
    delivery,
    mutation_arguments,
    field,
    value,
    error_message,
):

    delivery[field] = value

    monkeypatch.setattr(
        cli,
        "inspect_reconciliation_candidate",
        AsyncMock(
            return_value={
                "delivery": delivery,
                "history": [],
            }
        ),
    )

    confirm_mock = AsyncMock()

    monkeypatch.setattr(
        cli,
        "confirm_delivery_applied",
        confirm_mock,
    )

    def unexpected_confirmation(*args):

        raise AssertionError(
            "Confirmation should not be requested"
        )

    monkeypatch.setattr(
        cli,
        "request_confirmation",
        unexpected_confirmation,
    )

    args = parse_arguments(
        ["confirm-applied", "1837"]
        + mutation_arguments
    )

    with pytest.raises(
        ReconciliationServiceError,
        match=error_message,
    ):

        run_async(
            cli.execute_command(args)
        )

    confirm_mock.assert_not_awaited()

# =========================================================
# F. Database lifecycle
# =========================================================

def test_database_lifecycle_success(
    monkeypatch,
    safe_environment,
):

    connect_mock = AsyncMock()

    close_mock = AsyncMock()

    command_mock = AsyncMock(
        return_value=0
    )

    monkeypatch.setattr(
        cli,
        "connect_to_db",
        connect_mock,
    )

    monkeypatch.setattr(
        cli,
        "close_db_connection",
        close_mock,
    )

    monkeypatch.setattr(
        cli,
        "execute_command",
        command_mock,
    )

    args = parse_arguments(["list"])

    result = run_async(
        cli.run_cli(args)
    )

    assert result == 0

    connect_mock.assert_awaited_once()

    command_mock.assert_awaited_once_with(
        args
    )

    close_mock.assert_awaited_once()


def test_database_closed_after_command_failure(
    monkeypatch,
    safe_environment,
):

    connect_mock = AsyncMock()

    close_mock = AsyncMock()

    monkeypatch.setattr(
        cli,
        "connect_to_db",
        connect_mock,
    )

    monkeypatch.setattr(
        cli,
        "close_db_connection",
        close_mock,
    )

    monkeypatch.setattr(
        cli,
        "execute_command",
        AsyncMock(
            side_effect=RuntimeError(
                "Synthetic command failure"
            )
        ),
    )

    args = parse_arguments(["list"])

    with pytest.raises(
        RuntimeError,
        match="Synthetic command failure",
    ):

        run_async(
            cli.run_cli(args)
        )

    connect_mock.assert_awaited_once()

    close_mock.assert_awaited_once()


def test_invalid_environment_prevents_connection(
    monkeypatch,
):

    monkeypatch.setenv(
        "DB_NAME",
        "cis_db",
    )

    connect_mock = AsyncMock()

    close_mock = AsyncMock()

    monkeypatch.setattr(
        cli,
        "connect_to_db",
        connect_mock,
    )

    monkeypatch.setattr(
        cli,
        "close_db_connection",
        close_mock,
    )

    args = parse_arguments(["list"])

    with pytest.raises(
        ReconciliationServiceError
    ):

        run_async(
            cli.run_cli(args)
        )

    connect_mock.assert_not_awaited()

    close_mock.assert_not_awaited()


# =========================================================
# G. CLI exit codes and safe error handling
# =========================================================

@pytest.mark.parametrize(
    "exception,expected_message,exit_code",
    [
        (
            ReconciliationServiceError(
                "Delivery state changed"
            ),
            "Reconciliation rejected",
            1,
        ),
        (
            ReconciliationStateError(
                "Retry limit exhausted"
            ),
            "Reconciliation rejected",
            1,
        ),
        (
            ValueError(
                "Invalid input"
            ),
            "Reconciliation rejected",
            1,
        ),
        (
            ADTValidationError(
                "SYNTHETIC-SENSITIVE-HL7"
            ),
            "Stored HL7 validation failed",
            1,
        ),
        (
            RuntimeError(
                "SYNTHETIC-SENSITIVE-DATABASE-ERROR"
            ),
            "Reconciliation operation failed",
            1,
        ),
        (
            KeyboardInterrupt(),
            "Operation interrupted",
            130,
        ),
    ],
)
def test_main_error_handling(
    monkeypatch,
    capsys,
    exception,
    expected_message,
    exit_code,
):

    monkeypatch.setattr(
        cli,
        "run_cli",
        AsyncMock(
            side_effect=exception
        ),
    )

    result = cli.main(["list"])

    assert result == exit_code

    output = capsys.readouterr().err

    assert expected_message in output

    assert (
        "SYNTHETIC-SENSITIVE-HL7"
        not in output
    )

    assert (
        "SYNTHETIC-SENSITIVE-DATABASE-ERROR"
        not in output
    )


@pytest.mark.parametrize(
    "exit_code",
    [0, 1],
)
def test_main_returns_command_exit_code(
    monkeypatch,
    exit_code,
):

    mock = AsyncMock(
        return_value=exit_code
    )

    monkeypatch.setattr(
        cli,
        "run_cli",
        mock,
    )

    assert cli.main(
        ["list"]
    ) == exit_code

    mock.assert_awaited_once()

    