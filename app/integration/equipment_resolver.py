
import re


# =========================================================
# Mindray containment tree
# Reference: Mindray eGateway HL7 Manual v35.0, Section 5.7
# =========================================================

CONTAINMENT_PATTERN = re.compile(
    r"[0-9]+\.[0-9]+\.[0-9]+\.[0-9]+"
    r"(?:\.[0-9]+)?"
)

EUI64_PATTERN = re.compile(
    r"[0-9A-Fa-f]{16}"
)


def parse_containment_path(sub_id):
    """
    Parse M.V.C.I or M.V.C.I.F.

    M: System
    V: Virtual device
    C: Channel
    I: Metric
    F: Additional waveform specification index

    Preserve components as strings.
    Do not infer the clinical measurement source here.
    """

    if not isinstance(sub_id, str):
        return None

    if not CONTAINMENT_PATTERN.fullmatch(sub_id):
        return None

    parts = sub_id.split(".")

    if int(parts[0]) == 0:
        return None

    return {
        "system_id": parts[0],
        "virtual_device_id": parts[1],
        "channel_id": parts[2],
        "metric_id": parts[3],
        "extension_id": (
            parts[4]
            if len(parts) == 5
            else None
        ),
        "channel_path": ".".join(parts[:3]),
        "metric_path": ".".join(parts[:4]),
    }


# =========================================================
# Equipment identifier parsing
# Reference: Section 4.3.1.1.1.6.2.13
# =========================================================

def parse_equipment_identity(components):
    """
    Interpret supported OBX-18 equipment identifiers.

    Supported types:
      - EUI-64
      - Mindray custom identifier (DNS)

    Unknown, incomplete or conflicting identifiers
    remain unresolved.
    """

    if not components:
        return None

    repetitions = components.get("repetitions")

    if repetitions is not None:
        if len(repetitions) != 1:
            return None

    identifier = components.get("identifier") or ""

    authority = (
        components.get("assigning_authority") or ""
    )

    identifier_value = (
        components.get("identifier_value") or ""
    )

    identifier_type = (
        components.get("identifier_type") or ""
    )

    if not all(
        isinstance(value, str)
        for value in (
            identifier,
            authority,
            identifier_value,
            identifier_type,
        )
    ):
        return None

    if identifier_type == "EUI-64":

        if not EUI64_PATTERN.fullmatch(identifier):
            return None

        if not EUI64_PATTERN.fullmatch(
            identifier_value
        ):
            return None

        if identifier.upper() != (
            identifier_value.upper()
        ):
            return None

        return {
            "identifier": identifier.upper(),
            "identifier_type": "EUI-64",
            "namespace": None,
            "device_type_hint": authority or None,
        }

    if identifier_type == "DNS":

        if not identifier:
            return None

        if identifier != identifier.strip():
            return None

        if any(
            ord(char) < 32
            or ord(char) == 127
            for char in identifier
        ):
            return None

        if not authority:
            return None

        if identifier_value != "mindray.com":
            return None

        return {
            "identifier": identifier,
            "identifier_type": "DNS",
            "namespace": identifier_value,
            "device_type_hint": authority,
        }

    return None


def equipment_identity_key(identity):
    """
    Internal comparison key.

    A bare equipment identifier alone is insufficient
    to distinguish all equipment identity namespaces.
    """

    if identity["identifier_type"] == "EUI-64":

        return (
            "EUI-64",
            identity["identifier"],
        )

    return (
        identity["identifier_type"],
        identity["namespace"],
        identity["device_type_hint"],
        identity["identifier"],
    )


# =========================================================
# Resolve equipment within one OBR block
# =========================================================

def resolve_equipment_identifiers(observations):
    """
    Resolve equipment identities independently per OBR
    and containment system.

    No inheritance across OBR groups.
    No inheritance across different system IDs.
    No backward inheritance.
    Conflicting identities within a system are unresolved.
    """

    contexts = {}
    conflicted_systems = set()

    for observation in observations:

        containment = parse_containment_path(
            observation.get("sub_id")
        )

        observation[
            "containment_components"
        ] = containment

        observation[
            "resolved_equipment_instance_id"
        ] = None

        observation[
            "resolved_equipment_identity"
        ] = None

        observation[
            "equipment_resolution_status"
        ] = "missing"

        if containment is None:

            observation[
                "equipment_resolution_status"
            ] = "invalid_containment"

            continue

        system_id = containment["system_id"]

        raw_identifier = observation.get(
            "equipment_identifier"
        )

        if system_id in conflicted_systems:

            observation[
                "equipment_resolution_status"
            ] = "conflict"

            continue

        # An explicit equipment identifier is present.
        if raw_identifier:

            identity = parse_equipment_identity(
                observation.get(
                    "equipment_identifier_components"
                )
            )

            if identity is None:

                contexts.pop(system_id, None)

                conflicted_systems.add(system_id)

                observation[
                    "equipment_resolution_status"
                ] = "invalid_identifier"

                continue

            previous = contexts.get(system_id)

            if previous is not None:

                if (
                    equipment_identity_key(previous)
                    != equipment_identity_key(identity)
                ):

                    contexts.pop(system_id, None)

                    conflicted_systems.add(system_id)

                    observation[
                        "equipment_resolution_status"
                    ] = "conflict"

                    continue

            contexts[system_id] = identity

            status = "explicit"

        else:

            identity = contexts.get(system_id)

            if identity is None:
                continue

            status = "inherited"

        observation[
            "resolved_equipment_instance_id"
        ] = identity["identifier"]

        observation[
            "resolved_equipment_identity"
        ] = identity.copy()

        observation[
            "equipment_resolution_status"
        ] = status

    # If conflicting equipment identifiers occurred
    # within a system, invalidate earlier resolutions
    # for that system as well.

    for observation in observations:

        containment = observation.get(
            "containment_components"
        )

        if containment is None:
            continue

        if containment["system_id"] in (
            conflicted_systems
        ):

            observation[
                "resolved_equipment_instance_id"
            ] = None

            observation[
                "resolved_equipment_identity"
            ] = None

            if observation[
                "equipment_resolution_status"
            ] != "invalid_identifier":

                observation[
                    "equipment_resolution_status"
                ] = "conflict"

    return observations
