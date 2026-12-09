from app.outbound.adt_validator import (
    validate_adt_message,
)

from copy import deepcopy
from datetime import datetime

import pytest

from app.outbound.adt_mapper import (
    map_adt_snapshot,
)

from app.outbound.adt_builder import (
    ADTBuildError,
    build_msh,
    build_evn,
    build_pid,
    build_pv1,
    build_patient_location,
)

from tests.test_adt_mapper import (
    admission_snapshot,
)


MESSAGE_TIMESTAMP = datetime.fromisoformat(
    "2026-12-04T08:05:00+07:00"
)


@pytest.fixture
def mapped_admission(admission_snapshot):

    return map_adt_snapshot(
        admission_snapshot
    )


# ---------------------------------------------------------
# MSH tests
# ---------------------------------------------------------

def test_build_msh(mapped_admission):

    result = build_msh(
        mapped_admission,
        message_control_id="CIS001",
        message_timestamp=MESSAGE_TIMESTAMP,
    )

    fields = result.split("|")

    assert fields[0] == "MSH"
    assert fields[1] == "^~\\&"

    # MSH field numbering is offset by one.

    assert fields[2] == "CIS"
    assert fields[3] == "HOSPITAL01"
    assert fields[4] == ""
    assert fields[5] == ""
    assert fields[6] == "20261204080500+0700"
    assert fields[8] == "ADT^A01"
    assert fields[9] == "CIS001"
    assert fields[10] == "T"
    assert fields[11] == "2.6"
    assert fields[17] == "UNICODE UTF-8"


def test_msh_production_processing_id(
    mapped_admission,
):

    result = build_msh(
        mapped_admission,
        message_control_id="CIS001",
        message_timestamp=MESSAGE_TIMESTAMP,
        processing_id="P",
    )

    assert result.split("|")[10] == "P"


def test_msh_custom_sending_application(
    mapped_admission,
):

    result = build_msh(
        mapped_admission,
        message_control_id="CIS001",
        message_timestamp=MESSAGE_TIMESTAMP,
        sending_application="CIS-PADANG",
    )

    assert result.split("|")[2] == "CIS-PADANG"


@pytest.mark.parametrize(
    "control_id",
    [
        "",
        "CIS|001",
        "CIS^001",
        "CIS\r001",
    ],
)
def test_msh_invalid_control_id(
    mapped_admission,
    control_id,
):

    with pytest.raises(ADTBuildError):

        build_msh(
            mapped_admission,
            message_control_id=control_id,
            message_timestamp=MESSAGE_TIMESTAMP,
        )


def test_msh_invalid_processing_id(
    mapped_admission,
):

    with pytest.raises(ADTBuildError):

        build_msh(
            mapped_admission,
            message_control_id="CIS001",
            message_timestamp=MESSAGE_TIMESTAMP,
            processing_id="INVALID",
        )


def test_msh_rejects_naive_timestamp(
    mapped_admission,
):

    with pytest.raises(ValueError):

        build_msh(
            mapped_admission,
            message_control_id="CIS001",
            message_timestamp=datetime(
                2026, 12, 4, 8, 5
            ),
        )


# ---------------------------------------------------------
# EVN tests
# ---------------------------------------------------------

def test_build_evn(mapped_admission):

    result = build_evn(
        mapped_admission
    )

    assert result == (
        "EVN|A01|20261204080000+0700"
    )


def test_evn_uses_event_timestamp(
    mapped_admission,
):

    msh = build_msh(
        mapped_admission,
        message_control_id="CIS001",
        message_timestamp=MESSAGE_TIMESTAMP,
    )

    evn = build_evn(
        mapped_admission
    )

    assert msh.split("|")[6] == (
        "20261204080500+0700"
    )

    assert evn.split("|")[2] == (
        "20261204080000+0700"
    )


# ---------------------------------------------------------
# PID tests
# ---------------------------------------------------------

def test_build_pid(mapped_admission):

    result = build_pid(
        mapped_admission
    )

    assert result == (
        "PID|||000123^^^HOSPITAL01^PI"
        "||Test Patient||20000520|M"
    )


def test_pid_preserves_leading_zeroes(
    mapped_admission,
):

    result = build_pid(
        mapped_admission
    )

    identifier = result.split("|")[3]

    assert identifier.split("^")[0] == "000123"


def test_pid_preserves_full_name(
    mapped_admission,
):

    mapped_admission["patient"]["display_name"] = (
        "Muhammad Abdul Rahman"
    )

    result = build_pid(
        mapped_admission
    )

    assert result.split("|")[5] == (
        "Muhammad Abdul Rahman"
    )


def test_pid_escapes_reserved_characters(
    mapped_admission,
):

    mapped_admission["patient"]["display_name"] = (
        "Ali & Ahmad^Test|Name"
    )

    result = build_pid(
        mapped_admission
    )

    assert result.split("|")[5] == (
        "Ali \\T\\ Ahmad\\S\\Test\\F\\Name"
    )


def test_pid_preserves_unicode(
    mapped_admission,
):

    mapped_admission["patient"]["display_name"] = (
        "José Ahmad"
    )

    result = build_pid(
        mapped_admission
    )

    assert result.split("|")[5] == "José Ahmad"

    assert (
        result.encode("utf-8").decode("utf-8")
        == result
    )


def test_pid_other_sex_mapped_to_unknown(
    mapped_admission,
):

    mapped_admission["patient"][
        "administrative_sex"
    ] = "O"

    result = build_pid(
        mapped_admission
    )

    assert result.split("|")[8] == "U"

    # Canonical data remains unchanged.
    assert mapped_admission["patient"][
        "administrative_sex"
    ] == "O"


