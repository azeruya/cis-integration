
from dataclasses import dataclass
from typing import Optional

from app.integration.equipment_resolver import (
    parse_containment_path,
)


# =========================================================
# Pump containment profiles
#
# Mindray Manual v35.0:
# Section 5.1, pump parameter definitions
# Section 6.10.1, pump-event examples
# =========================================================

LEGACY_PROFILE = "legacy"

DEDICATED_PROFILE = "dedicated"


@dataclass(frozen=True)
class PumpContainment:

    profile: str

    system_id: str

    pump_index: Optional[int]

    channel_path: str

    channel_role: str

    metric_id: str


# =========================================================
# Classify documented pump containment paths
# =========================================================

def resolve_pump_containment(
    sub_id,
    observation_code,
) -> Optional[PumpContainment]:

    path = parse_containment_path(sub_id)

    if path is None:
        return None

    if not isinstance(observation_code, str):
        return None

    # This classifier handles parameter metrics,
    # not additional waveform specifications.

    if path["extension_id"] is not None:
        return None

    if path["metric_id"] == "0":
        return None

    if path["metric_id"] != observation_code:
        return None

    system_id = path["system_id"]

    virtual_device_id = path[
        "virtual_device_id"
    ]

    channel_id = path["channel_id"]

    # -----------------------------------------------------
    # Legacy pump representation
    #
    # Exact path verified in Section 6.10.1.
    # Physical slot identity is not inferred.
    # -----------------------------------------------------

    if (

        system_id == "1"

        and virtual_device_id == "37"

        and channel_id == "1"
    ):

        return PumpContainment(

            profile=LEGACY_PROFILE,

            system_id=system_id,

            pump_index=None,

            channel_path=path["channel_path"],

            channel_role="legacy_delivery",

            metric_id=path["metric_id"],
        )

    # -----------------------------------------------------
    # Dedicated pump system
    # -----------------------------------------------------

    if system_id != "4":
        return None

    # Device-wide delivery information.

    if (

        virtual_device_id == "0"

        and channel_id == "1"
    ):

        return PumpContainment(

            profile=DEDICATED_PROFILE,

            system_id=system_id,

            pump_index=None,

            channel_path=path["channel_path"],

            channel_role="delivery_information",

            metric_id=path["metric_id"],
        )

    # Device-level metadata.

    if (

        virtual_device_id == "0"

        and channel_id == "0"
    ):

        return PumpContainment(

            profile=DEDICATED_PROFILE,

            system_id=system_id,

            pump_index=None,

            channel_path=path["channel_path"],

            channel_role="equipment_metadata",

            metric_id=path["metric_id"],
        )

    # Documented pump indices: 1 to 24.

    pump_index = int(virtual_device_id)

    if not 1 <= pump_index <= 24:
        return None

    # Reject noncanonical forms such as "03".

    if virtual_device_id != str(pump_index):
        return None

    # Only the currently verified delivery
    # channel roles are supported.

    channel_roles = {

        "1": "primary_delivery",

        "5": "clinician_dose",
    }

    channel_role = channel_roles.get(
        channel_id
    )

    if channel_role is None:
        return None

    return PumpContainment(

        profile=DEDICATED_PROFILE,

        system_id=system_id,

        pump_index=pump_index,

        channel_path=path["channel_path"],

        channel_role=channel_role,

        metric_id=path["metric_id"],
    )
