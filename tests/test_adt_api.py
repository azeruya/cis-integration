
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

    assert response.status_code == 200

    body = response.json()

    assert body["status"] == "validated"
    assert body["event_id"] == admission_payload["event_id"]
    assert body["event_type"] == "ADMISSION"
    assert body["persisted"] is False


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

    assert response.status_code == 200
    assert response.json()["event_type"] == "TRANSFER"
    assert response.json()["persisted"] is False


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

    assert response.status_code == 200
    assert response.json()["event_type"] == "DISCHARGE"
    assert response.json()["persisted"] is False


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

    assert response.status_code == 200
    assert response.json()["event_type"] == "PATIENT_UPDATE"
    assert response.json()["persisted"] is False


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
