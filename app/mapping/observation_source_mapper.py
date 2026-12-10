
from dataclasses import dataclass
from typing import Optional
from types import MappingProxyType

from app.integration.equipment_resolver import (
    parse_containment_path,
)


# =========================================================
# Observation source definition
# =========================================================

@dataclass(frozen=True)
class ObservationSourceDefinition:

    source: str

    category: str

    channel_path: str

    reference: str


# =========================================================
# Mindray monitor profile
# Reference: eGateway HL7 Manual v35.0
#
# This registry describes documented containment paths.
# It does not establish verified physical device identity.
# =========================================================

def build_source_registry():

    registry = {}

    def register(
        code,
        channel_path,
        source,
        category,
        reference,
    ):

        key = (
            "MDC",
            code,
            channel_path,
        )

        if key in registry:
            raise ValueError(
                f"Duplicate source mapping: {key}"
            )

        registry[key] = ObservationSourceDefinition(
            source=source,
            category=category,
            channel_path=channel_path,
            reference=reference,
        )

    # -----------------------------------------------------
    # Heart rate
    # -----------------------------------------------------

    register(
        "147842",
        "1.7.4",
        "ECG_HEART_RATE",
        "CARDIAC",
        "Data Definitions, Card Rate",
    )

    register(
        "147842",
        "1.1.9",
        "NIBP_HEART_RATE",
        "NIBP",
        "Data Definitions, NIBP 1",
    )

    # -----------------------------------------------------
    # Non-invasive blood pressure
    # -----------------------------------------------------

    for code in (
        "150021",
        "150022",
        "150023",
    ):

        register(
            code,
            "1.1.9",
            "NIBP_INDIVIDUAL",
            "NIBP",
            "Data Definitions, NIBP 1",
        )

        for channel in range(14, 20):

            average_index = channel - 13

            register(
                code,
                f"1.1.{channel}",
                f"NIBP_AVERAGE_{average_index}",
                "NIBP_AVERAGE",
                "Data Definitions, Average NIBP",
            )

    # -----------------------------------------------------
    # Temperature
    # -----------------------------------------------------

    temperature_channels = {
        "1": "TEMPERATURE_PROBE_1",
        "2": "TEMPERATURE_PROBE_2",
        "3": "TEMPERATURE_PROBE_3",
        "5": "TEMPERATURE_SPOT_CHECK",
        "6": "TEMPERATURE_PROBE_4",
    }

    for channel, source in (
        temperature_channels.items()
    ):

        register(
            "150344",
            f"1.2.{channel}",
            source,
            "TEMPERATURE",
            "Data Definitions, Temperature",
        )

    # -----------------------------------------------------
    # Pulse oximetry
    # -----------------------------------------------------

    register(
        "150456",
        "1.3.1",
        "PULSE_OXIMETRY",
        "OXYGENATION",
        "Continuous parameter message example",
    )

    # -----------------------------------------------------
    # Respiratory rate
    # -----------------------------------------------------

    register(
        "151578",
        "1.7.1",
        "THORACIC_RESPIRATION",
        "RESPIRATION",
        "Continuous parameter message example",
    )

    register(
        "151562",
        "1.14.1",
        "ANESTHESIA_RESPIRATORY_RATE",
        "VENTILATOR",
        "Ventilator message example",
    )

    register(
        "151562",
        "1.33.1",
        "SPOT_RESPIRATORY_RATE",
        "SPOT_MEASUREMENT",
        "Spot measurement message example",
    )

    # -----------------------------------------------------
    # Central venous pressure
    #
    # Initial supported direct CVP channel.
    # Reference: Mindray Manual v35.0,
    # Data Definitions, Invasive BP 1, pp. 210–211.
    # -----------------------------------------------------

    register(
        "150087",
        "1.1.1",
        "CVP_DIRECT",
        "INVASIVE_PRESSURE",
        "Data Definitions, Invasive BP 1, pp. 210–211",
    )

    # -----------------------------------------------------
    # Generic invasive blood pressure
    #
    # Mindray Manual v35.0, Section 5.1:
    # Invasive BP 1 and Invasive BP 2.
    #
    # Preserve channel-specific measurement sources.
    # -----------------------------------------------------

    for channel in (1, 2):

        for code in (
            "150017",
            "150018",
            "150019",
        ):

            register(
                code,
                f"1.1.{channel}",
                f"IBP_CHANNEL_{channel}",
                "INVASIVE_PRESSURE",
                "Data Definitions, Invasive BP 1–2",
            )

    # -----------------------------------------------------
    # Specifically identified arterial blood pressure
    # -----------------------------------------------------

    for channel in (1, 2):

        for code in (
            "150037",
            "150038",
            "150039",
        ):

            register(
                code,
                f"1.1.{channel}",
                f"ART_CHANNEL_{channel}",
                "ARTERIAL_PRESSURE",
                "Data Definitions, ART 1–2",
            )

    # -----------------------------------------------------
    # End-tidal carbon dioxide
    #
    # Patient monitor CO2 channel.
    # Mindray Manual v35.0, pp. 243–244.
    #
    # Ventilator-associated CO2 paths are not
    # automatically included.
    # -----------------------------------------------------

    register(
        "151708",
        "1.8.1",
        "CAPNOGRAPHY_ETCO2",
        "CAPNOGRAPHY",
        "Data Definitions, CO2, pp. 243–244",
    )

    # -----------------------------------------------------
    # Ventilator measured parameters
    #
    # Mindray Manual v35.0, Section 5.1
    # Ventilator channel 1: 1.13.1
    # -----------------------------------------------------

    for code in (
        "152490",
        "152196",
        "151976",
        "151817",
    ):

        register(
            code,
            "1.13.1",
            "VENTILATOR_MEASURED",
            "VENTILATION",
            "Data Definitions, Ventilator channel 1",
        )

    # -----------------------------------------------------
    # Ventilator configured settings
    # -----------------------------------------------------

    for code in (
        "16928802",
        "16930360",
        "16929192",
    ):

        register(
            code,
            "1.13.1",
            "VENTILATOR_SETTING",
            "VENTILATION",
            "Data Definitions, Ventilator settings",
        )

    # -----------------------------------------------------
    # Ventilation operating mode
    #
    # Observation identifier: MDC
    # Coded observation value: 99MNDRY
    # -----------------------------------------------------

    register(
        "184352",
        "1.13.3",
        "VENTILATOR_MODE",
        "VENTILATION",
        "Data Definitions, Ventilator channel 3",
    )

    return MappingProxyType(registry)


