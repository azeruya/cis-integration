from pathlib import Path
from app.integration.parser import parse_hl7_message, extract_fallback_metadata, parse_hl7_field


def test_extract_fallback_metadata_from_malformed_message():
    # Missing PID/segments entirely -- parse_hl7_message would fail on
    # this, but MSH alone is enough to address an AE ACK back.
    raw_message = (
        "MSH|^~\\&|MINDRAY_EGW|ICU|CIS|HOSPITAL|"
        "20261124100000||ORU^R01^ORU_R01|MSG00001|T|2.5.1\r"
    )

    metadata = extract_fallback_metadata(raw_message)

    assert metadata["message_control_id"] == "MSG00001"
    assert metadata["sending_application"] == "MINDRAY_EGW"
    assert metadata["sending_facility"] == "ICU"
    assert metadata["receiving_application"] == "CIS"
    assert metadata["receiving_facility"] == "HOSPITAL"
    assert metadata["hl7_version"] == "2.5.1"
    assert metadata["delimiters"] == {
        "field": "|",
        "component": "^",
        "repetition": "~",
        "escape": "\\",
        "subcomponent": "&",
    }


def test_extract_fallback_metadata_without_msh_returns_none():
    assert extract_fallback_metadata("not an HL7 message at all") is None


def test_parse_oru_message():

    hl7_file_path = (
        Path(__file__).parent.parent
        / "sample_messages"
        / "sample_oru.hl7"
    )

    raw_message = hl7_file_path.read_text()

    parsed_data = parse_hl7_message(raw_message)

    assert parsed_data is not None

    # Test metadata
    metadata = parsed_data["metadata"]

    assert metadata["message_type"] == "ORU^R01^ORU_R01"
    assert metadata["message_control_id"] == "MSG00001"
    assert metadata["sending_application"] == "MINDRAY_EGW"
    assert metadata["sending_facility"] == "ICU"
    assert metadata["receiving_application"] == "CIS"
    assert metadata["hl7_version"] == "2.5.1"

    assert metadata["delimiters"]["field"] == "|"
    assert metadata["delimiters"]["component"] == "^"
    assert metadata["delimiters"]["repetition"] == "~"
    assert metadata["delimiters"]["escape"] == "\\"
    assert metadata["delimiters"]["subcomponent"] == "&"

    sender = metadata["sending_application_components"]

    assert sender["namespace_id"] == "MINDRAY_EGW"

    # Test patient
    patient = parsed_data["patient"]

    assert patient["patient_id"] == "P000123^^^HOSPITAL^MR"
    assert patient["patient_name"] == "DOE^JANE"
    assert patient["patient_location"] == "ICU^BED03"

    # Test observations
    observations = parsed_data["observations"]

    assert len(observations) == 2

    first_observation = observations[0]

    assert first_observation["observation_id"] == "8867-4^Heart rate^LN"
    assert first_observation["value_type"] == "NM"
    assert first_observation["value"] == "82"
    assert first_observation["units"] == "/min"
    assert first_observation["status"] == "F"

    second_observation = observations[1]

    assert second_observation["observation_id"] == "8310-5^Body temperature^LN"
    assert second_observation["value"] == "37.2"
    assert second_observation["units"] == "Cel"

    first_identifier = first_observation["observation_id_components"]

    assert first_identifier["identifier"] == "8867-4"
    assert first_identifier["text"] == "Heart rate"
    assert first_identifier["coding_system"] == "LN"

    assert first_observation["unit_components"]["raw"] == "/min"

def test_parse_adt_a01_message():

    hl7_file_path = (
        Path(__file__).parent.parent
        / "sample_messages"
        / "sample_adt_a01.hl7"
    )

    raw_message = hl7_file_path.read_text()

    parsed_data = parse_hl7_message(raw_message)

    assert parsed_data is not None

    # Test metadata
    metadata = parsed_data["metadata"]

    assert metadata["message_type"] == "ADT^A01^ADT_A01"
    assert metadata["message_control_id"] == "ADT00001"
    assert metadata["sending_application"] == "SIMRS"
    assert metadata["hl7_version"] == "2.5.1"

    # Test patient
    patient = parsed_data["patient"]

    assert patient["patient_id"] == "P000123^^^HOSPITAL^MR"
    assert patient["patient_name"] == "DOE^JANE"
    assert patient["patient_location"] == "ICU^BED03"
    assert patient["visit_number"] == "ENC001"

    # ADT messages don't necessarily contain OBX segments.
    assert parsed_data["observations"] == []

