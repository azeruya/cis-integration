import os
import socket
import math

from dataclasses import dataclass
from uuid import uuid4

from app.outbound.retry_config import (
    read_int,
    read_float,
)


# ---------------------------------------------------------
# Worker runtime configuration
# ---------------------------------------------------------

@dataclass(frozen=True)
class WorkerConfig:

    host: str
    port: int
    worker_id: str

    connect_timeout: float = 5.0
    ack_timeout: float = 10.0

    sending_application: str = "CIS"
    processing_id: str = "T"

    monitor_interval: float = 30.0

    def __post_init__(self):

        # Development-only connectivity safeguard.
        if self.host != "127.0.0.1":
            raise ValueError(
                "Only the local mock gateway is allowed "
                "during development"
            )

        if (
            type(self.port) is not int
            or not 1 <= self.port <= 65535
        ):
            raise ValueError(
                "Invalid outbound gateway port"
            )

        if (
            not isinstance(self.worker_id, str)
            or not self.worker_id.strip()
            or len(self.worker_id) > 128
        ):
            raise ValueError(
                "Invalid worker ID"
            )

        for name in (
            "connect_timeout",
            "ack_timeout",
            "monitor_interval",
        ):

            value = getattr(self, name)

            if (
                isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)
                or not 0.1 <= value <= 300
            ):
                raise ValueError(
                    f"Invalid {name}"
                )

        if (
            not isinstance(self.sending_application, str)
            or not self.sending_application.strip()
        ):
            raise ValueError(
                "Sending application is required"
            )

        # Prevent accidental production-mode messaging.
        if self.processing_id != "T":
            raise ValueError(
                "Only HL7 test processing mode is allowed"
            )


# ---------------------------------------------------------
# Generate unique worker identity
# ---------------------------------------------------------

def generate_worker_id():

    hostname = socket.gethostname()[:60]

    return (
        f"{hostname}-"
        f"{os.getpid()}-"
        f"{uuid4().hex[:12]}"
    )


# ---------------------------------------------------------
# Load runtime configuration
# ---------------------------------------------------------

def load_worker_config(environment=None):

    if environment is None:
        environment = os.environ

    return WorkerConfig(

        host=environment.get(
            "OUTBOUND_HOST",
            "127.0.0.1",
        ),

        port=read_int(
            environment,
            "OUTBOUND_PORT",
            2576,
        ),

        worker_id=generate_worker_id(),

        connect_timeout=read_float(
            environment,
            "OUTBOUND_CONNECT_TIMEOUT",
            5.0,
        ),

        ack_timeout=read_float(
            environment,
            "OUTBOUND_ACK_TIMEOUT",
            10.0,
        ),

        sending_application=environment.get(
            "OUTBOUND_SENDING_APPLICATION",
            "CIS",
        ),

        processing_id=environment.get(
            "OUTBOUND_PROCESSING_ID",
            "T",
        ),

        monitor_interval=read_float(
            environment,
            "OUTBOUND_MONITOR_INTERVAL",
            30.0,
        ),
    )


# ---------------------------------------------------------
# Explicit execution authorization
# ---------------------------------------------------------

def validate_worker_execution(environment=None):

    if environment is None:
        environment = os.environ

    if environment.get("OUTBOUND_ENABLED") != "true":

        raise RuntimeError(
            "Outbound worker is disabled"
        )

    if environment.get("DB_NAME") != "cis_db_delivery_test":

        raise RuntimeError(
            "Development worker requires "
            "cis_db_delivery_test"
        )