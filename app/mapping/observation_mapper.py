from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal
from types import MappingProxyType
from typing import Optional


# =========================================================
# Measurement definition
# =========================================================

@dataclass(frozen=True)
class ObservationDefinition:

    field_name: str
    observation_code: str
    observation_text: str
    units_code: str
    units_text: str
    display_unit: str
    measurement_source: str
    coding_system: str = "MDC"


# =========================================================
# Supported clinical parameters
# =========================================================

OBSERVATION_DEFINITIONS = (

    ObservationDefinition(
        field_name="heart_rate",
        observation_code="147842",
        observation_text="MDC_ECG_HEART_RATE",
        units_code="264864",
        units_text="MDC_DIM_BEAT_PER_MIN",
        display_unit="bpm",
        measurement_source="ECG",
    ),

    ObservationDefinition(
        field_name="spo2",
        observation_code="150456",
        observation_text="MDC_PULS_OXIM_SAT_O2",
        units_code="262688",
        units_text="MDC_DIM_PERCENT",
        display_unit="%",
        measurement_source="PULSE_OXIMETRY",
    ),

    ObservationDefinition(
        field_name="respiratory_rate",
        observation_code="151562",
        observation_text="MDC_RESP_RATE",
        units_code="264928",
        units_text="MDC_DIM_RESP_PER_MIN",
        display_unit="breaths/min",
        measurement_source="RESPIRATION",
    ),

    ObservationDefinition(
        field_name="systolic_bp",
        observation_code="150021",
        observation_text="MDC_PRESS_BLD_NONINV_SYS",
        units_code="266016",
        units_text="MDC_DIM_MMHG",
        display_unit="mmHg",
        measurement_source="NIBP",
    ),

    ObservationDefinition(
        field_name="diastolic_bp",
        observation_code="150022",
        observation_text="MDC_PRESS_BLD_NONINV_DIA",
        units_code="266016",
        units_text="MDC_DIM_MMHG",
        display_unit="mmHg",
        measurement_source="NIBP",
    ),

    ObservationDefinition(
        field_name="mean_arterial_pressure",
        observation_code="150023",
        observation_text="MDC_PRESS_BLD_NONINV_MEAN",
        units_code="266016",
        units_text="MDC_DIM_MMHG",
        display_unit="mmHg",
        measurement_source="NIBP",
    ),

    ObservationDefinition(
        field_name="temperature",
        observation_code="150344",
        observation_text="MDC_TEMP",
        units_code="268192",
        units_text="MDC_DIM_DEGC",
        display_unit="Cel",
        measurement_source="TEMPERATURE",
    ),

    ObservationDefinition(
        field_name="cvp",
        observation_code="150087",
        observation_text="MDC_PRESS_BLD_VEN_CENT_MEAN",
        units_code="266016",
        units_text="MDC_DIM_MMHG",
        display_unit="mmHg",
        measurement_source="CVP",
    ),
)


# =========================================================
# Read-only lookup registries
# =========================================================

OBSERVATION_REGISTRY = MappingProxyType({

    (
        definition.coding_system,
        definition.observation_code,
    ): definition

    for definition in OBSERVATION_DEFINITIONS
})


SUPPORTED_FIELDS = tuple(
    definition.field_name
    for definition in OBSERVATION_DEFINITIONS
)

SUPPORTED_RESULT_STATUSES = frozenset({
    "F",
    "R",
})


EXCLUDED_OBSERVATION_FLAGS = frozenset({
    "DEMO",
    "INV",
})


def has_excluded_observation_flags(value):

    if value is None or value == "":
        return False

    if not isinstance(value, str):
        return True

    flags = {
        flag.strip().upper()
        for flag in value.split("~")
    }

    return bool(
        flags & EXCLUDED_OBSERVATION_FLAGS
    )


# =========================================================
# Mapping result
# =========================================================

@dataclass(frozen=True)
class MappedObservation:

    observation_id: int
    field_name: str
    value: Decimal
    unit: str
    observed_at: datetime
    measurement_source: str
    observation_code: str
    coding_system: str

    result_status: str

    confirmed_by_user: bool

    equipment_instance_id: Optional[str] = None

    sub_id: Optional[str] = None

    resolved_admission_location_id: Optional[str] = None


# =========================================================
# Measurement lookup
# =========================================================

def get_observation_definition(
    coding_system,
    observation_code,
):

    return OBSERVATION_REGISTRY.get(
        (
            coding_system,
            observation_code,
        )
    )


# =========================================================
# Individual observation mapping
# =========================================================

def map_observation(record):

    """
    Map one eligible numeric observation.

    Patient, admission and message eligibility must
    already have been checked by the retrieval layer.

    Unsupported or invalid measurements return None.
    """

    definition = get_observation_definition(
        record.get("coding_system"),
        record.get("observation_code"),
    )

    if definition is None:

        return None

    if record.get("value_type") != "NM":

        return None

    result_status = record.get("result_status")

    if result_status not in SUPPORTED_RESULT_STATUSES:

        return None

    if has_excluded_observation_flags(
        record.get("abnormal_flags")
    ):

        return None

    if (
        record.get("units_code")
        != definition.units_code
    ):

        return None

    # Reject inconsistent supplied unit descriptions.
    # Missing descriptions are allowed because the
    # unit code is the authoritative identifier.

    units_text = record.get("units_text")

    if (
        units_text is not None
        and units_text != ""
        and units_text != definition.units_text
    ):

        return None

    value = record.get("value_numeric")

    # asyncpg returns PostgreSQL NUMERIC as Decimal.
    # Do not silently parse unrelated raw text here.

    if not isinstance(value, Decimal):

        return None

    if not value.is_finite():

        return None

    observed_at = record.get("observed_at")

    if not isinstance(
        observed_at,
        datetime,
    ):

        return None

    if (
        observed_at.tzinfo is None
        or observed_at.utcoffset() is None
    ):

        return None

    observation_id = record.get(
        "observation_id"
    )

    if (
        type(observation_id) is not int
        or observation_id <= 0
    ):

        return None

    location_id = record.get(
        "resolved_admission_location_id"
    )

    return MappedObservation(

        observation_id=observation_id,

        field_name=definition.field_name,

        value=value,

        unit=definition.display_unit,

        observed_at=observed_at,

        measurement_source=(
            definition.measurement_source
        ),

        observation_code=(
            definition.observation_code
        ),

        coding_system=(
            definition.coding_system
        ),

        equipment_instance_id=record.get(
            "equipment_instance_id"
        ),

        sub_id=record.get(
            "sub_id"
        ),

        resolved_admission_location_id=(
            str(location_id)
            if location_id is not None
            else None
        ),

        result_status=result_status,

        confirmed_by_user=(
            result_status == "F"
        ),
    )