OBSERVATION_SOURCE_REGISTRY = (
    build_source_registry()
)


# =========================================================
# Resolve observation source
# =========================================================

def resolve_observation_source(
    coding_system,
    observation_code,
    sub_id,
) -> Optional[ObservationSourceDefinition]:
    """
    Resolve a reported observation source using the
    coding system, observation code and containment path.

    Unknown combinations remain unresolved.

    A resolved source is a documented candidate mapping,
    not proof of physical device identity or clinical
    measurement validity.
    """

    if not isinstance(coding_system, str):
        return None

    if not isinstance(observation_code, str):
        return None

    containment = parse_containment_path(sub_id)

    if containment is None:
        return None

    # Additional facets, such as waveform metadata,
    # must not be interpreted as ordinary measurements.

    if containment["extension_id"] is not None:
        return None

    # These particular registry entries describe
    # numeric metrics with matching OBX-3 and OBX-4
    # metric identifiers.

    if containment["metric_id"] != observation_code:
        return None

    key = (
        coding_system,
        observation_code,
        containment["channel_path"],
    )

    return OBSERVATION_SOURCE_REGISTRY.get(key)


def resolve_record_source(record):
    """
    Resolve a source from an observation database record.

    Support existing records using sub_id, without
    requiring newly introduced containment columns.
    """

    return resolve_observation_source(
        coding_system=record.get(
            "coding_system"
        ),

        observation_code=record.get(
            "observation_code"
        ),

        sub_id=record.get(
            "sub_id"
        ),
    )