def test_parse_manual_mindray_oru_message():

    hl7_file_path = (
        Path(__file__).parent.parent
        / "sample_messages"
        / "manual_oru_results.hl7"
    )

    raw_message = hl7_file_path.read_text()

    parsed_data = parse_hl7_message(raw_message)

    assert parsed_data is not None

    # Test delimiters
    delimiters = parsed_data["metadata"]["delimiters"]

    assert delimiters["field"] == "|"
    assert delimiters["component"] == "^"
    assert delimiters["repetition"] == "~"
    assert delimiters["escape"] == "\\"
    assert delimiters["subcomponent"] == "&"

    # Test sending application
    sender = parsed_data["metadata"]["sending_application_components"]

    assert sender["namespace_id"] == "MINDRAY_EGATEWAY"
    assert sender["universal_id"] == "00A0370027E84537"
    assert sender["universal_id_type"] == "EUI-64"

    # Test patient identifier
    patient = parsed_data["patient"]

    assert patient["patient_identifier"]["id"] == "PatientID"
    assert patient["patient_identifier"]["assigning_authority"] == "Hospital"
    assert patient["patient_identifier"]["identifier_type_code"] == "PI"

    # Test observation count
    observations = parsed_data["observations"]

    assert len(observations) == 20

    # First OBX is a structural/device record
    first_observation = observations[0]

    assert first_observation["observation_id_components"]["identifier"] == "69965"
    assert first_observation["observation_id_components"]["text"] == (
        "MDC_DEV_MON_PHYSIO_MULTI_PARAM_MDS"
    )

    # Fourth OBX is the first temperature measurement
    temperature = observations[3]

    assert temperature["value_type"] == "NM"
    assert temperature["value"] == "98.6"
    assert temperature["observation_id_components"]["identifier"] == "150344"
    assert temperature["observation_id_components"]["text"] == "MDC_TEMP"
    assert temperature["observation_id_components"]["coding_system"] == "MDC"

    assert temperature["unit_components"]["identifier"] == "266560"
    assert temperature["unit_components"]["text"] == "MDC_DIM_FAHR"
    assert temperature["unit_components"]["coding_system"] == "MDC"

def test_parse_hl7_field_with_repetitions_and_subcomponents():

    delimiters = {
        "field": "|",
        "component": "^",
        "repetition": "~",
        "escape": "\\",
        "subcomponent": "&",
    }

    value = "ABC&123^Temperature^MDC~DEF&456^Pressure^MDC"

    parsed = parse_hl7_field(value, delimiters)

    assert parsed["raw"] == value
    assert len(parsed["repetitions"]) == 2

    first_repetition = parsed["repetitions"][0]["components"]

    assert first_repetition[0]["raw"] == "ABC&123"
    assert first_repetition[0]["subcomponents"] == ["ABC", "123"]
    assert first_repetition[1]["raw"] == "Temperature"

    second_repetition = parsed["repetitions"][1]["components"]

    assert second_repetition[0]["subcomponents"] == ["DEF", "456"]
    assert second_repetition[1]["raw"] == "Pressure"


