from uuid import uuid4

from app.services.adt_service import (
    ADTEventConflictError,
    ADTEventStateError,
)

from app.services.patient_service import (
    PatientNotFoundError,
    PatientIdentityConflictError,
)

from app.services.admission_service import (
    AdmissionNotFoundError,
    AdmissionConflictError,
    AdmissionStateError,
    LocationConflictError,
    EventTimeConflictError,
)

import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.routes.adt import router as adt_router


TEST_API_KEY = "test-simrs-api-key"
ENDPOINT = "/api/v1/adt/events"

HEADERS = {
    "X-API-Key": TEST_API_KEY,
}


# ---------------------------------------------------------
# Test application and configuration
# ---------------------------------------------------------


@pytest.fixture
def client(monkeypatch):

    monkeypatch.setattr(
        "app.api.dependencies.SIMRS_API_KEY",
        TEST_API_KEY,
    )

    monkeypatch.setattr(
        "app.api.routes.adt.SIMRS_SOURCE_SYSTEM",
        "SIMRS",
    )

    monkeypatch.setattr(
        "app.api.routes.adt.SIMRS_FACILITY_CODE",
        "HOSPITAL01",
    )

    async def mock_handle_adt_event(event):

        return {
            "status": "accepted",
            "persisted": True,
            "event_id": event.event_id,
            "event_type": event.event_type,
            "adt_event_id": uuid4(),
            "patient_id": uuid4(),
            "admission_id": (
                None
                if event.event_type == "PATIENT_UPDATE"
                else uuid4()
            ),
            "outbox_id": uuid4(),
            "delivery_status": "pending",
        }

    monkeypatch.setattr(
        "app.api.routes.adt.handle_adt_event",
        mock_handle_adt_event,
    )

    app = FastAPI()

    app.include_router(
        adt_router,
        prefix="/api/v1",
    )

    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def admission_payload():
    return {
        "event_id": "SIMRS-TEST-001",
        "event_type": "ADMISSION",
        "occurred_at": "2026-12-04T08:00:00+07:00",
        "source_system": "SIMRS",
        "facility_code": "HOSPITAL01",
        "data": {
            "patient": {
                "mrn": "000123",
                "name": "Test Patient",
                "dob": "1980-05-20",
                "sex": "M",
            },
            "admission": {
                "visit_number": "REG001",
                "admitted_at": "2026-12-04T08:00:00+07:00",
            },
            "location": {
                "department_code": "ICU",
                "room_code": "ICU01",
                "bed_code": "BED03",
            },
        },
    }


# ---------------------------------------------------------
# Successful event validation
# ---------------------------------------------------------

def test_valid_admission(client, admission_payload):

    response = client.post(
        ENDPOINT,
        json=admission_payload,
        headers=HEADERS,
    )

    assert response.status_code == 202

    body = response.json()

    assert body["status"] == "accepted"
    assert body["event_id"] == admission_payload["event_id"]
    assert body["event_type"] == "ADMISSION"
    assert body["persisted"] is True
    assert body["adt_event_id"]
    assert body["patient_id"]
    assert body["admission_id"]
    assert body["outbox_id"]
    assert body["delivery_status"] == "pending"


def test_valid_transfer(client, admission_payload):

    admission_payload["event_type"] = "TRANSFER"
    admission_payload["event_id"] = "SIMRS-TEST-002"

    admission_payload["data"] = {
        "patient": {
            "mrn": "000123",
        },
        "admission": {
            "visit_number": "REG001",
        },
        "location": {
            "department_code": "ICU",
            "room_code": "ICU01",
            "bed_code": "BED05",
        },
        "effective_at": "2026-12-04T10:00:00+07:00",
    }

    response = client.post(
        ENDPOINT,
        json=admission_payload,
        headers=HEADERS,
    )

    assert response.status_code == 202
    assert response.json()["event_type"] == "TRANSFER"
    assert response.json()["persisted"] is True


def test_valid_discharge(client, admission_payload):

    admission_payload["event_type"] = "DISCHARGE"
    admission_payload["event_id"] = "SIMRS-TEST-003"

    admission_payload["data"] = {
        "patient": {
            "mrn": "000123",
        },
        "admission": {
            "visit_number": "REG001",
            "discharged_at": "2026-12-04T15:00:00+07:00",
        },
    }

    response = client.post(
        ENDPOINT,
        json=admission_payload,
        headers=HEADERS,
    )

    assert response.status_code == 202
    assert response.json()["event_type"] == "DISCHARGE"
    assert response.json()["persisted"] is True


def test_valid_patient_update(client, admission_payload):

    admission_payload["event_type"] = "PATIENT_UPDATE"
    admission_payload["event_id"] = "SIMRS-TEST-004"

    admission_payload["data"] = {
        "patient": {
            "mrn": "000123",
            "name": "Updated Test Patient",
        },
    }

    response = client.post(
        ENDPOINT,
        json=admission_payload,
        headers=HEADERS,
    )

    assert response.status_code == 202
    assert response.json()["event_type"] == "PATIENT_UPDATE"
    assert response.json()["persisted"] is True


# ---------------------------------------------------------
# Authentication
# ---------------------------------------------------------

def test_missing_api_key(client, admission_payload):

    response = client.post(
        ENDPOINT,
        json=admission_payload,
    )

    assert response.status_code == 401


def test_invalid_api_key(client, admission_payload):

    response = client.post(
        ENDPOINT,
        json=admission_payload,
        headers={"X-API-Key": "incorrect-key"},
    )

    assert response.status_code == 401


