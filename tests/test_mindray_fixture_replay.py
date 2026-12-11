
import asyncio

import pytest

from scripts import replay_mindray_fixture as replay


# =========================================================
# Shared test configuration
# =========================================================

REPLAY_TIME = "20261209210000+0700"


def prepare(
    fixture="continuous_single_probe",
    **overrides,
):

    arguments = {

        "mrn": "FIXTURE-MRN-001",

        "visit_number": "FIXTURE-REG-001",

        "bed_code": "FIXTURE-BED-001",

        "observed_at": REPLAY_TIME,

        "control_id": "FIXTURE-ORU-TEST001",
    }

    arguments.update(overrides)

    return replay.prepare_replay_message(
        fixture,
        **arguments,
    )


def get_segments(payload, name):

    return [

        segment.split("|")

        for segment in payload.split("\r")

        if segment.startswith(
            name + "|"
        )
    ]


# =========================================================
# Envelope substitution
# =========================================================

def test_replay_replaces_encounter_identity():

    payload, control_id = prepare()

    pid = get_segments(
        payload,
        "PID",
    )[0]

    pv1 = get_segments(
        payload,
        "PV1",
    )[0]

    msh = get_segments(
        payload,
        "MSH",
    )[0]

    assert pid[3] == (
        "FIXTURE-MRN-001^^^HOSPITAL01^PI"
    )

    assert pv1[3] == (
        "ICU^FIXTURE-ROOM"
        "^FIXTURE-BED-001^HOSPITAL01"
    )

    assert pv1[19] == (
        "FIXTURE-REG-001"
    )

    assert msh[9] == control_id


def test_replay_preserves_sender_identity():

    payload, _ = prepare()

    msh = get_segments(
        payload,
        "MSH",
    )[0]

    assert msh[2] == (
        replay.EXPECTED_SENDER_APPLICATION
    )

    assert msh[3] == "MINDRAY"

    assert msh[10] == "T"

    assert msh[11] == "2.6"


def test_generated_control_ids_are_unique():

    _, first = prepare(
        control_id=None
    )

    _, second = prepare(
        control_id=None
    )

    assert first != second

    assert first.startswith(
        "FIXTURE-ORU-"
    )


# =========================================================
# Timestamp substitution
# =========================================================

def test_obr_timestamp_replaced():

    payload, _ = prepare()

    obr = get_segments(
        payload,
        "OBR",
    )[0]

    assert obr[7] == REPLAY_TIME


def test_measurement_timestamp_replaced():

    payload, _ = prepare()

    obxs = get_segments(
        payload,
        "OBX",
    )

    assert obxs[-1][14] == REPLAY_TIME


def test_structural_timestamps_remain_empty():

    payload, _ = prepare()

    obxs = get_segments(
        payload,
        "OBX",
    )

    for fields in obxs[:3]:

        assert replay.get_field(
            fields,
            14,
        ) == ""


def test_relative_measurement_time_preserved(
    monkeypatch,
):

    original = replay.load_fixture(
        "continuous_single_probe"
    )

    fields = original[-1].split("|")

    # Original OBR time is 09:00:00.
    # Measurement occurs five seconds earlier.

    fields[14] = (
        "20261209085955+0700"
    )

    original[-1] = "|".join(fields)

    monkeypatch.setattr(

        replay,

        "load_fixture",

        lambda name: original,
    )

    payload, _ = prepare()

    obxs = get_segments(
        payload,
        "OBX",
    )

    assert obxs[-1][14] == (
        "20261209205955+0700"
    )


# =========================================================
# Preserve clinical data
# =========================================================

@pytest.mark.parametrize(

    "fixture",

    replay.ALLOWED_FIXTURES,
)
def test_all_clinical_fields_preserved(
    fixture,
):

    original = replay.load_fixture(
        fixture
    )

    original_obxs = [

        segment.split("|")

        for segment in original

        if segment.startswith("OBX|")
    ]

    payload, _ = prepare(
        fixture
    )

    prepared_obxs = get_segments(
        payload,
        "OBX",
    )

    assert len(original_obxs) == (
        len(prepared_obxs)
    )

    for before, after in zip(
        original_obxs,
        prepared_obxs,
    ):

        # OBX-14 is the only field
        # permitted to change.

        for index in range(
            max(len(before), len(after))
        ):

            if index == 14:

                continue

            assert replay.get_field(
                before,
                index,
            ) == replay.get_field(
                after,
                index,
            )


