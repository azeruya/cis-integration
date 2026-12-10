from decimal import Decimal, InvalidOperation
from app.observations.waveform_decoder import prepare_waveform_observation

from app.integration.timestamp_utils import parse_hl7_timestamp
from app.observations.value_interpreter import (
    prepare_decoded_observation,
)


def parse_numeric_value(value, value_type):
    """
    Convert an OBX value to Decimal only when OBX-2 is NM.
    """

    if value_type != "NM" or not value:
        return None

    try:
        number = Decimal(value)

        if not number.is_finite():
            return None

        return number

    except InvalidOperation:
        return None

async def save_observation_group_and_results(
    connection,
    integration_message_id,
    parsed_data
):
    """
    Save all OBR groups and their associated OBX records.

    All groups and observations from one HL7 message are saved
    inside a single database transaction.
    """

    observation_groups = parsed_data.get("observation_groups", [])
    message_delimiters = (
        parsed_data.get("metadata") or {}
    ).get("delimiters")
    unassociated_observations = parsed_data.get(
        "unassociated_observations", []
    )

    # Do not silently discard OBX records that have no OBR.
    if unassociated_observations:
        raise ValueError(
            "Cannot save observations without an associated OBR group"
        )

    # ADT messages normally have no OBR or OBX records.
    if not observation_groups:
        return {
            "observation_group_id": None,
            "observation_group_ids": [],
            "group_count": 0,
            "observation_count": 0,
        }

    group_query = """
        INSERT INTO observation_groups (
            integration_message_id,
            group_index,
            placer_order_number,
            filler_order_number,
            observation_code,
            observation_text,
            coding_system,
            group_observed_at,
            group_observation_end_at,
            obr_filler_order_raw,
            obr_parent_raw
        )
        VALUES (
            $1, $2, $3, $4, $5,
            $6, $7, $8, $9, $10, $11
        )
        RETURNING observation_group_id;
    """
    
    observation_query = """
        INSERT INTO observations (
            observation_group_id,
            obx_set_id,
            observation_code,
            observation_text,
            coding_system,
            sub_id,
            value_type,
            value_raw,
            value_numeric,
            units_code,
            units_text,
            reference_range,
            abnormal_flags,
            result_status,
            observed_at,
            equipment_instance_id,
            raw_obx_segment,
            units_coding_system,
            observation_method_raw,
            observation_method_code,
            observation_method_text,
            observation_method_coding_system,
            equipment_identifier_raw,
            equipment_resolution_status,
            equipment_identifier_type,
            equipment_namespace,
            equipment_device_type_hint,
            containment_system_id,
            containment_virtual_device_id,
            containment_channel_id,
            containment_metric_id,
            containment_extension_id,

            value_decode_status,
            value_decode_reason,
            value_decoded
        )
        VALUES (
            $1, $2, $3, $4, $5,
            $6, $7, $8, $9, $10,
            $11, $12, $13, $14, $15,
            $16, $17, $18, $19, $20,
            $21, $22, $23, $24, $25,
            $26, $27, $28, $29, $30,
            $31, $32,

            $33, $34, $35::jsonb
        );
    """

    observation_group_ids = []
    total_observation_count = 0

    for group_data in observation_groups:

        group = group_data["observation_group"]
        observations = group_data["observations"]

        service_identifier = (
            group.get(
                "universal_service_identifier_components"
            ) or {}
        )

        group_observed_at = parse_hl7_timestamp(
            group.get("observation_datetime")
        )

        group_observation_end_at = parse_hl7_timestamp(
            group.get("observation_end_datetime")
        )

        # Use the sequential index assigned by the parser.
        group_index = group_data["group_index"]

        # -------------------------------------------------
        # Insert OBR group
        # -------------------------------------------------

        observation_group_id = await connection.fetchval(
            group_query,
            integration_message_id,
            group_index,
            group.get("placer_order_number") or None,
            group.get("filler_order_number") or None,
            service_identifier.get("identifier") or None,
            service_identifier.get("text") or None,
            service_identifier.get("coding_system") or None,
            group_observed_at,
            group_observation_end_at,
            group.get("filler_order_number") or None,
            group.get("parent_order_number") or None,
        )

        observation_group_ids.append(observation_group_id)

        # -------------------------------------------------
        # Insert OBX records belonging to this OBR
        # -------------------------------------------------

        for observation in observations:

            identifier = (
                observation.get(
                    "observation_id_components"
                ) or {}
            )

            units = (
                observation.get("unit_components") or {}
            )
            method = (
                observation.get(
                    "observation_method_components"
                ) or {}
            )
            equipment_identity = (
                observation.get(
                    "resolved_equipment_identity"
                ) or {}
            )
            containment = (
                observation.get(
                    "containment_components"
                ) or {}
            )
            value_type = observation.get("value_type")
            raw_value = observation.get("value")
            preserve_empty = (
                parsed_data["metadata"].get("message_type") == "ORU^R40^ORU_R40"
                and group.get("block_type") == "alert"
                and identifier.get("identifier") == "68483"
                and identifier.get("coding_system") == "MDC"
                and (observation.get("sub_id") or "").endswith(".5")
                and value_type == "ST"
            )

            numeric_value = parse_numeric_value(
                raw_value,
                value_type
            )
            bounded_waveform = (
                (parsed_data.get("metadata") or {}).get("message_type") == "ORU^R40^ORU_R40"
                and service_identifier.get("identifier") == "BOUNDED WAVEFORM"
                and service_identifier.get("coding_system") in (None, "")
            )
            decoder = prepare_waveform_observation if bounded_waveform else prepare_decoded_observation
            decoded_fields = decoder(
                observation,
                message_delimiters,
            )

            observed_at = parse_hl7_timestamp(
                observation.get("timestamp")
            )
                        
            await connection.execute(
                observation_query,

                # Existing observation fields
                observation_group_id,
                observation.get("set_id") or None,
                identifier.get("identifier") or None,
                identifier.get("text") or None,
                identifier.get("coding_system") or None,
                observation.get("sub_id") or None,
                value_type or None,
                raw_value if preserve_empty else (raw_value or None),
                numeric_value,
                units.get("identifier") or None,
                units.get("text") or None,
                observation.get("reference_range") or None,
                observation.get("abnormal_flag") or None,
                observation.get("status") or None,
                observed_at,
                observation.get(
                    "resolved_equipment_instance_id"
                ),
                observation.get("raw_segment") or None,

                # Migration 008 metadata
                units.get("coding_system") or None,
                observation.get("observation_method") or None,
                method.get("identifier") or None,
                method.get("text") or None,
                method.get("coding_system") or None,
                observation.get("equipment_identifier") or None,

                # Migration 009 equipment resolution metadata
                observation.get(
                    "equipment_resolution_status"
                ) or None,

                equipment_identity.get(
                    "identifier_type"
                ) or None,

                equipment_identity.get(
                    "namespace"
                ) or None,

                equipment_identity.get(
                    "device_type_hint"
                ) or None,

                # Migration 009 containment metadata
                containment.get("system_id") or None,

                containment.get("virtual_device_id") or None,

                containment.get("channel_id") or None,

                containment.get("metric_id") or None,

                containment.get("extension_id") or None,
                # Migration 010 decoded observation metadata

                decoded_fields["value_decode_status"],

                decoded_fields["value_decode_reason"],

                decoded_fields["value_decoded"],
            )

            total_observation_count += 1

    return {
        # Compatibility with the previous return structure
        "observation_group_id": observation_group_ids[0],

        # New multi-group information
        "observation_group_ids": observation_group_ids,
        "group_count": len(observation_group_ids),
        "observation_count": total_observation_count,
    }
