from copy import deepcopy
from datetime import date
from unittest.mock import AsyncMock

import pytest

from fastapi import FastAPI
from fastapi.testclient import TestClient

import app.api.dependencies as auth_dependencies

import app.api.observation_dependencies as obs_dependencies

import app.api.routes.observations as observation_routes

from app.services.observation_service import (
    aggregate_observation_group,
    ObservationAdmissionNotFoundError,
    ObservationNotFoundError,
)

from app.observations.retrieval_utils import (
    ObservationQueryValidationError,
)

from tests.test_observation_aggregation import (
    observation_group,
)


TEST_API_KEY = "synthetic-test-api-key"

HEADERS = {
    "X-API-Key": TEST_API_KEY,
}

LATEST_URL = (
    "/api/v1/observations/"
    "SYNTHETIC-VISIT-001/latest"
)

HISTORY_URL = (
    "/api/v1/observations/"
    "SYNTHETIC-VISIT-001"
)

HISTORY_PARAMS = {
    "start_date": "2026-12-07",
    "end_date": "2026-12-07",
}


# =========================================================
# Fixtures
# =========================================================

@pytest.fixture
def client(monkeypatch):

    monkeypatch.setattr(
        auth_dependencies,
        "SIMRS_API_KEY",
        TEST_API_KEY,
    )

    settings = {
        "OBSERVATION_API_ENABLED": True,

        "SIMRS_SOURCE_SYSTEM": "SIMRS",

        "SIMRS_FACILITY_CODE": "HOSPITAL01",

        "OBSERVATION_SENDER_APPLICATION": (
            "Mindray"
        ),

        "OBSERVATION_SENDER_FACILITY": (
            "HOSPITAL01"
        ),

        "OBSERVATION_HOSPITAL_TIMEZONE": (
            "Asia/Jakarta"
        ),
    }

    for field, value in settings.items():

        monkeypatch.setattr(
            obs_dependencies,
            field,
            value,
        )

    # Test the real route and authentication
    # without initializing a PostgreSQL pool.

    app = FastAPI()

    app.include_router(
        observation_routes.router,
        prefix="/api/v1",
    )

    with TestClient(app) as test_client:

        yield test_client


@pytest.fixture
def observation_record(observation_group):

    return aggregate_observation_group(
        observation_group
    )


@pytest.fixture
def historical_record(observation_record):

    return {
        "visit_number": (
            "SYNTHETIC-VISIT-001"
        ),

        "start_date": date(2026, 12, 7),

        "end_date": date(2026, 12, 7),

        "timezone": "Asia/Jakarta",

        "pagination": {
            "limit": 100,
            "offset": 0,
            "returned": 1,
            "has_more": False,
            "next_offset": None,
            "offset_limit_reached": False,
        },

        "records": [
            observation_record
        ],
    }


# =========================================================
# A. Latest observation
# =========================================================

def test_latest_observation_success(
    client,
    monkeypatch,
    observation_record,
):

    service = AsyncMock(
        return_value=observation_record
    )

    monkeypatch.setattr(
        observation_routes,
        "get_latest_observation",
        service,
    )

    response = client.get(
        LATEST_URL,
        headers=HEADERS,
    )

    assert response.status_code == 200

    body = response.json()

    assert body["record_status"] == "complete"

    assert body["vital_signs"][
        "heart_rate"
    ] == 80

    assert body["vital_signs"][
        "temperature"
    ] == 36.8

    assert body["summary"]["available"] == 8

    assert response.headers[
        "cache-control"
    ] == "no-store"

    service.assert_awaited_once_with(
        visit_number="SYNTHETIC-VISIT-001",
        source_system="SIMRS",
        facility_code="HOSPITAL01",
        sender_application="Mindray",
        sender_facility="HOSPITAL01",
    )


def test_vital_signs_are_json_numbers(
    client,
    monkeypatch,
    observation_record,
):

    monkeypatch.setattr(
        observation_routes,
        "get_latest_observation",
        AsyncMock(
            return_value=observation_record
        ),
    )

    response = client.get(
        LATEST_URL,
        headers=HEADERS,
    )

    assert response.status_code == 200

    for value in response.json()[
        "vital_signs"
    ].values():

        assert type(value) in (
            int,
            float,
        )