def test_payload_uses_hl7_carriage_returns():

    payload, _ = prepare()

    assert "\n" not in payload

    assert payload.endswith("\r")

    assert payload.startswith("MSH|")


# =========================================================
# Safety validation
# =========================================================

@pytest.mark.parametrize(
    "overrides",
    [

        {"mrn": "REAL-PATIENT-001"},

        {"visit_number": "HOSPITAL-VISIT"},

        {"bed_code": "ICU-BED-001"},

        {"control_id": "UNSAFE-ID"},

        {"mrn": "FIXTURE-MRN-001|INVALID"},

        {"mrn": "FIXTURE-MRN-001\rPID"},

        {"observed_at": "20261209210000"},

        {"observed_at": "20991209210000+0700"},
    ],
)
def test_invalid_replay_arguments_rejected(
    overrides,
):

    with pytest.raises(ValueError):

        prepare(**overrides)


def test_unknown_fixture_rejected():

    with pytest.raises(ValueError):

        prepare("unknown_fixture")


def test_path_traversal_rejected():

    with pytest.raises(ValueError):

        prepare("../../other_file")


def test_production_processing_mode_rejected(
    monkeypatch,
):

    segments = replay.load_fixture(
        "continuous_single_probe"
    )

    msh = segments[0].split("|")

    msh[10] = "P"

    segments[0] = "|".join(msh)

    monkeypatch.setattr(

        replay,

        "load_fixture",

        lambda name: segments,
    )

    with pytest.raises(
        ValueError,
        match="test processing mode",
    ):

        prepare()


# =========================================================
# ACK handling
# =========================================================

def make_ack(code="AA", control_id=None):

    if control_id is None:

        control_id = "FIXTURE-ORU-TEST001"

    return f"MSA|{code}|{control_id}\r"


def test_accept_ack():

    assert replay.validate_ack(

        make_ack(),

        "FIXTURE-ORU-TEST001",

    ) == "AA"


@pytest.mark.parametrize(
    "code",
    ["AE", "AR"],
)
def test_negative_ack_rejected(code):

    with pytest.raises(ValueError):

        replay.validate_ack(

            make_ack(code),

            "FIXTURE-ORU-TEST001",
        )


def test_mismatched_ack_rejected():

    with pytest.raises(
        ValueError,
        match="control ID mismatch",
    ):

        replay.validate_ack(

            make_ack(
                control_id="OTHER-ID"
            ),

            "FIXTURE-ORU-TEST001",
        )


def test_missing_msa_rejected():

    with pytest.raises(ValueError):

        replay.validate_ack(

            "MSH|^~\\&\r",

            "FIXTURE-ORU-TEST001",
        )


# =========================================================
# Transport integration
# =========================================================

def test_replay_uses_existing_transport(
    monkeypatch,
):

    payload, control_id = prepare()

    captured = []

    async def fake_send_oru(message):

        captured.append(message)

        return make_ack(
            control_id=control_id
        )

    monkeypatch.setattr(

        replay,

        "send_oru",

        fake_send_oru,
    )

    result = asyncio.run(

        replay.replay_message(
            payload,
            control_id,
        )
    )

    assert captured == [payload]

    assert result == make_ack(
        control_id=control_id
    )


def test_nonlocal_transport_rejected(
    monkeypatch,
):

    monkeypatch.setattr(

        replay,

        "HOST",

        "192.0.2.10",
    )

    payload, control_id = prepare()

    with pytest.raises(
        RuntimeError,
        match="restricted",
    ):

        asyncio.run(

            replay.replay_message(
                payload,
                control_id,
            )
        )


def test_dry_run_does_not_transmit(
    monkeypatch,
    capsys,
):

    async def unexpected_send(*args):

        pytest.fail(
            "Dry run must not transmit"
        )

    monkeypatch.setattr(

        replay,

        "replay_message",

        unexpected_send,
    )

    monkeypatch.setattr(

        "sys.argv",

        [

            "replay_mindray_fixture",

            "continuous_single_probe",

            "--mrn",

            "FIXTURE-MRN-001",

            "--visit",

            "FIXTURE-REG-001",

            "--bed",

            "FIXTURE-BED-001",

            "--time",

            REPLAY_TIME,
        ],
    )

    replay.main()

    output = capsys.readouterr().out

    assert (
        "DRY RUN — no message transmitted"
        in output
    )
