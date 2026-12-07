import asyncio

from unittest.mock import AsyncMock

import pytest

from app.outbound import main as entrypoint


# ---------------------------------------------------------
# Actual database identity safeguard
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "database_name",
    [
        "cis_db",
        "cis_db_concurrency",
        "cis_db_simrs_uat",
        "postgres",
    ],
)
def test_wrong_database_rejected(database_name):

    async def scenario():

        class FakeConnection:

            fetchval = AsyncMock(
                return_value=database_name
            )

        with pytest.raises(
            RuntimeError,
            match="Unsafe database",
        ):

            await entrypoint.verify_runtime_database(
                FakeConnection()
            )

    asyncio.run(scenario())


def test_nonlocal_database_rejected():

    async def scenario():

        class FakeConnection:

            fetchval = AsyncMock(
                side_effect=[
                    "cis_db_delivery_test",
                    False,
                ]
            )

        with pytest.raises(
            RuntimeError,
            match="local PostgreSQL",
        ):

            await entrypoint.verify_runtime_database(
                FakeConnection()
            )

    asyncio.run(scenario())


def test_local_test_database_accepted():

    async def scenario():

        class FakeConnection:

            fetchval = AsyncMock(
                side_effect=[
                    "cis_db_delivery_test",
                    True,
                ]
            )

        await entrypoint.verify_runtime_database(
            FakeConnection()
        )

    asyncio.run(scenario())


# ---------------------------------------------------------
# Disabled worker cannot initialize database
# ---------------------------------------------------------

def test_disabled_worker_does_not_connect(
    monkeypatch,
):

    monkeypatch.setenv(
        "OUTBOUND_ENABLED",
        "false",
    )

    connect = AsyncMock()

    monkeypatch.setattr(
        entrypoint,
        "connect_to_db",
        connect,
    )

    with pytest.raises(RuntimeError):

        asyncio.run(entrypoint.main())

    connect.assert_not_awaited()


# ---------------------------------------------------------
# Resource cleanup
# ---------------------------------------------------------

@pytest.mark.parametrize(
    "runtime_fails",
    [False, True],
)
def test_entrypoint_cleans_up_resources(
    monkeypatch,
    runtime_fails,
):

    monkeypatch.setenv(
        "OUTBOUND_ENABLED",
        "true",
    )

    monkeypatch.setenv(
        "DB_NAME",
        "cis_db_delivery_test",
    )

    monkeypatch.setattr(
        entrypoint,
        "load_worker_config",
        lambda: entrypoint.WorkerConfig(
            host="127.0.0.1",
            port=2576,
            worker_id="test-worker",
        ),
        raising=False,
    )

    # Import explicitly because WorkerConfig is
    # defined in worker_config.py.
    from app.outbound.worker_config import (
        WorkerConfig,
    )

    monkeypatch.setattr(
        entrypoint,
        "load_worker_config",
        lambda: WorkerConfig(
            host="127.0.0.1",
            port=2576,
            worker_id="test-worker",
        ),
    )

    from app.outbound.retry_policy import (
        DEFAULT_RETRY_POLICY,
    )

    monkeypatch.setattr(
        entrypoint,
        "load_retry_policy",
        lambda: DEFAULT_RETRY_POLICY,
    )

    monkeypatch.setattr(
        entrypoint,
        "load_poll_interval",
        lambda: 1,
    )

    monkeypatch.setattr(
        entrypoint,
        "load_stale_claim_timeout",
        lambda: 120,
    )

    connect = AsyncMock()

    close_db = AsyncMock()

    monkeypatch.setattr(
        entrypoint,
        "connect_to_db",
        connect,
    )

    monkeypatch.setattr(
        entrypoint,
        "close_db_connection",
        close_db,
    )

    class FakeConnection:

        fetchval = AsyncMock(
            side_effect=[
                "cis_db_delivery_test",
                True,
            ]
        )

    class Acquisition:

        async def __aenter__(self):

            return FakeConnection()

        async def __aexit__(self, *args):

            return False

    class FakePool:

        def acquire(self):

            return Acquisition()

    monkeypatch.setattr(
        entrypoint,
        "get_db_pool",
        AsyncMock(return_value=FakePool()),
    )

    class FakeClient:

        send_message = AsyncMock()

        close = AsyncMock()

    client = FakeClient()

    monkeypatch.setattr(
        entrypoint,
        "MindrayTCPClient",
        lambda **kwargs: client,
    )

    runtime = AsyncMock()

    if runtime_fails:

        runtime.side_effect = RuntimeError(
            "Synthetic runtime failure"
        )

    monkeypatch.setattr(
        entrypoint,
        "run_worker_loop",
        runtime,
    )

    if runtime_fails:

        with pytest.raises(RuntimeError):

            asyncio.run(entrypoint.main())

    else:

        asyncio.run(entrypoint.main())

    connect.assert_awaited_once()

    runtime.assert_awaited_once()

    client.close.assert_awaited_once()

    close_db.assert_awaited_once()