def test_missing_measurement_serialized_as_null(
    client,
    monkeypatch,
    observation_group,
):

    observation_group["observations"] = (
        observation_group["observations"][:3]
    )

    record = aggregate_observation_group(
        observation_group
    )

    monkeypatch.setattr(
        observation_routes,
        "get_latest_observation",
        AsyncMock(return_value=record),
    )

    response = client.get(
        LATEST_URL,
        headers=HEADERS,
    )

    assert response.status_code == 200

    body = response.json()

    assert body["record_status"] == "partial"

    assert body["vital_signs"]["cvp"] is None

    assert body["measurements"]["cvp"][
        "status"
    ] == "missing"


def test_unconfirmed_measurement_metadata(
    client,
    monkeypatch,
    observation_group,
):

    for record in observation_group[
        "observations"
    ]:

        record["result_status"] = "R"

    result = aggregate_observation_group(
        observation_group
    )

    monkeypatch.setattr(
        observation_routes,
        "get_latest_observation",
        AsyncMock(return_value=result),
    )

    response = client.get(
        LATEST_URL,
        headers=HEADERS,
    )

    assert response.status_code == 200

    metadata = response.json()[
        "measurements"
    ]["heart_rate"]

    assert metadata["result_status"] == "R"

    assert metadata["confirmed_by_user"] is False


@pytest.mark.parametrize(
    "exception,detail",
    [
        (
            ObservationAdmissionNotFoundError(
                "Unknown admission"
            ),
            "Admission not found",
        ),
        (
            ObservationNotFoundError(
                "No observations"
            ),
            "No eligible observations found",
        ),
    ],
)
def test_latest_not_found(
    client,
    monkeypatch,
    exception,
    detail,
):

    monkeypatch.setattr(
        observation_routes,
        "get_latest_observation",
        AsyncMock(
            side_effect=exception
        ),
    )

    response = client.get(
        LATEST_URL,
        headers=HEADERS,
    )

    assert response.status_code == 404

    assert response.json()["detail"] == detail


# =========================================================
# B. Historical observations
# =========================================================

def test_history_success(
    client,
    monkeypatch,
    historical_record,
):

    service = AsyncMock(
        return_value=historical_record
    )

    monkeypatch.setattr(
        observation_routes,
        "get_historical_observations",
        service,
    )

    response = client.get(
        HISTORY_URL,
        headers=HEADERS,
        params=HISTORY_PARAMS,
    )

    assert response.status_code == 200

    body = response.json()

    assert len(body["records"]) == 1

    assert body["pagination"]["returned"] == 1

    assert body["timezone"] == "Asia/Jakarta"

    assert response.headers[
        "cache-control"
    ] == "no-store"

    service.assert_awaited_once_with(
        visit_number="SYNTHETIC-VISIT-001",
        source_system="SIMRS",
        facility_code="HOSPITAL01",
        sender_application="Mindray",
        sender_facility="HOSPITAL01",
        start_date=date(2026, 12, 7),
        end_date=date(2026, 12, 7),
        timezone_name="Asia/Jakarta",
        limit=100,
        offset=0,
    )


def test_history_empty_list(
    client,
    monkeypatch,
    historical_record,
):

    historical_record["records"] = []

    historical_record["pagination"][
        "returned"
    ] = 0

    monkeypatch.setattr(
        observation_routes,
        "get_historical_observations",
        AsyncMock(
            return_value=historical_record
        ),
    )

    response = client.get(
        HISTORY_URL,
        headers=HEADERS,
        params=HISTORY_PARAMS,
    )

    assert response.status_code == 200

    assert response.json()["records"] == []


