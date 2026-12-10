
import json

from dataclasses import dataclass
from typing import Optional

from app.mapping.observation_source_mapper import (
    resolve_record_source,
)

from app.mapping.unit_mapper import resolve_unit

from app.mapping.ventilation_mode_registry import (
    VentilationModeDefinition,
    resolve_ventilation_mode,
    VENTILATION_MODE_OBSERVATION_CODE,
    VENTILATION_MODE_OBSERVATION_TEXT,
    VENTILATION_MODE_OBSERVATION_SYSTEM,
    VENTILATION_MODE_SOURCE,
)


# =========================================================
# Mapped ventilation mode
# =========================================================

@dataclass(frozen=True)
class MappedVentilationMode:

    definition: VentilationModeDefinition

    measurement_source: str

    equipment_instance_id: Optional[str]

    sub_id: Optional[str]

    @property
    def field_name(self):
        return "ventilation_mode"

    @property
    def value(self):

        return {
            "code": self.definition.code,
            "text": self.definition.text,
            "coding_system": (
                self.definition.coding_system
            ),
            "label": self.definition.label,
        }

    @property
    def unit(self):
        return "1"


# =========================================================
# Read persisted decoded value
# =========================================================

def get_decoded_payload(record):

    if record.get("value_decode_status") != "decoded":

        return None

    payload = record.get("value_decoded")

    if isinstance(payload, str):

        try:

            payload = json.loads(payload)

        except (ValueError, TypeError):

            return None

    if not isinstance(payload, dict):

        return None

    return payload


# =========================================================
# Map a coded ventilation mode
# =========================================================

def map_ventilation_mode(record):

    if record.get("coding_system") != (
        VENTILATION_MODE_OBSERVATION_SYSTEM
    ):

        return None

    if record.get("observation_code") != (
        VENTILATION_MODE_OBSERVATION_CODE
    ):

        return None

    if record.get("observation_text") not in (

        None,

        "",

        VENTILATION_MODE_OBSERVATION_TEXT,
    ):

        return None

    if record.get("value_type") != "CNE":

        return None

    source = resolve_record_source(record)

    if source is None:

        return None

    if source.source != VENTILATION_MODE_SOURCE:

        return None

    unit = resolve_unit(

        record.get("units_coding_system"),

        record.get("units_code"),

        record.get("units_text"),
    )

    if unit is None:

        return None

    if (
        unit.coding_system,
        unit.code,
    ) != ("MDC", "262656"):

        return None

    payload = get_decoded_payload(record)

    if payload is None:

        return None

    code = payload.get("identifier")

    text = payload.get("text")

    coding_system = payload.get("coding_system")

    definition = resolve_ventilation_mode(

        coding_system,

        code,

        text,
    )

    if definition is None:

        return None

    # Verify the primary coded components
    # against the original persisted OBX-5.
    #
    # This initial implementation accepts
    # standard HL7 component delimiters.

    raw_value = record.get("value_raw")

    if not isinstance(raw_value, str):

        return None

    components = raw_value.split("^")

    if len(components) < 3:

        return None

    if components[0] != code:

        return None

    if components[1] != (text or ""):

        return None

    if components[2] != coding_system:

        return None

    return MappedVentilationMode(

        definition=definition,

        measurement_source=source.source,

        equipment_instance_id=record.get(
            "equipment_instance_id"
        ),

        sub_id=record.get("sub_id"),
    )
