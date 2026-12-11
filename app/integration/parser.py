from app.integration.obr_classifier import (
    classify_obr_block,
)

from app.integration.equipment_resolver import (
    resolve_equipment_identifiers,
)

from hl7apy.parser import parse_message

from app.integration.parser_optimization import (
    configure_parser_optimization,
)

configure_parser_optimization()

def normalize_hl7_message(raw_message):
    """
    Normalize line endings for HL7 parsing.

    HL7 segments are normally separated by carriage returns.
    """
    return raw_message.replace("\r\n", "\r").replace("\n", "\r")


def extract_delimiters(raw_message):
    """
    Read the HL7 delimiters from MSH-1 and MSH-2.

    MSH-1: Field separator
    MSH-2: Component, repetition, escape, subcomponent
    """

    normalized = normalize_hl7_message(raw_message)
    first_segment = normalized.split("\r", 1)[0]

    if not first_segment.startswith("MSH") or len(first_segment) < 8:
        raise ValueError("Invalid or incomplete MSH segment")

    field_separator = first_segment[3]
    encoding_characters = first_segment[4:8]

    if len(encoding_characters) != 4:
        raise ValueError("Invalid MSH-2 encoding characters")

    return {
        "field": field_separator,
        "component": encoding_characters[0],
        "repetition": encoding_characters[1],
        "escape": encoding_characters[2],
        "subcomponent": encoding_characters[3],
    }


def parse_hl7_field(value, delimiters):
    """
    Split a field into repetitions, components and subcomponents.

    The original value is retained under 'raw'.

    This function preserves escape sequences as-is. It does not
    decode them or interpret datatype-specific rules.
    """

    value = value or ""

    repetitions = []

    repetition_values = value.split(delimiters["repetition"])

    for repetition_value in repetition_values:
        components = []

        component_values = repetition_value.split(
            delimiters["component"]
        )

        for component_value in component_values:
            subcomponents = component_value.split(
                delimiters["subcomponent"]
            )

            components.append({
                "raw": component_value,
                "subcomponents": subcomponents
            })

        repetitions.append({
            "components": components
        })

    return {
        "raw": value,
        "repetitions": repetitions
    }


def parse_composite(value, component_names, delimiters):
    """
    Parse a composite field into named components.

    Named properties refer to the first repetition.
    All repetitions and subcomponents remain available.
    """

    parsed = parse_hl7_field(value, delimiters)

    result = {
        "raw": value or "",
        "repetitions": parsed["repetitions"]
    }

    first_components = parsed["repetitions"][0]["components"]

    for index, name in enumerate(component_names):
        if index < len(first_components):
            component = first_components[index]

            result[name] = component["raw"]
            result[f"{name}_subcomponents"] = (
                component["subcomponents"]
            )
        else:
            result[name] = ""
            result[f"{name}_subcomponents"] = []

    return result


def get_field(segment, field_name):
    """
    Safely retrieve a field from an HL7apy segment.

    Example: get_field(pid, 'pid_3')
    """

    if segment is None:
        return ""

    try:
        field = getattr(segment, field_name.lower())
        return field.to_er7() if field else ""
    except (AttributeError, TypeError):
        return ""


def get_segment(message, segment_name):
    """
    Return the first occurrence of a segment.

    find_groups=False is used when parsing the message so segments
    can be accessed directly from message.children.
    """

    if message is None:
        return None

    for segment in message.children:
        if segment.name == segment_name.upper():
            return segment

    return None


def extract_fallback_metadata(raw_message):
    """
    Extract basic MSH metadata without fully parsing the message.

    This is useful when the message is malformed but enough of
    the MSH segment remains to construct an acknowledgement.
    """

    try:
        normalized = normalize_hl7_message(raw_message)
        first_segment = normalized.split("\r", 1)[0]

        if not first_segment.startswith("MSH") or len(first_segment) < 8:
            return None

        delimiters = extract_delimiters(normalized)
        field_separator = delimiters["field"]

        fields = first_segment.split(field_separator)

        # MSH is special:
        # fields[0] contains "MSH"
        # fields[1] is MSH-2
        # fields[2] is MSH-3
        # fields[3] is MSH-4, etc.

        def field_value(index):
            return fields[index] if index < len(fields) else ""

        sending_application = field_value(2)
        sending_facility = field_value(3)
        receiving_application = field_value(4)
        receiving_facility = field_value(5)
        message_timestamp = field_value(6)
        message_type = field_value(8)
        message_control_id = field_value(9)
        processing_id = field_value(10)
        hl7_version = field_value(11)
        accept_ack_type = field_value(14)
        application_ack_type = field_value(15)

        return {
            "sending_application": sending_application,
            "sending_facility": sending_facility,
            "receiving_application": receiving_application,
            "receiving_facility": receiving_facility,
            "message_timestamp": message_timestamp,
            "message_type": message_type,
            "message_control_id": message_control_id,
            "processing_id": processing_id,
            "hl7_version": hl7_version,
            "accept_ack_type": accept_ack_type,
            "application_ack_type": application_ack_type,
            "delimiters": delimiters,
        }

    except (ValueError, IndexError):
        return None


