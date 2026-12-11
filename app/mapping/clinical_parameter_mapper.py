
import json

from dataclasses import dataclass
from decimal import Decimal
from typing import Optional

from app.mapping.clinical_parameter_registry import (
    ClinicalParameterDefinition,
    resolve_clinical_parameter,
)

from app.mapping.observation_source_mapper import (
    resolve_record_source,
)

from app.mapping.unit_mapper import (
    NormalizedNumericValue,
    normalize_numeric_value,
)

from app.observations.value_decoder import (
    decode_numeric,
)


# =========================================================
# Mapped clinical numeric value
# =========================================================

@dataclass(frozen=True)
class MappedClinicalNumericValue:

    definition: ClinicalParameterDefinition

    measurement_source: str

    normalized: NormalizedNumericValue

    equipment_instance_id: Optional[str]

    sub_id: str

    @property
    def field_name(self):

        return self.definition.field_name

    @property
    def value(self):

        return self.normalized.value

    @property
    def unit(self):

        return self.normalized.unit.display_unit


# =========================================================
# Decode persisted numeric representation
# =========================================================

def get_decoded_numeric_value(record):

    if record.get(
        "value_decode_status"
    ) != "decoded":

        return None

    if record.get("value_type") != "NM":

        return None

    payload = record.get("value_decoded")

    # asyncpg may return JSONB as a string.

    if isinstance(payload, str):

        try:

            payload = json.loads(payload)

        except (ValueError, TypeError):

            return None

    if not isinstance(payload, dict):

        return None

    number = payload.get("number")

    value = decode_numeric(number)

    if value is None:

        return None

    # Ensure the decoded representation agrees
    # with the original observation.

    original_value = decode_numeric(
        record.get("value_raw")
    )

    if original_value is None:

        return None

    if original_value != value:

        return None

    stored_numeric = record.get(
        "value_numeric"
    )

    if stored_numeric is not None:

        if not isinstance(
            stored_numeric,
            Decimal,
        ):

            return None

        if not stored_numeric.is_finite():

            return None

        if stored_numeric != value:

            return None

    return value


# =========================================================
# Apply clinical parameter definition
# =========================================================

def map_clinical_numeric_value(
    record,
    *,
    parameter_resolver=resolve_clinical_parameter,
) -> Optional[MappedClinicalNumericValue]:

    """
    Apply source-aware parameter and unit mapping.

    This is not the final clinical retrieval gate.
    Patient matching, result status, abnormal flags,
    equipment safety and timestamps must also be
    validated by the retrieval layer.
    """

    source = resolve_record_source(record)

    if source is None:

        return None

    definition = parameter_resolver(
        record.get("coding_system"),
        record.get("observation_code"),
        source.source,
    )

    if definition is None:

        return None

    observation_text = record.get(
        "observation_text"
    )

    if observation_text not in (
        None,
        "",
        definition.observation_text,
    ):

        return None

    if record.get(
        "value_type"
    ) not in definition.accepted_value_types:

        return None

    if definition.target_unit is None:

        return None

    value = get_decoded_numeric_value(record)

    if value is None:

        return None

    received_unit = (
        record.get("units_coding_system"),
        record.get("units_code"),
    )

    if received_unit not in (
        definition.accepted_units
    ):

        return None

    target_system, target_code = (
        definition.target_unit
    )

    normalized = normalize_numeric_value(
        value,

        coding_system=received_unit[0],

        unit_code=received_unit[1],

        unit_text=record.get("units_text"),

        target_coding_system=target_system,

        target_unit_code=target_code,

        allow_conversion=(
            definition.allow_unit_conversion
        ),
    )

    if normalized is None:

        return None

    return MappedClinicalNumericValue(
        definition=definition,

        measurement_source=source.source,

        normalized=normalized,

        equipment_instance_id=record.get(
            "equipment_instance_id"
        ),

        sub_id=record["sub_id"],
    )
