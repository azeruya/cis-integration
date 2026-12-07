import pytest

from app.outbound.worker_config import (
    WorkerConfig,
    generate_worker_id,
    load_worker_config,
    validate_worker_execution,
)


def test_default_worker_configuration():

    config = load_worker_config({})

    assert config.host == "127.0.0.1"
    assert config.port == 2576
    assert config.connect_timeout == 5
    assert config.ack_timeout == 10
    assert config.processing_id == "T"
    assert config.sending_application == "CIS"
    assert config.monitor_interval == 30

    assert config.worker_id


def test_custom_worker_configuration():

    config = load_worker_config({
        "OUTBOUND_PORT": "3000",
        "OUTBOUND_CONNECT_TIMEOUT": "3",
        "OUTBOUND_ACK_TIMEOUT": "8",
        "OUTBOUND_MONITOR_INTERVAL": "15",
        "OUTBOUND_SENDING_APPLICATION": "TEST-CIS",
    })

    assert config.port == 3000
    assert config.connect_timeout == 3
    assert config.ack_timeout == 8
    assert config.monitor_interval == 15

    assert config.sending_application == "TEST-CIS"


def test_worker_identity_is_unique():

    first = generate_worker_id()

    second = generate_worker_id()

    assert first != second

    assert len(first) <= 128

    assert len(second) <= 128


@pytest.mark.parametrize(
    "environment",
    [
        {"OUTBOUND_HOST": "192.168.1.100"},
        {"OUTBOUND_HOST": "example.com"},
        {"OUTBOUND_HOST": ""},
        {"OUTBOUND_PORT": "0"},
        {"OUTBOUND_PORT": "65536"},
        {"OUTBOUND_PORT": "abc"},
        {"OUTBOUND_CONNECT_TIMEOUT": "0"},
        {"OUTBOUND_CONNECT_TIMEOUT": "nan"},
        {"OUTBOUND_ACK_TIMEOUT": "-1"},
        {"OUTBOUND_ACK_TIMEOUT": "inf"},
        {"OUTBOUND_PROCESSING_ID": "P"},
        {"OUTBOUND_PROCESSING_ID": "D"},
        {"OUTBOUND_SENDING_APPLICATION": ""},
        {"OUTBOUND_MONITOR_INTERVAL": "0"},
        {"OUTBOUND_MONITOR_INTERVAL": "301"},
    ],
)
def test_invalid_worker_environment(environment):

    with pytest.raises(ValueError):

        load_worker_config(environment)


@pytest.mark.parametrize(
    "worker_id",
    ["", "   ", None, "x" * 129],
)
def test_invalid_worker_identity(worker_id):

    with pytest.raises(ValueError):

        WorkerConfig(
            host="127.0.0.1",
            port=2576,
            worker_id=worker_id,
        )


def test_worker_execution_explicitly_enabled():

    validate_worker_execution({
        "OUTBOUND_ENABLED": "true",
        "DB_NAME": "cis_db_delivery_test",
    })


@pytest.mark.parametrize(
    "environment",
    [
        {},
        {
            "OUTBOUND_ENABLED": "false",
            "DB_NAME": "cis_db_delivery_test",
        },
        {
            "OUTBOUND_ENABLED": "true",
            "DB_NAME": "cis_db",
        },
        {
            "OUTBOUND_ENABLED": "true",
            "DB_NAME": "cis_db_concurrency",
        },
        {
            "OUTBOUND_ENABLED": "true",
            "DB_NAME": "cis_db_simrs_uat",
        },
        {
            "OUTBOUND_ENABLED": "true",
        },
    ],
)
def test_unsafe_worker_execution_rejected(environment):

    with pytest.raises(RuntimeError):

        validate_worker_execution(environment)