def test_unconfigured_api_key(
    client,
    admission_payload,
    monkeypatch,
):

    monkeypatch.setattr(
        "app.api.dependencies.SIMRS_API_KEY",
        "",
    )

    response = client.post(
        ENDPOINT,
        json=admission_payload,
        headers=HEADERS,
    )

    assert response.status_code == 503
    assert (
        response.json()["detail"]
        == "SIMRS integration is not configured"
    )


# ---------------------------------------------------------
# Source and facility authorization
# ---------------------------------------------------------

def test_unauthorized_source(client, admission_payload):

    admission_payload["source_system"] = "UNKNOWN_SYSTEM"

    response = client.post(
        ENDPOINT,
        json=admission_payload,
        headers=HEADERS,
    )

    assert response.status_code == 403
    assert (
        response.json()["detail"]
        == "Unauthorized source system"
    )


def test_unauthorized_facility(client, admission_payload):

    admission_payload["facility_code"] = "HOSPITAL99"

    response = client.post(
        ENDPOINT,
        json=admission_payload,
        headers=HEADERS,
    )

    assert response.status_code == 403
    assert (
        response.json()["detail"]
        == "Unauthorized facility"
    )


# ---------------------------------------------------------
# Invalid request payloads
# ---------------------------------------------------------

def test_missing_mrn(client, admission_payload):

    del admission_payload["data"]["patient"]["mrn"]

    response = client.post(
        ENDPOINT,
        json=admission_payload,
        headers=HEADERS,
    )

    assert response.status_code == 422


def test_invalid_event_type(client, admission_payload):

    admission_payload["event_type"] = "UNKNOWN"

    response = client.post(
        ENDPOINT,
        json=admission_payload,
        headers=HEADERS,
    )

    assert response.status_code == 422


def test_missing_timezone(client, admission_payload):

    admission_payload["occurred_at"] = (
        "2026-12-04T08:00:00"
    )

    response = client.post(
        ENDPOINT,
        json=admission_payload,
        headers=HEADERS,
    )

    assert response.status_code == 422


def test_missing_event_id(client, admission_payload):

    del admission_payload["event_id"]

    response = client.post(
        ENDPOINT,
        json=admission_payload,
        headers=HEADERS,
    )

    assert response.status_code == 422


def test_duplicate_event_returns_200(
    client,
    admission_payload,
    monkeypatch,
):

    async def mock_duplicate(event):

        return {
            "status": "duplicate",
            "persisted": True,
            "event_id": event.event_id,
            "event_type": event.event_type,
            "adt_event_id": uuid4(),
            "patient_id": uuid4(),
            "admission_id": uuid4(),
        }

    monkeypatch.setattr(
        "app.api.routes.adt.handle_adt_event",
        mock_duplicate,
    )

    response = client.post(
        ENDPOINT,
        json=admission_payload,
        headers=HEADERS,
    )

    assert response.status_code == 200
    assert response.json()["status"] == "duplicate"
    assert response.json()["persisted"] is True


@pytest.mark.parametrize(
    "error_class, expected_status",
    [
        (ADTEventConflictError, 409),
        (ADTEventStateError, 409),
        (PatientNotFoundError, 404),
        (PatientIdentityConflictError, 409),
        (AdmissionNotFoundError, 404),
        (AdmissionConflictError, 409),
        (AdmissionStateError, 409),
        (LocationConflictError, 409),
        (EventTimeConflictError, 409),
    ],
)
def test_business_error_response(
    client,
    admission_payload,
    monkeypatch,
    error_class,
    expected_status,
):

    async def mock_failure(event):

        raise error_class("Simulated business conflict")

    monkeypatch.setattr(
        "app.api.routes.adt.handle_adt_event",
        mock_failure,
    )

    response = client.post(
        ENDPOINT,
        json=admission_payload,
        headers=HEADERS,
    )

    assert response.status_code == expected_status

    assert response.json()["detail"] == (
        "Simulated business conflict"
    )


def test_unexpected_processing_failure(
    client,
    admission_payload,
    monkeypatch,
):

    async def mock_failure(event):

        raise RuntimeError(
            "Sensitive internal database information"
        )

    monkeypatch.setattr(
        "app.api.routes.adt.handle_adt_event",
        mock_failure,
    )

    response = client.post(
        ENDPOINT,
        json=admission_payload,
        headers=HEADERS,
    )

    assert response.status_code == 500

    assert response.json()["detail"] == (
        "ADT event processing failed"
    )

    assert "Sensitive internal" not in response.text


@pytest.mark.parametrize(
    "scenario, expected_status",
    [
        ("missing_key", 401),
        ("invalid_key", 401),
        ("wrong_source", 403),
        ("wrong_facility", 403),
        ("invalid_payload", 422),
    ],
)
def test_rejected_request_never_calls_service(
    client,
    admission_payload,
    monkeypatch,
    scenario,
    expected_status,
):

    called = False

    async def mock_handler(event):

        nonlocal called
        called = True

        raise AssertionError(
            "Rejected request reached persistence service"
        )

    monkeypatch.setattr(
        "app.api.routes.adt.handle_adt_event",
        mock_handler,
    )

    headers = HEADERS.copy()

    if scenario == "missing_key":
        headers = {}

    elif scenario == "invalid_key":
        headers["X-API-Key"] = "wrong-key"

    elif scenario == "wrong_source":
        admission_payload["source_system"] = "UNKNOWN"

    elif scenario == "wrong_facility":
        admission_payload["facility_code"] = "UNKNOWN"

    elif scenario == "invalid_payload":
        del admission_payload["data"]["patient"]["mrn"]

    response = client.post(
        ENDPOINT,
        json=admission_payload,
        headers=headers,
    )

    assert response.status_code == expected_status
    assert called is False
