"""Real PostgreSQL regression tests; all writes are rolled back.

Run only against a dedicated test database with CIS_RUN_DB_TESTS=1.
The handler's pool acquisition is adapted to an already acquired connection,
so the real handler transaction runs as a savepoint inside a rollback-only
outer transaction. This verifies persisted row contents, not commit durability.
"""
import asyncio
import os
from contextlib import asynccontextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch
from uuid import uuid4

import pytest
from app.database.connection import connect_to_db, close_db_connection
from app.integration.handlers.oru_handler import handle_oru
from app.integration.parser import parse_hl7_message

pytestmark = pytest.mark.skipif(
    os.getenv("CIS_RUN_DB_TESTS") != "1",
    reason="Set CIS_RUN_DB_TESTS=1 only for a dedicated test database",
)
FIXTURE = Path(__file__).resolve().parents[1] / "sample_messages/manual_oru_results.hl7"
OBS = datetime(2019, 5, 21, 15, 37, 15, tzinfo=timezone(timedelta(hours=8)))


class SingleConnectionPool:
    def __init__(self, connection):
        self.connection = connection

    @asynccontextmanager
    async def acquire(self):
        yield self.connection


def make_message(mrn, visit, location, token, case):
    segments = FIXTURE.read_text().splitlines()
    changed_obx = False
    for i, segment in enumerate(segments):
        fields = segment.split("|")
        if fields[0] == "MSH":
            fields[9] = "SAFE-" + token
        elif fields[0] == "PID":
            fields[3] = mrn + "^^^CIS_TEST^PI"
            if case == "unknown_mrn":
                fields[3] = "UNKNOWN-" + token + "^^^CIS_TEST^PI"
            elif case == "incomplete_pid":
                fields[3] = mrn
            elif case == "anonymous":
                fields[3] = ""
        elif fields[0] == "PV1":
            fields[3] = location
            fields[19] = visit
            if case == "wrong_visit":
                fields[19] = "UNKNOWN-" + token
            elif case in {"unknown_mrn", "incomplete_pid", "anonymous", "restricted_fallback", "fallback_invalid_obx"}:
                fields[19] = ""
        elif fields[0] == "OBX" and fields[2] == "NM" and not changed_obx:
            if case in {"invalid_obx", "fallback_invalid_obx"}:
                fields[14] = (OBS + timedelta(hours=2)).strftime("%Y%m%d%H%M%S%z")
                changed_obx = True
            elif case == "missing_clinical_time":
                fields[14] = ""
                changed_obx = True
        segments[i] = "|".join(fields)
    return "\r".join(segments) + "\r"


async def run_case(case, expected_status, expected_conflict):
    token = uuid4().hex[:16]
    mrn = "TEST-MRN-" + token
    visit = "TEST-VISIT-" + token
    dept, room, bed, facility = ("D-"+token, "R-"+token, "B-"+token, "F-"+token)
    admitted = OBS - timedelta(hours=1)
    discharged = None
    if case == "before_admission":
        admitted = OBS + timedelta(minutes=1)
    elif case == "after_discharge":
        discharged = OBS - timedelta(minutes=1)
    elif case == "at_discharge":
        discharged = OBS
    elif case in {"delayed_oru", "invalid_obx", "fallback_invalid_obx"}:
        discharged = OBS + timedelta(hours=1)
    pool = await connect_to_db()
    try:
        async with pool.acquire() as conn:
            outer = conn.transaction()
            await outer.start()
            try:
                pid = await conn.fetchval(
                    "INSERT INTO patients(display_name) VALUES($1) RETURNING patient_id", "Synthetic " + token)
                await conn.execute("""
                    INSERT INTO patient_identifiers(patient_id, identifier_value, assigning_authority, identifier_type, is_primary)
                    VALUES($1,$2,'CIS_TEST','PI',TRUE)
                """, pid, mrn)
                aid = await conn.fetchval("""
                    INSERT INTO admissions(patient_id, external_visit_id, status, admitted_at, discharged_at, source_system)
                    VALUES($1,$2,$3,$4,$5,'CIS_TEST') RETURNING admission_id
                """, pid, visit, "discharged" if discharged else "active", admitted, discharged)
                locid = await conn.fetchval("""
                    INSERT INTO admission_locations(admission_id,facility_code,department_code,room_code,bed_code,start_at,end_at,source_system)
                    VALUES($1,$2,$3,$4,$5,$6,$7,'CIS_TEST') RETURNING admission_location_id
                """, aid, facility, dept, room, bed, admitted, discharged)
                raw = make_message(mrn, visit, "^".join((dept,room,bed,facility)), token, case)
                parsed = parse_hl7_message(raw)
                assert parsed is not None
                with patch("app.integration.handlers.oru_handler.get_db_pool", return_value=SingleConnectionPool(conn)):
                    result = await handle_oru(parsed, raw)
                assert result["status"] == "processed"
                assert result["observation_group_count"] == 1
                assert result["observation_count"] == 20
                group = await conn.fetchrow("""
                    SELECT observation_group_id, match_status, match_conflict, resolved_patient_id,
                        resolved_admission_id, resolved_admission_location_id, match_method, match_details
                    FROM observation_groups WHERE integration_message_id=$1
                """, result["message_id"])
                assert group is not None
                assert group["match_status"] == expected_status, dict(group)
                assert group["match_conflict"] == expected_conflict, dict(group)
                rows = await conn.fetch("""
                    SELECT result_status, observed_at, resolved_admission_location_id
                    FROM observations WHERE observation_group_id=$1
                """, group["observation_group_id"])
                assert len(rows) == 20
                if expected_status == "matched":
                    assert group["resolved_patient_id"] == pid
                    assert group["resolved_admission_id"] == aid
                    assert group["resolved_admission_location_id"] == locid
                    assert group["match_method"] == ("location_only" if case == "restricted_fallback" else "patient_and_encounter")
                    for row in rows:
                        if row["result_status"] == "R":
                            assert row["resolved_admission_location_id"] == locid
                else:
                    assert group["resolved_admission_id"] is None
                    assert group["resolved_admission_location_id"] is None
                    if case != "wrong_visit":
                        assert group["resolved_patient_id"] is None
                    else:
                        # Known patient may be retained, but no encounter is attributed.
                        assert group["resolved_patient_id"] == pid
                    assert all(row["resolved_admission_location_id"] is None for row in rows)
            finally:
                await outer.rollback()
    finally:
        await close_db_connection()


@pytest.mark.parametrize("case,expected_status,expected_conflict", [
    ("unknown_mrn", "unmatched", None),
    ("incomplete_pid", "unmatched", None),
    ("wrong_visit", "unmatched", None),
    ("anonymous", "unmatched", None),
    ("restricted_fallback", "matched", None),
    ("before_admission", "conflict", "observation_before_admission"),
    ("after_discharge", "conflict", "observation_at_or_after_discharge"),
    ("at_discharge", "conflict", "observation_at_or_after_discharge"),
    ("invalid_obx", "conflict", "observation_at_or_after_discharge"),
    ("fallback_invalid_obx", "conflict", "observation_at_or_after_discharge"),
    ("missing_clinical_time", "conflict", "missing_observation_timestamp"),
    ("delayed_oru", "matched", None),
    ("structural_obx", "matched", None),
])
def test_matching_safety(case, expected_status, expected_conflict):
    asyncio.run(run_case(case, expected_status, expected_conflict))
