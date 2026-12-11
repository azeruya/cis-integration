
from dataclasses import dataclass
from typing import Optional

from app.integration.equipment_resolver import (
    parse_containment_path,
)

from app.mapping.waveform_registry import (
    WaveformDefinition,
    WaveformMetadataDefinition,
    resolve_waveform,
    resolve_waveform_metadata,
)


@dataclass(frozen=True)
class WaveformContainment:

    system_id: str

    channel_path: str

    waveform_path: str

    metric_id: str

    extension_id: Optional[str]

    role: str

    waveform: WaveformDefinition

    metadata: Optional[
        WaveformMetadataDefinition
    ] = None


# =========================================================
# Resolve waveform samples and associated metadata.
#
# Must only be called within a verified waveform OBR.
# =========================================================

def resolve_waveform_containment(
    sub_id,
    coding_system,
    observation_code,
    value_type,
    observation_text=None,
) -> Optional[WaveformContainment]:

    path = parse_containment_path(sub_id)

    if path is None:
        return None

    extension_id = path["extension_id"]

    channel_path = path["channel_path"]

    metric_id = path["metric_id"]

    waveform = resolve_waveform(

        "MDC",

        metric_id,

        channel_path,
    )

    if waveform is None:
        return None

    # -----------------------------------------------------
    # Base waveform sample array
    # -----------------------------------------------------

    if extension_id is None:

        if value_type != waveform.value_type:
            return None

        resolved = resolve_waveform(

            coding_system,

            observation_code,

            channel_path,

            observation_text,
        )

        if resolved != waveform:
            return None

        return WaveformContainment(

            system_id=path["system_id"],

            channel_path=channel_path,

            waveform_path=path["metric_path"],

            metric_id=metric_id,

            extension_id=None,

            role="samples",

            waveform=waveform,
        )

    # -----------------------------------------------------
    # Supporting waveform metadata
    # -----------------------------------------------------

    metadata = resolve_waveform_metadata(

        coding_system,

        observation_code,

        extension_id,

        value_type,

        observation_text,
    )

    if metadata is None:
        return None

    # Pacing offsets are ECG-specific in our
    # initial supported waveform scope.

    if (

        metadata.role == "pacing_offsets"

        and waveform.field_name != "ecg_lead_ii"
    ):

        return None

    return WaveformContainment(

        system_id=path["system_id"],

        channel_path=channel_path,

        waveform_path=path["metric_path"],

        metric_id=metric_id,

        extension_id=extension_id,

        role=metadata.role,

        waveform=waveform,

        metadata=metadata,
    )
