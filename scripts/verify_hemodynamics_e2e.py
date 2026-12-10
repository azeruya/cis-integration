"""Synthetic, loopback-only acceptance for Phase 9.9.4D.

Run from the extended worktree as python -m scripts.verify_hemodynamics_e2e.
Confirm both local servers use cis_db_extended_test before running.
"""
import argparse
import asyncio
from datetime import datetime, timedelta
from urllib.parse import urlencode
from uuid import uuid4

from scripts.build_mindray_fixtures import measurement_obx
from scripts.replay_mindray_fixture import prepare_replay_message, replay_message
from scripts.verify_mindray_fixtures import create_fixture_admission
from scripts.verify_strict_retrieval import api_request, WIB, FIELDS

# Independent expected code/text pairs, not imported from the application registry.
ART = (("150037", "MDC_PRESS_BLD_ART_ABP_SYS"),
       ("150038", "MDC_PRESS_BLD_ART_ABP_DIA"),
       ("150039", "MDC_PRESS_BLD_ART_ABP_MEAN"))
IBP = (("150017", "MDC_PRESS_BLD_SYS"),
       ("150018", "MDC_PRESS_BLD_DIA"),
       ("150019", "MDC_PRESS_BLD_MEAN"))
ET = ("151708", "MDC_CONC_AWAY_CO2_ET")
HR = ("147842", "MDC_ECG_HEART_RATE")
CVP = ("150087", "MDC_PRESS_BLD_VEN_CENT_MEAN")
NIBP = ("150021", "MDC_PRESS_BLD_NONINV_SYS")
EQUIPMENT = "661000049B000205"


def metric(pair, channel, value, unit=("266016", "MDC_DIM_MMHG"), status="R"):
    return pair, channel, str(value), unit, status


def pressures(pairs, channel, values):
    return [metric(pair, f"1.1.{channel}", value)
            for pair, value in zip(pairs, values)]


def expected_pressure(kind, values):
    return dict(zip((f"{kind}_systolic", f"{kind}_diastolic", f"{kind}_mean"), values))


SCENARIOS = [
    ("complete", pressures(ART, 1, (118, 76, 90))
     + pressures(IBP, 2, (35, 15, 22)) + [metric(ET, "1.8.1", 36)],
     {"ART_CHANNEL_1": expected_pressure("arterial", (118, 76, 90)),
      "IBP_CHANNEL_2": expected_pressure("ibp", (35, 15, 22)),
      "CAPNOGRAPHY_ETCO2": {"etco2": 36}}, {}, "complete"),
    ("two_arterial_channels", pressures(ART, 1, (118, 76, 90))
     + pressures(ART, 2, (125, 82, 96)),
     {"ART_CHANNEL_1": expected_pressure("arterial", (118, 76, 90)),
      "ART_CHANNEL_2": expected_pressure("arterial", (125, 82, 96))}, {}, "complete"),
    ("partial_channels", [metric(ART[0], "1.1.1", 118), metric(ART[1], "1.1.2", 82)],
     {"ART_CHANNEL_1": expected_pressure("arterial", (118, None, None)),
      "ART_CHANNEL_2": expected_pressure("arterial", (None, 82, None))}, {}, "partial"),
    ("percentage_etco2", [metric(ET, "1.8.1", 5, ("262688", "MDC_DIM_PERCENT"))],
     {"CAPNOGRAPHY_ETCO2": {"etco2": None}},
     {("CAPNOGRAPHY_ETCO2", "etco2"): "invalid"}, "unavailable"),
    ("ambiguous_art", [metric(ART[0], "1.1.1", 118), metric(ART[0], "1.1.1", 125)],
     {"ART_CHANNEL_1": expected_pressure("arterial", (None, None, None))},
     {("ART_CHANNEL_1", "arterial_systolic"): "ambiguous"}, "unavailable"),
    ("mixed_basic_and_hemodynamic", [metric(ET, "1.8.1", 38, status="F"),
      metric(HR, "1.7.4", 80, ("264864", "MDC_DIM_BEAT_PER_MIN")),
      metric(NIBP, "1.1.9", 120), metric(CVP, "1.1.1", 8)],
     {"CAPNOGRAPHY_ETCO2": {"etco2": 38}}, {}, "complete"),
    ("basic_only", [metric(HR, "1.7.4", 84, ("264864", "MDC_DIM_BEAT_PER_MIN"))],
     {}, {}, None),
]


def build_payload(rows, *, mrn, visit, bed, observed_at, control_id):
    # Reuse the already accepted envelope and structural device root.
    # Replace its temperature OBXs with independent hemodynamic test metrics.
    stamp = observed_at.strftime("%Y%m%d%H%M%S%z")
    base, actual_id = prepare_replay_message(
        "continuous_single_probe", mrn=mrn, visit_number=visit,
        bed_code=bed, observed_at=stamp, control_id=control_id,
    )
    segments = base.rstrip("\r").split("\r")[:5]
    assert segments[-1].split("|")[4] == "1.0.0.0"
    for index, (pair, channel, value, unit, status) in enumerate(rows, 2):
        code, text = pair
        segments.append(measurement_obx(
            index, code, text, f"{channel}.{code}", value, *unit,
            result_status=status, observed_at=stamp,
            method="APERIODIC" if code == "150021" else None,
        ))
    return "\r".join(segments) + "\r", actual_id