def test_history_pagination_forwarded(
    client,
    monkeypatch,
    historical_record,
):

    historical_record["pagination"][
        "limit"
    ] = 2

    historical_record["pagination"][
        "offset"
    ] = 4

    service = AsyncMock(
        return_value=historical_record
    )

    monkeypatch.setattr(
        observation_routes,
        "get_historical_observations",
        service,
    )

    response = client.get(
        HISTORY_URL,
        headers=HEADERS,
        params={
            **HISTORY_PARAMS,
            "limit": 2,
            "offset": 4,
        },
    )

    assert response.status_code == 200

    arguments = service.await_args.kwargs

    assert arguments["limit"] == 2

    assert arguments["offset"] == 4


def test_history_unknown_admission(
    client,
    monkeypatch,
):

    monkeypatch.setattr(
        observation_routes,
        "get_historical_observations",
        AsyncMock(
            side_effect=(
                ObservationAdmissionNotFoundError()
            )
        ),
    )

    response = client.get(
        HISTORY_URL,
        headers=HEADERS,
        params=HISTORY_PARAMS,
    )

    assert response.status_code == 404


def test_history_service_validation_error(
    client,
    monkeypatch,
):

    monkeypatch.setattr(
        observation_routes,
        "get_historical_observations",
        AsyncMock(
            side_effect=(
                ObservationQueryValidationError(
                    "Invalid date range"
                )
            )
        ),
    )

    response = client.get(
        HISTORY_URL,
        headers=HEADERS,
        params=HISTORY_PARAMS,
    )

    assert response.status_code == 422

    assert response.json()["detail"] == (
        "Invalid date range"
    )


# =========================================================
# C. Authentication
# =========================================================

@pytest.mark.parametrize(
    "url,params",
    [
        (LATEST_URL, {}),
        (HISTORY_URL, HISTORY_PARAMS),
    ],
)
@pytest.mark.parametrize(
    "headers",
    [
        {},
        {"X-API-Key": "wrong-key"},
        {"X-API-Key": ""},
    ],
)
def test_unauthenticated_request_rejected(
    client,
    monkeypatch,
    url,
    params,
    headers,
):

    latest = AsyncMock()

    history = AsyncMock()

    monkeypatch.setattr(
        observation_routes,
        "get_latest_observation",
        latest,
    )

    monkeypatch.setattr(
        observation_routes,
        "get_historical_observations",
        history,
    )

    response = client.get(
        url,
        headers=headers,
        params=params,
    )

    assert response.status_code == 401

    latest.assert_not_awaited()

    history.assert_not_awaited()


def test_unconfigured_api_key(
    client,
    monkeypatch,
):

    monkeypatch.setattr(
        auth_dependencies,
        "SIMRS_API_KEY",
        "",
    )

    response = client.get(
        LATEST_URL,
        headers=HEADERS,
    )

    assert response.status_code == 503


# =========================================================
# D. Retrieval configuration
# =========================================================

@pytest.mark.parametrize(
    "url,params",
    [
        (LATEST_URL, {}),
        (HISTORY_URL, HISTORY_PARAMS),
    ],
)
def test_disabled_observation_api(
    client,
    monkeypatch,
    url,
    params,
):

    monkeypatch.setattr(
        obs_dependencies,
        "OBSERVATION_API_ENABLED",
        False,
    )

    response = client.get(
        url,
        headers=HEADERS,
        params=params,
    )

    assert response.status_code == 503


@pytest.mark.parametrize(
    "field,value",
    [
        ("SIMRS_SOURCE_SYSTEM", ""),
        ("SIMRS_FACILITY_CODE", ""),
        ("OBSERVATION_SENDER_APPLICATION", ""),
        ("OBSERVATION_SENDER_FACILITY", ""),
        ("OBSERVATION_HOSPITAL_TIMEZONE", ""),
        (
            "OBSERVATION_HOSPITAL_TIMEZONE",
            "Invalid/Timezone",
        ),
        (
            "OBSERVATION_SENDER_APPLICATION",
            "Mindray\nInvalid",
        ),
    ],
)
def test_invalid_retrieval_configuration(
    client,
    monkeypatch,
    field,
    value,
):

    monkeypatch.setattr(
        obs_dependencies,
        field,
        value,
    )

    response = client.get(
        LATEST_URL,
        headers=HEADERS,
    )

    assert response.status_code == 503