def test_multi_obr_groups_keep_observations_and_equipment_separate():
    from app.integration.parser import parse_hl7_message

    def make_obx(set_id, observation_code, value, equipment_id=""):
        fields = ["OBX"] + [""] * 18

        fields[1] = str(set_id)                  # OBX-1
        fields[2] = "NM"                         # OBX-2
        fields[3] = observation_code             # OBX-3
        fields[4] = "1.0.0.0"                    # OBX-4
        fields[5] = value                        # OBX-5
        fields[6] = "bpm"                        # OBX-6
        fields[11] = "R"                         # OBX-11
        fields[18] = equipment_id                # OBX-18

        return "|".join(fields)

    message = "\r".join([
        "MSH|^~\\&|MINDRAY_EGATEWAY|MINDRAY|CIS|HOSPITAL|20190521153718.0000+0800||ORU^R01^ORU_R01|MULTI001|P|2.6",
        "PID|||PatientID^^^Hospital^PI||Test^Patient",
        "PV1||I|ICU^ROOM1^BED1",
        "OBR|1|ORDER1|FILLER1|182777000^monitoring^SCT|||20190521153715.0000+0800",
        make_obx(
            1,
            "8867-4^Heart rate^LN",
            "75",
            "661000049B000205^BIG_DIPPER^661000049B000205^EUI-64"
        ),
        make_obx(2, "8310-5^Body temperature^LN", "37.2"),
        "OBR|2|ORDER2|FILLER2|182777000^monitoring^SCT|||20190521153815.0000+0800",
        make_obx(3, "59408-5^Oxygen saturation^LN", "98"),
    ])

    parsed = parse_hl7_message(message)

    assert parsed is not None

    groups = parsed["observation_groups"]

    assert len(groups) == 2

    # Group 1 contains its two OBX records.
    assert groups[0]["group_index"] == 1
    assert len(groups[0]["observations"]) == 2

    # The second OBX inherits the equipment identifier
    # supplied by the first OBX in the same group.
    assert (
        groups[0]["observations"][0]["resolved_equipment_instance_id"]
        == "661000049B000205"
    )
    assert (
        groups[0]["observations"][1]["resolved_equipment_instance_id"]
        == "661000049B000205"
    )

    # Group 2 starts a fresh equipment identifier context.
    assert groups[1]["group_index"] == 2
    assert len(groups[1]["observations"]) == 1

    assert (
        groups[1]["observations"][0]["resolved_equipment_instance_id"]
        is None
    )

    # Compatibility aliases still point to the first group.
    assert parsed["observation_group"] == groups[0]["observation_group"]
    assert parsed["observations"] == groups[0]["observations"]


def test_multi_obr_block_classification():

    message = "\r".join([
        "MSH|^~\\&|Mindray|HOSPITAL01|CIS|HOSPITAL01|20261209090000+0700||ORU^R01^ORU_R01|CLASS001|T|2.6",
        "PID|||TEST001^^^HOSPITAL01^PI||Synthetic^Patient",
        "PV1||I|ICU^ROOM01^BED01",

        "OBR|1|||182777000^monitoring of patient^SCT|||20261209090000+0700",
        "OBX|1|NM|147842^MDC_ECG_HEART_RATE^MDC|1.1.1.1|80|264864^MDC_DIM_BEAT_PER_MIN^MDC|||||R",

        "OBR|2|||463890002^multiple physiological parameter spot-check analysis system^SCT|||20261209090000+0700",
        "OBX|1|NM|147842^MDC_ECG_HEART_RATE^MDC|1.1.1.1|85|264864^MDC_DIM_BEAT_PER_MIN^MDC|||||R",

        "OBR|3|||100001^CONTINUOUS WAVEFORM^99MNDRY|||20261209090000+0700",
        "OBX|1|NA|131329^MDC_ECG_LEAD_I^MDC|1.1.1.1|120^125^130",

        "OBR|4|||BOUNDED WAVEFORM|||20261209090000+0700",
        "OBX|1|NA|131329^MDC_ECG_LEAD_I^MDC|1.1.1.1|120^125^130",

        "OBR|5|||196616^ALERT^MDC|||20261209090000+0700",
        "OBX|1|ST|TEST^Synthetic alarm^99MNDRY|1.1.1.1|TEST",

        "OBR|6|||100000^PUMP EVENT^99MNDRY|||20261209090000+0700",
        "OBX|1|ST|TEST^Synthetic pump event^99MNDRY|1.1.1.1|TEST",

        "OBR|7|||UNKNOWN^Unknown service^MDC|||20261209090000+0700",
        "OBX|1|NM|147842^MDC_ECG_HEART_RATE^MDC|1.1.1.1|150",
    ]) + "\r"

    parsed = parse_hl7_message(message)

    assert parsed is not None

    groups = parsed["observation_groups"]

    assert len(groups) == 7

    actual_types = [
        group["observation_group"]["block_type"]
        for group in groups
    ]

    assert actual_types == [
        "continuous_parameters",
        "spot_parameters",
        "continuous_waveform",
        "bounded_waveform",
        "alert",
        "pump_event",
        "unknown",
    ]

    assert [
        group["group_index"]
        for group in groups
    ] == list(range(1, 8))

    assert all(
        len(group["observations"]) == 1
        for group in groups
    )