def test_pid_missing_identifier(
    mapped_admission,
):

    mapped_admission["patient"][
        "identifier_value"
    ] = ""

    with pytest.raises(ADTBuildError):

        build_pid(
            mapped_admission
        )


# ---------------------------------------------------------
# Location tests
# ---------------------------------------------------------

def test_build_patient_location(
    mapped_admission,
):

    result = build_patient_location(
        mapped_admission["location"]
    )

    assert result == (
        "ICU^ICU01^BED03^HOSPITAL01"
    )


def test_location_without_room(
    mapped_admission,
):

    mapped_admission["location"][
        "room_code"
    ] = None

    result = build_patient_location(
        mapped_admission["location"]
    )

    assert result == (
        "ICU^^BED03^HOSPITAL01"
    )


def test_location_requires_bed(
    mapped_admission,
):

    mapped_admission["location"][
        "bed_code"
    ] = ""

    with pytest.raises(ADTBuildError):

        build_patient_location(
            mapped_admission["location"]
        )


# ---------------------------------------------------------
# PV1 tests
# ---------------------------------------------------------

def test_build_admission_pv1(
    mapped_admission,
):

    result = build_pv1(
        mapped_admission
    )

    fields = result.split("|")

    assert fields[0] == "PV1"
    assert fields[1] == ""
    assert fields[2] == "I"

    assert fields[3] == (
        "ICU^ICU01^BED03^HOSPITAL01"
    )

    assert fields[19] == "REG001"

    assert fields[44] == (
        "20261204080000+0700"
    )

    assert len(fields) == 45


def test_build_transfer_pv1(
    admission_snapshot,
):

    snapshot = deepcopy(
        admission_snapshot
    )

    snapshot["event"]["event_type"] = (
        "TRANSFER"
    )

    snapshot["previous_location"] = deepcopy(
        snapshot["location"]
    )

    snapshot["previous_location"]["end_at"] = (
        "2026-12-04T10:00:00+07:00"
    )

    snapshot["location"]["admission_location_id"] = (
        "location-002"
    )

    snapshot["location"]["bed_code"] = "BED05"

    snapshot["location"]["start_at"] = (
        "2026-12-04T10:00:00+07:00"
    )

    snapshot["event"]["occurred_at"] = (
        "2026-12-04T10:00:00+07:00"
    )

    mapped = map_adt_snapshot(
        snapshot
    )

    result = build_pv1(mapped)

    fields = result.split("|")

    assert fields[3] == (
        "ICU^ICU01^BED05^HOSPITAL01"
    )

    assert fields[19] == "REG001"

    assert "BED03" not in result


def test_build_discharge_pv1(
    admission_snapshot,
):

    snapshot = deepcopy(
        admission_snapshot
    )

    snapshot["event"]["event_type"] = (
        "DISCHARGE"
    )

    discharged_at = (
        "2026-12-04T13:00:00+07:00"
    )

    snapshot["event"]["occurred_at"] = (
        discharged_at
    )

    snapshot["admission"]["status"] = (
        "discharged"
    )

    snapshot["admission"]["discharged_at"] = (
        discharged_at
    )

    snapshot["location"]["end_at"] = (
        discharged_at
    )

    mapped = map_adt_snapshot(
        snapshot
    )

    result = build_pv1(mapped)

    fields = result.split("|")

    assert fields[19] == "REG001"

    assert fields[44] == (
        "20261204080000+0700"
    )

    assert fields[45] == (
        "20261204130000+0700"
    )


def test_patient_only_a08_has_no_pv1(
    admission_snapshot,
):

    snapshot = deepcopy(
        admission_snapshot
    )

    snapshot["event"]["event_type"] = (
        "PATIENT_UPDATE"
    )

    snapshot["admission"] = None
    snapshot["location"] = None

    mapped = map_adt_snapshot(
        snapshot
    )

    assert build_pv1(mapped) is None


def test_pv1_requires_admission(
    mapped_admission,
):

    mapped_admission["admission"] = None

    with pytest.raises(ADTBuildError):

        build_pv1(
            mapped_admission
        )


def test_pv1_requires_visit_number(
    mapped_admission,
):

    mapped_admission["admission"][
        "visit_number"
    ] = ""

    with pytest.raises(ADTBuildError):

        build_pv1(
            mapped_admission
        )


# ---------------------------------------------------------
# General safety tests
# ---------------------------------------------------------

def test_unsupported_event_code(
    mapped_admission,
):

    mapped_admission["event_code"] = "A99"

    with pytest.raises(ADTBuildError):

        build_evn(
            mapped_admission
        )


def test_builders_do_not_modify_mapped_data(
    mapped_admission,
):

    original = deepcopy(
        mapped_admission
    )

    build_msh(
        mapped_admission,
        message_control_id="CIS001",
        message_timestamp=MESSAGE_TIMESTAMP,
    )

    build_evn(mapped_admission)
    build_pid(mapped_admission)
    build_pv1(mapped_admission)

    assert mapped_admission == original


def build_validated_message_from_outbox(
    outbox_record,
    message_timestamp=None,
    sending_application="CIS",
    processing_id="T",
):

    """
    Generate and validate an outbound HL7 payload.

    Does not persist or transmit the message.
    """

    payload = build_message_from_outbox(
        outbox_record,
        message_timestamp=message_timestamp,
        sending_application=sending_application,
        processing_id=processing_id,
    )

    validation = validate_adt_message(
        payload=payload,
        snapshot=outbox_record["event_snapshot"],
        expected_control_id=(
            outbox_record["message_control_id"]
        ),
        expected_sending_application=(
            sending_application
        ),
        expected_processing_id=processing_id,
    )

    return {
        "payload": payload,
        "validation": validation,
    }
