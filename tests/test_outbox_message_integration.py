
from datetime import datetime

from app.api.schemas.adt import (
    AdmissionEvent,
)

from app.outbound.adt_builder import (
    build_validated_message_from_outbox,
)

from app.outbound.adt_validator import (
    get_field,
)

from app.repositories.outbox_repository import (
    find_outbox_by_id,
)

from tests.test_admission_service import (
    configure_identity,
    event_payload,
    db_test,
)

from tests.test_admission_lifecycle import (
    make_transfer,
    make_discharge,
)

from tests.test_adt_service import (
    process_event,
    make_patient_update,
)


MESSAGE_TIMESTAMP = datetime.fromisoformat(
    "2026-12-04T16:00:00+07:00"
)


# ---------------------------------------------------------
# Helpers
# ---------------------------------------------------------

async def generate_from_database(
    connection,
    result,
):

    record = await find_outbox_by_id(
        connection,
        result["outbox_id"],
    )

    assert record is not None
    assert record["status"] == "pending"
    assert record["payload"] is None

    generated = build_validated_message_from_outbox(
        record,
        message_timestamp=MESSAGE_TIMESTAMP,
    )

    assert generated["validation"]["valid"] is True

    segments = {
        segment.split("|")[0]: segment
        for segment in (
            generated["payload"].rstrip("\r").split("\r")
        )
    }

    assert get_field(
        segments["MSH"],
        10,
    ) == record["message_control_id"]

    return record, generated, segments


# ---------------------------------------------------------
# Actual ADT-created outbox record
# ---------------------------------------------------------

def test_generate_from_real_admission_outbox(
    event_payload,
):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        result = await process_event(
            connection,
            event,
        )

        record, generated, segments = (
            await generate_from_database(
                connection,
                result,
            )
        )

        assert get_field(
            segments["MSH"],
            9,
        ) == "ADT^A01"

        assert get_field(
            segments["PID"],
            3,
        ).split("^")[0] == (
            event.data.patient.mrn
        )

        assert get_field(
            segments["PV1"],
            19,
        ) == (
            event.data.admission.visit_number
        )

        assert get_field(
            segments["PV1"],
            3,
        ).split("^")[2] == (
            event.data.location.bed_code
        )

    db_test(scenario)


# ---------------------------------------------------------
# Full ADT lifecycle
# ---------------------------------------------------------

def test_generate_complete_lifecycle_from_outbox(
    event_payload,
):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        admitted = await process_event(
            connection,
            event,
        )

        transfer_event = make_transfer(event)

        transferred = await process_event(
            connection,
            transfer_event,
        )

        update_event = make_patient_update(
            event,
            "Updated Integration Patient",
        )

        updated = await process_event(
            connection,
            update_event,
        )

        discharge_event = make_discharge(event)

        discharged = await process_event(
            connection,
            discharge_event,
        )

        # Generate messages only after the entire
        # lifecycle has completed.

        events = [
            (admitted, "ADT^A01"),
            (transferred, "ADT^A02"),
            (updated, "ADT^A08"),
            (discharged, "ADT^A03"),
        ]

        messages = {}
        control_ids = set()

        for result, message_type in events:

            record, generated, segments = (
                await generate_from_database(
                    connection,
                    result,
                )
            )

            assert get_field(
                segments["MSH"],
                9,
            ) == message_type

            messages[message_type] = segments

            control_ids.add(
                record["message_control_id"]
            )

        assert len(control_ids) == 4

        original = messages["ADT^A01"]
        transfer = messages["ADT^A02"]
        update = messages["ADT^A08"]
        discharge = messages["ADT^A03"]

        # Original admission must retain
        # its original patient demographics.

        assert get_field(
            original["PID"],
            5,
        ) == event.data.patient.name

        assert get_field(
            transfer["PID"],
            5,
        ) == event.data.patient.name

        assert get_field(
            update["PID"],
            5,
        ) == "Updated Integration Patient"

        assert get_field(
            discharge["PID"],
            5,
        ) == "Updated Integration Patient"

        # Original admission retains old bed.

        assert get_field(
            original["PV1"],
            3,
        ).split("^")[2] == (
            event.data.location.bed_code
        )

        # Transfer and discharge use new bed.

        for message in (transfer, discharge):

            assert get_field(
                message["PV1"],
                3,
            ).split("^")[2] == (
                transfer_event.data.location.bed_code
            )

        # The patient-only update must not
        # fabricate an encounter.

        assert "PV1" not in update

        # Discharge must contain a timestamp.

        assert get_field(
            discharge["PV1"],
            45,
        )

    db_test(scenario)


# ---------------------------------------------------------
# Read-only message generation
# ---------------------------------------------------------

def test_message_generation_does_not_persist_payload(
    event_payload,
):

    async def scenario(connection):

        event = AdmissionEvent.model_validate(
            event_payload
        )

        result = await process_event(
            connection,
            event,
        )

        before = await find_outbox_by_id(
            connection,
            result["outbox_id"],
        )

        generated = (
            build_validated_message_from_outbox(
                before,
                message_timestamp=MESSAGE_TIMESTAMP,
            )
        )

        assert generated["payload"]

        after = await find_outbox_by_id(
            connection,
            result["outbox_id"],
        )

        assert before == after

        assert after["payload"] is None
        assert after["status"] == "pending"
        assert after["attempt_count"] == 0

    db_test(scenario)
