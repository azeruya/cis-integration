
from dataclasses import dataclass
from types import MappingProxyType


# =========================================================
# Mindray eGateway HL7 Reference Manual v35.0
#
# Section 4.4.1.1.6 - Bounded waveform
# Section 4.6.1.1.6 - Waveform data block
# Section 6.4 - Alert sample messages
# =========================================================

BOUNDED_WAVEFORM_IDENTIFIER = "BOUNDED WAVEFORM"

CONTINUOUS_WAVEFORM_IDENTIFIER = "100001"

CONTINUOUS_WAVEFORM_CODING_SYSTEM = "99MNDRY"

WAVEFORM_MESSAGE_TYPE = "ORU^R40^ORU_R40"


# =========================================================
# Waveform definitions
# =========================================================

@dataclass(frozen=True)
class WaveformDefinition:

    field_name: str
    label: str

    observation_code: str
    observation_text: str
    coding_system: str

    channel_path: str

    unit_code: str
    unit_text: str
    unit_label: str

    value_type: str = "NA"


WAVEFORM_DEFINITIONS = (

    WaveformDefinition(

        field_name="ecg_lead_ii",
        label="ECG Lead II",

        observation_code="131330",
        observation_text="MDC_ECG_ELEC_POTL_II",
        coding_system="MDC",

        channel_path="1.7.6",

        unit_code="266418",
        unit_text="MDC_DIM_MILLI_VOLT",
        unit_label="mV",
    ),

    WaveformDefinition(

        field_name="spo2_pleth",
        label="SpO2 Plethysmography",

        observation_code="150452",
        observation_text="MDC_PULS_OXIM_PLETH",
        coding_system="MDC",

        channel_path="1.3.1",

        unit_code="262656",
        unit_text="MDC_DIM_DIMLESS",
        unit_label="1",
    ),

    WaveformDefinition(

        field_name="arterial_pressure",
        label="Arterial Pressure",

        observation_code="150032",
        observation_text="MDC_PRESS_BLD_ART",
        coding_system="MDC",

        channel_path="1.1.1",

        unit_code="266016",
        unit_text="MDC_DIM_MMHG",
        unit_label="mmHg",
    ),
)


WAVEFORM_REGISTRY = MappingProxyType({

    (
        definition.coding_system,
        definition.observation_code,
        definition.channel_path,
    ): definition

    for definition in WAVEFORM_DEFINITIONS
})


# =========================================================
# Waveform metadata definitions
# =========================================================

@dataclass(frozen=True)
class WaveformMetadataDefinition:

    role: str

    observation_code: str
    observation_text: str

    accepted_extensions: tuple
    accepted_value_types: tuple

    coding_system: str = "MDC"


WAVEFORM_METADATA_DEFINITIONS = (

    # Sampling frequency: specification variant

    WaveformMetadataDefinition(

        role="sample_rate",

        observation_code="0",
        observation_text="MDC_ATTR_SAMP_RATE",

        accepted_extensions=("1",),
        accepted_value_types=("NM",),
    ),

    # Sampling frequency: sample message variant

    WaveformMetadataDefinition(

        role="sample_rate",

        observation_code="68320",
        observation_text="MDC_ATTR_SAMPLE_RATE",

        accepted_extensions=("1",),
        accepted_value_types=("NM",),
    ),

    # Resolution: specification variant

    WaveformMetadataDefinition(

        role="resolution",

        observation_code="67917",
        observation_text="MDC_ATTR_NU_MSMT_RES",

        accepted_extensions=("2",),
        accepted_value_types=("NM",),
    ),

    # Resolution: sample message variant

    WaveformMetadataDefinition(

        role="resolution",

        observation_code="2381",
        observation_text="MDC_ATTR_NU_MSMT_RES",

        accepted_extensions=("2",),
        accepted_value_types=("NM",),
    ),

    # Data range: sample message variant

    WaveformMetadataDefinition(

        role="sample_range",

        observation_code="68323",
        observation_text="MDC_ATTR_DATA_RANGE",

        accepted_extensions=("3",),
        accepted_value_types=("NM",),
    ),

    # Invalid marker: specification variant

    WaveformMetadataDefinition(

        role="invalid_marker",

        observation_code="196660",
        observation_text="MDC_EVT_INOP",

        accepted_extensions=("3", "4"),
        accepted_value_types=("NM",),
    ),

    # Invalid marker: sample message variant

    WaveformMetadataDefinition(

        role="invalid_marker",

        observation_code="262196",
        observation_text="MDC_EVT_INOP",

        accepted_extensions=("3", "4"),
        accepted_value_types=("NM",),
    ),

    # ECG pacing offsets from Section 6.4

    WaveformMetadataDefinition(

        role="pacing_offsets",

        observation_code="664069",
        observation_text="MDC_ECG_BEAT_PACED_OFFSET",

        accepted_extensions=("5",),
        accepted_value_types=("NA",),
    ),
)


WAVEFORM_METADATA_REGISTRY = MappingProxyType({

    (
        definition.coding_system,
        definition.observation_code,
    ): definition

    for definition in WAVEFORM_METADATA_DEFINITIONS
})


REQUIRED_WAVEFORM_METADATA = frozenset({

    "sample_rate",

    "resolution",
})


# =========================================================
# Accepted waveform metadata units
# =========================================================

WAVEFORM_SAMPLE_RATE_UNITS = MappingProxyType({

    ("MDC", "264608"): "MDC_DIM_PER_SEC",

    ("MDC", "264640"): "MDC_DIM_HZ",
})


WAVEFORM_PACING_OFFSET_UNIT = (

    "MDC",

    "264338",
)


# =========================================================
# Local implementation limits
#
# These are CIS resource limits, not device
# capabilities or normative clinical limits.
# =========================================================

MAX_WAVEFORM_SAMPLES = 10000

MAX_WAVEFORM_RAW_LENGTH = 65536

MAX_BOUNDED_WAVEFORMS = 3


# =========================================================
# Registry resolution
# =========================================================

def resolve_waveform(
    coding_system,
    observation_code,
    channel_path,
    observation_text=None,
):

    if not all(

        isinstance(value, str)

        for value in (
            coding_system,
            observation_code,
            channel_path,
        )
    ):

        return None

    definition = WAVEFORM_REGISTRY.get(

        (
            coding_system,
            observation_code,
            channel_path,
        )
    )

    if definition is None:
        return None

    if observation_text not in (

        None,

        "",

        definition.observation_text,
    ):

        return None

    return definition


def resolve_waveform_metadata(
    coding_system,
    observation_code,
    extension_id,
    value_type,
    observation_text=None,
):

    if not all(

        isinstance(value, str)

        for value in (
            coding_system,
            observation_code,
            extension_id,
            value_type,
        )
    ):

        return None

    definition = WAVEFORM_METADATA_REGISTRY.get(

        (
            coding_system,
            observation_code,
        )
    )

    if definition is None:
        return None

    if extension_id not in (
        definition.accepted_extensions
    ):

        return None

    if value_type not in (
        definition.accepted_value_types
    ):

        return None

    if observation_text not in (

        None,

        "",

        definition.observation_text,
    ):

        return None

    return definition


def is_bounded_waveform_service(
    identifier,
    coding_system,
):

    return (

        identifier == BOUNDED_WAVEFORM_IDENTIFIER

        and coding_system in (None, "")
    )
