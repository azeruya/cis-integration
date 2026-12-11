import asyncio
from uuid import uuid4

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.api.observation_dependencies import (
    ObservationRetrievalScope, get_observation_retrieval_scope,
)
from app.api.routes import ventilator as routes
from app.api.schemas.ventilator import VentilatorRecord
from app.repositories.observation_repository import find_latest_observation_group
from app.services.ventilator_service import aggregate_ventilator_record
from app.services.observation_service import (
    retrieve_latest_observation, retrieve_historical_observations,
    ObservationNotFoundError,
)
from tests.test_ventilator_aggregation import make_mode, make_ventilator_numeric
from tests.test_clinical_eligibility import ADMITTED_AT, OBSERVED_AT, AS_OF

SCOPE = dict(source_system="SIMRS", facility_code="HOSPITAL01",
             visit_number="SYNTHETIC-VISIT", sender_application="Mindray",
             sender_facility="SYNTHETIC-GATEWAY")


def sample_record():
    observations = [make_mode(),
                    make_ventilator_numeric("respiratory_rate_measured", 22),
                    make_ventilator_numeric("respiratory_rate_set", 16)]
    for index, record in enumerate(observations, 1):
        record["observation_id"] = index
    return aggregate_ventilator_record({
        "observations": observations,
        "observation_group_id": uuid4(), "visit_number": SCOPE["visit_number"],
        "group_observed_at": OBSERVED_AT, "message_received_at": OBSERVED_AT,
        "service_identifier": "182777000", "service_coding_system": "SCT",
        "admitted_at": ADMITTED_AT, "discharged_at": None, "location": None,
    }, as_of=AS_OF)


def test_serialization_keeps_mode_and_settings_separate():
    result = VentilatorRecord.model_validate(sample_record()).model_dump(mode="json")
    group = result["groups"][0]
    assert group["ventilation_mode"]["code"] == "50005"
    assert group["measured"]["respiratory_rate_measured"] == 22.0
    assert group["settings"]["respiratory_rate_set"] == 16.0
    assert group["measured"]["fio2_measured"] is None
    assert group["measurements"]["ventilation_mode"]["unit"] == "1"
    assert result["summary"]["available_parameters"] == 3
    assert result["record_status"] == "partial"


@pytest.mark.parametrize("category,expected_code,excluded_code", [
    ("monitor", "147842", "150037"),
    ("hemodynamics", "150037", "184352"),
    ("ventilator", "184352", "147842"),
])
def test_repository_category_selection(category, expected_code, excluded_code):
    class Connection:
        async def fetch(self, sql, *args):
            assert expected_code in args[7]
            assert excluded_code not in args[7]
            assert {"147842", "150037", "184352", "16929192"} <= set(args[15])
            assert "LIMIT $11" in sql
            assert "JOIN unnest(" in sql
            return []
    assert asyncio.run(find_latest_observation_group(Connection(), **SCOPE,
                                                      category=category)) is None


@pytest.fixture
def client():
    app = FastAPI()
    app.include_router(routes.router, prefix="/api/v1")
    app.dependency_overrides[get_observation_retrieval_scope] = lambda: (
        ObservationRetrievalScope("SIMRS", "HOSPITAL01", "Mindray",
                                  "SYNTHETIC-GATEWAY", "Asia/Jakarta")
    )
    return TestClient(app)


def test_latest_route(client, monkeypatch):
    async def fake(**kwargs):
        assert kwargs == SCOPE
        return sample_record()
    monkeypatch.setattr(routes, "get_latest_ventilator", fake)
    response = client.get("/api/v1/ventilator/SYNTHETIC-VISIT/latest")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["summary"]["measurement_groups"] == 1


def test_latest_missing_route(client, monkeypatch):
    async def fake(**kwargs):
        raise ObservationNotFoundError()
    monkeypatch.setattr(routes, "get_latest_ventilator", fake)
    assert client.get("/api/v1/ventilator/SYNTHETIC-VISIT/latest").status_code == 404


def test_history_route(client, monkeypatch):
    async def fake(**kwargs):
        assert kwargs["timezone_name"] == "Asia/Jakarta"
        assert kwargs["limit"] == 2
        return dict(visit_number=SCOPE["visit_number"], start_date=kwargs["start_date"],
                    end_date=kwargs["end_date"], timezone="Asia/Jakarta",
                    pagination=dict(limit=2, offset=0, returned=1, has_more=False,
                                    next_offset=None, offset_limit_reached=False),
                    records=[sample_record()])
    monkeypatch.setattr(routes, "get_historical_ventilator", fake)
    response = client.get("/api/v1/ventilator/SYNTHETIC-VISIT",
                          params=dict(start_date="2026-12-09", end_date="2026-12-09", limit=2))
    assert response.status_code == 200
    assert response.json()["pagination"]["returned"] == 1


def test_invalid_pagination(client):
    response = client.get("/api/v1/ventilator/SYNTHETIC-VISIT",
                          params=dict(start_date="2026-12-09", end_date="2026-12-09", limit=501))
    assert response.status_code == 422