def parse_hl7_message(raw_message):
    """
    Parse an HL7 message into metadata, patient information,
    observation group information and OBX observations.

    Supports the current ORU and ADT fixtures.
    """

    try:
        normalized_message = normalize_hl7_message(raw_message)
        delimiters = extract_delimiters(normalized_message)

        message = parse_message(
            normalized_message,
            find_groups=False
        )

    except Exception:
        return None

    # ---------------------------------------------------------
    # MSH: Message metadata
    # ---------------------------------------------------------

    msh = get_segment(message, "MSH")

    if msh is None:
        return None

    sending_application = get_field(msh, "msh_3")
    sending_facility = get_field(msh, "msh_4")
    receiving_application = get_field(msh, "msh_5")
    receiving_facility = get_field(msh, "msh_6")

    metadata = {
        "sending_application": sending_application,
        "sending_facility": sending_facility,
        "receiving_application": receiving_application,
        "receiving_facility": receiving_facility,
        "message_timestamp": get_field(msh, "msh_7"),
        "message_type": get_field(msh, "msh_9"),
        "message_control_id": get_field(msh, "msh_10"),
        "processing_id": get_field(msh, "msh_11"),
        "hl7_version": get_field(msh, "msh_12"),
        "accept_ack_type": get_field(msh, "msh_15"),
        "application_ack_type": get_field(msh, "msh_16"),
        "delimiters": delimiters,
    }

    metadata["sending_application_components"] = parse_composite(
        sending_application,
        [
            "namespace_id",
            "universal_id",
            "universal_id_type"
        ],
        delimiters
    )

    metadata["sending_facility_components"] = parse_composite(
        sending_facility,
        [
            "namespace_id",
            "universal_id",
            "universal_id_type"
        ],
        delimiters
    )

    # ---------------------------------------------------------
    # PID and PV1: Patient and visit information
    # ---------------------------------------------------------

    pid = get_segment(message, "PID")
    pv1 = get_segment(message, "PV1")

    patient_id = get_field(pid, "pid_3")
    patient_name = get_field(pid, "pid_5")
    patient_location = get_field(pv1, "pv1_3")

    patient_identifier = parse_composite(
        patient_id,
        [
            "id",
            "check_digit",
            "check_digit_scheme",
            "assigning_authority",
            "identifier_type_code",
            "assigning_facility",
            "effective_date",
            "expiration_date",
            "assigning_jurisdiction",
            "assigning_agency_or_department"
        ],
        delimiters
    )

    patient_name_components = parse_composite(
        patient_name,
        [
            "family_name",
            "given_name",
            "middle_name",
            "suffix",
            "prefix",
            "degree",
            "name_type_code"
        ],
        delimiters
    )

    patient_location_components = parse_composite(
        patient_location,
        [
            "point_of_care",
            "room",
            "bed",
            "facility",
            "location_status",
            "person_location_type",
            "building",
            "floor",
            "location_description",
            "comprehensive_location_identifier"
        ],
        delimiters
    )

    patient = {
        "patient_id": patient_id,
        "patient_name": patient_name,
        "visit_number": get_field(pv1, "pv1_19"),
        "patient_location": patient_location,
        "patient_identifier": patient_identifier,
        "patient_name_components": patient_name_components,
        "patient_location_components": patient_location_components,
    }

    # ---------------------------------------------------------
    # OBR and OBX: Observation groups and individual observations
    # ---------------------------------------------------------

    observation_groups = []
    unassociated_observations = []

    current_group = None
    is_alert = metadata["message_type"] == "ORU^R40^ORU_R40"
    # For R40 preserve the entire field, including repetitions, exactly
    # as transmitted. HL7apy's field accessor can select one repetition.
    raw_obrs = iter(line for line in normalized_message.split("\r") if line.startswith("OBR" + delimiters["field"]))
    raw_obxs = iter(line for line in normalized_message.split("\r") if line.startswith("OBX" + delimiters["field"]))

    def raw_field(line, index):
        fields = line.split(delimiters["field"])
        return fields[index] if index < len(fields) else ""

    for segment in message.children:

        # -----------------------------------------------------
        # OBR: Start a new observation group
        # -----------------------------------------------------

        if segment.name == "OBR":


            observation_group = {
                "set_id": get_field(segment, "obr_1"),
                "placer_order_number": get_field(segment, "obr_2"),
                "filler_order_number": get_field(segment, "obr_3"),
                "parent_order_number": get_field(segment, "obr_29"),
                "universal_service_identifier": get_field(segment, "obr_4"),
                "observation_datetime": get_field(segment, "obr_7"),
                "observation_end_datetime": get_field(segment, "obr_8"),
            }


            if is_alert:
                raw_obr = next(raw_obrs, "")
                observation_group["filler_order_number"] = raw_field(raw_obr, 3)
                observation_group["parent_order_number"] = raw_field(raw_obr, 29)

            observation_group["universal_service_identifier_components"] = (
                parse_composite(
                    observation_group["universal_service_identifier"],
                    [
                        "identifier",
                        "text",
                        "coding_system",
                        "alternate_identifier",
                        "alternate_text",
                        "alternate_coding_system"
                    ],
                    delimiters
                )
            )

            service_identifier = observation_group[
                "universal_service_identifier_components"
            ]

            observation_group["block_type"] = classify_obr_block(
                service_identifier.get("identifier"),
                service_identifier.get("coding_system"),
            )

            current_group = {
                "group_index": len(observation_groups) + 1,
                "observation_group": observation_group,
                "observations": [],
            }

            observation_groups.append(current_group)

        # -----------------------------------------------------
        # OBX: Attach to the current observation group
        # -----------------------------------------------------

        elif segment.name == "OBX":


            observation_id = get_field(segment, "obx_3")
            units = get_field(segment, "obx_6")

            observation_method = get_field(segment, "obx_17")

            equipment_identifier = get_field(segment, "obx_18")

            observation_method_components = parse_composite(
                observation_method,
                [
                    "identifier",
                    "text",
                    "coding_system",
                    "alternate_identifier",
                    "alternate_text",
                    "alternate_coding_system",
                ],
                delimiters,
            )


            equipment_identifier_components = parse_composite(
                equipment_identifier,
                [
                    "identifier",
                    "assigning_authority",
                    "identifier_value",
                    "identifier_type",
                ],
                delimiters
            )

            observation_id_components = parse_composite(
                observation_id,
                [
                    "identifier",
                    "text",
                    "coding_system",
                    "alternate_identifier",
                    "alternate_text",
                    "alternate_coding_system"
                ],
                delimiters
            )

            unit_components = parse_composite(
                units,
                [
                    "identifier",
                    "text",
                    "coding_system",
                    "alternate_identifier",
                    "alternate_text",
                    "alternate_coding_system"
                ],
                delimiters
            )

            observation = {
                "set_id": get_field(segment, "obx_1"),
                "value_type": get_field(segment, "obx_2"),
                "observation_id": observation_id,
                "observation_id_components": observation_id_components,
                "sub_id": get_field(segment, "obx_4"),
                "value": get_field(segment, "obx_5"),
                "units": units,
                "unit_components": unit_components,
                "reference_range": get_field(segment, "obx_7"),
                "abnormal_flag": get_field(segment, "obx_8"),
                "status": get_field(segment, "obx_11"),
                "timestamp": get_field(segment, "obx_14"),
                "observation_method": observation_method,
                "observation_method_components": (
                    observation_method_components
                ),
                "equipment_identifier": equipment_identifier,
                "equipment_identifier_components": (
                    equipment_identifier_components
                ),
                "raw_segment": segment.to_er7(),
            }

            if is_alert:
                raw_obx = next(raw_obxs, "")
                observation["value"] = raw_field(raw_obx, 5)
                observation["abnormal_flag"] = raw_field(raw_obx, 8)
                observation["timestamp"] = raw_field(raw_obx, 14)
                observation["raw_segment"] = raw_obx

            if current_group is not None:
                current_group["observations"].append(observation)
            else:
                # Keep track of OBXs that appear before any OBR.
                # Do not silently attach them to an unrelated group.
                unassociated_observations.append(observation)

    # ---------------------------------------------------------
    # Resolve equipment identifiers independently per OBR
    # ---------------------------------------------------------

    for group in observation_groups:
        group["observations"] = resolve_equipment_identifiers(
            group["observations"]
        )

    # ---------------------------------------------------------
    # Backward compatibility with the previous parser structure
    # ---------------------------------------------------------

    if observation_groups:
        first_observation_group = (
            observation_groups[0]["observation_group"]
        )
        first_observations = observation_groups[0]["observations"]
    else:
        first_observation_group = {}
        first_observations = []

    # ---------------------------------------------------------
    # Final parsed result
    # ---------------------------------------------------------

    return {
        "metadata": metadata,
        "patient": patient,

        # New multi-group structure
        "observation_groups": observation_groups,
        "unassociated_observations": unassociated_observations,

        # Compatibility with existing single-group code
        "observation_group": first_observation_group,
        "observations": first_observations,
    }