# =========================================================
# E. Request validation
# =========================================================

@pytest.mark.parametrize(
    "params",
    [
        {},
        {"start_date": "2026-12-07"},
        {"end_date": "2026-12-07"},
        {
            "start_date": "invalid",
            "end_date": "2026-12-07",
        },
        {**HISTORY_PARAMS, "limit": 0},
        {**HISTORY_PARAMS, "limit": 501},
        {**HISTORY_PARAMS, "offset": -1},
        {**HISTORY_PARAMS, "offset": 100001},
        {**HISTORY_PARAMS, "limit": "abc"},
    ],
)
def test_invalid_history_query(
    client,
    monkeypatch,
    params,
):

    service = AsyncMock()

    monkeypatch.setattr(
        observation_routes,
        "get_historical_observations",
        service,
    )

    response = client.get(
        HISTORY_URL,
        headers=HEADERS,
        params=params,
    )

    assert response.status_code == 422

    service.assert_not_awaited()


@pytest.mark.parametrize(
    "visit_number",
    [
        "%20",
        "%20VISIT",
        "VISIT%20",
        "VISIT%00",
        "VISIT%0A",
        "x" * 256,
    ],
)
def test_invalid_visit_number(
    client,
    monkeypatch,
    visit_number,
):

    service = AsyncMock()

    monkeypatch.setattr(
        observation_routes,
        "get_latest_observation",
        service,
    )

    response = client.get(
        f"/api/v1/observations/"
        f"{visit_number}/latest",
        headers=HEADERS,
    )

    assert response.status_code == 422

    service.assert_not_awaited()


# =========================================================
# F. Authorization scope cannot be overridden
# =========================================================

def test_client_cannot_override_facility(
    client,
    monkeypatch,
    observation_record,
):

    service = AsyncMock(
        return_value=observation_record
    )

    monkeypatch.setattr(
        observation_routes,
        "get_latest_observation",
        service,
    )

    response = client.get(
        LATEST_URL,
        headers=HEADERS,
        params={
            "facility_code": "OTHER-HOSPITAL",
            "source_system": "OTHER-SOURCE",
            "sender_application": "OTHER-GATEWAY",
            "sender_facility": "OTHER-FACILITY",
        },
    )

    assert response.status_code == 200

    arguments = service.await_args.kwargs

    assert arguments["facility_code"] == (
        "HOSPITAL01"
    )

    assert arguments["source_system"] == "SIMRS"

    assert arguments["sender_application"] == (
        "Mindray"
    )

    assert arguments["sender_facility"] == (
        "HOSPITAL01"
    )


# =========================================================
# G. Internal error protection
# =========================================================

@pytest.mark.parametrize(
    "service_name,url,params",
    [
        (
            "get_latest_observation",
            LATEST_URL,
            {},
        ),
        (
            "get_historical_observations",
            HISTORY_URL,
            HISTORY_PARAMS,
        ),
    ],
)
def test_internal_error_does_not_expose_details(
    client,
    monkeypatch,
    service_name,
    url,
    params,
):

    monkeypatch.setattr(
        observation_routes,
        service_name,
        AsyncMock(
            side_effect=RuntimeError(
                "Private database error details"
            )
        ),
    )

    response = client.get(
        url,
        headers=HEADERS,
        params=params,
    )

    assert response.status_code == 500

    assert response.json()["detail"] == (
        "Observation retrieval failed"
    )

    assert "Private database" not in (
        response.text
    )


def test_invalid_internal_response_rejected(
    client,
    monkeypatch,
    observation_record,
):

    malformed = deepcopy(
        observation_record
    )

    del malformed["vital_signs"][
        "heart_rate"
    ]

    monkeypatch.setattr(
        observation_routes,
        "get_latest_observation",
        AsyncMock(
            return_value=malformed
        ),
    )

    response = client.get(
        LATEST_URL,
        headers=HEADERS,
    )

    assert response.status_code == 500