def verify(record, expected, exceptions, status, observed_at, visit, bed):
    assert record["visit_number"] == visit
    assert datetime.fromisoformat(record["observed_at"].replace("Z", "+00:00")) == observed_at
    assert record["location_status"] == "resolved"
    assert record["location"]["bed_code"] == bed
    assert record["record_status"] == status
    assert record["unresolved"] == []
    groups = {g["identity"]["measurement_source"]: g for g in record["groups"]}
    assert len(groups) == len(record["groups"]) == len(expected)
    assert set(groups) == set(expected)
    counts = dict(available=0, missing=0, invalid=0, ambiguous=0)
    for source, values in expected.items():
        group = groups[source]
        assert group["identity"]["equipment_instance_id"] == EQUIPMENT
        assert group["identity"]["channel_path"] == (
            "1.8.1" if source == "CAPNOGRAPHY_ETCO2" else f"1.1.{source[-1]}"
        )
        assert group["values"] == values
        local = dict(available=0, missing=0, invalid=0, ambiguous=0)
        for field, value in values.items():
            state = exceptions.get((source, field), "available" if value is not None else "missing")
            meta = group["measurements"][field]
            assert meta["status"] == state
            assert meta["unit"] == "mmHg"
            assert meta["measurement_source"] == source
            assert meta["candidate_count"] == {"available": 1, "missing": 0, "invalid": 1, "ambiguous": 2}[state]
            if state == "available":
                assert meta["equipment_instance_id"] == EQUIPMENT
                assert meta["observation_id"] is not None
                assert meta["result_status"] == ("F" if field == "etco2" and value == 38 else "R")
                assert meta["confirmed_by_user"] is (field == "etco2" and value == 38)
            else:
                assert meta["observation_id"] is None
            counts[state] += 1
            local[state] += 1
        assert group["summary"] == {"supported_parameters": len(values), **{f"{k}_parameters": v for k, v in local.items()}}
    assert record["summary"] == {
        "recognized_observations": sum(counts.values()) - counts["missing"] + counts["ambiguous"],
        "measurement_groups": len(expected), "unresolved_observations": 0,
        "supported_parameters": sum(counts.values()),
        **{f"{k}_parameters": v for k, v in counts.items()},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--confirm-local-test-db", action="store_true", required=True,
                        help="Confirm API and listener both use cis_db_extended_test and outbound is disabled")
    parser.parse_args()
    run = uuid4().hex[:12].upper()
    mrn, visit, bed = (f"FIXTURE-{kind}-{run}" for kind in ("MRN", "REG", "BED"))
    admitted = datetime.now(WIB).replace(microsecond=0) - timedelta(hours=2)
    hemo = f"/hemodynamics/{visit}"
    basic = f"/observations/{visit}"
    query = dict(start_date=admitted.date().isoformat(), end_date=datetime.now(WIB).date().isoformat())
    print(f"Synthetic visit: {visit}", flush=True)
    admission = create_fixture_admission(run, mrn, visit, bed, admitted)
    assert admission["status"] == "accepted" and admission["delivery_status"] == "pending"
    api_request(hemo + "/latest", expected_status=404)
    api_request(basic + "/latest", expected_status=404)
    assert api_request(hemo + "?" + urlencode(query))["records"] == []
    api_request(hemo + "/latest", authenticated=False, expected_status=401)
    api_request(hemo + "?" + urlencode(dict(query, limit=501)), expected_status=422)
    records = []
    final_payload = final_control = None
    for index, (name, rows, expected, exceptions, status) in enumerate(SCENARIOS, 1):
        observed = admitted + timedelta(minutes=index * 5)
        payload, control = build_payload(rows, mrn=mrn, visit=visit, bed=bed,
                                         observed_at=observed, control_id=f"FIXTURE-ORU-{run}-{index:02d}")
        asyncio.run(replay_message(payload, control))
        record = api_request(hemo + "/latest")
        if status is not None:
            verify(record, expected, exceptions, status, observed, visit, bed)
            records.append(record)
            final_payload, final_control = payload, control
        else:
            assert record == records[-1]
        if index <= 5:
            api_request(basic + "/latest", expected_status=404)
        else:
            current = api_request(basic + "/latest")
            assert set(current["vital_signs"]) == set(FIELDS)
            assert datetime.fromisoformat(current["observed_at"].replace("Z", "+00:00")) == observed
            expected_basic = {"heart_rate": 80, "systolic_bp": 120, "cvp": 8} if index == 6 else {"heart_rate": 84}
            assert current["vital_signs"] == {f: expected_basic.get(f) for f in FIELDS}
        print(f"[PASS] {index:02d} {name}", flush=True)
    asyncio.run(replay_message(final_payload, final_control))
    assert api_request(hemo + "/latest") == records[-1]
    assert api_request(hemo + "?" + urlencode(query))["records"] == records
    assert len(api_request(basic + "?" + urlencode(query))["records"]) == 2
    paged = []
    for offset in (0, 2, 4):
        page = api_request(hemo + "?" + urlencode(dict(query, limit=2, offset=offset)))
        assert page["pagination"]["has_more"] is (offset < 4)
        assert len(page["records"]) == 2
        paged.extend(page["records"])
    assert paged == records
    print("[PASS] Duplicate replay, category history and pagination")
    print("ALL HEMODYNAMIC E2E CHECKS PASSED")
    print(f"Visit: {visit}; expected groups: 7; OBXs: {sum(len(s[1])+1 for s in SCENARIOS)}")


if __name__ == "__main__":
    main()
