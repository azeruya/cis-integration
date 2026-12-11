"""R40 envelope validation; clinical facet eligibility is a separate step."""
from app.integration.obr_classifier import classify_obr_block, ALERT, CONTINUOUS_PARAMETERS, BOUNDED_WAVEFORM


def validate_alarm_message(parsed, raw_message):
    metadata = parsed.get("metadata") or {}
    if any(not isinstance(metadata.get(k), str) or not metadata[k].strip()
           for k in ("sending_application", "sending_facility", "message_control_id")):
        return False
    if metadata.get("hl7_version") != "2.6":
        return False
    # Parser handles one patient context only. Reject multiple contexts.
    segments = raw_message.replace("\r\n", "\r").replace("\n", "\r").split("\r")
    for name in ("MSH", "PID", "PV1"):
        if sum(s[:3] == name for s in segments) > 1:
            return False
    if parsed.get("unassociated_observations"):
        return False
    kinds = []
    for group in parsed.get("observation_groups") or []:
        service = group.get("observation_group", {}).get("universal_service_identifier_components") or {}
        kind = classify_obr_block(service.get("identifier"), service.get("coding_system"))
        if kind not in (ALERT, CONTINUOUS_PARAMETERS, BOUNDED_WAVEFORM) or not group.get("observations"):
            return False
        kinds.append(kind)
    # One alert first, optional unique observation/waveform blocks; Section 6.4 reverses their order.
    return kinds in ([ALERT], [ALERT, CONTINUOUS_PARAMETERS],
                     [ALERT, BOUNDED_WAVEFORM], [ALERT, CONTINUOUS_PARAMETERS, BOUNDED_WAVEFORM],
                     [ALERT, BOUNDED_WAVEFORM, CONTINUOUS_PARAMETERS])
