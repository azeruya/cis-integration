import math

from datetime import date
from decimal import Decimal
from typing import Literal, Optional, List

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    field_serializer,
)


# =========================================================
# Common response model
# =========================================================

class ObservationResponseBase(BaseModel):

    model_config = ConfigDict(
        extra="forbid",
    )


# =========================================================
# Clinical record statuses
# =========================================================

MeasurementStatus = Literal[
    "available",
    "missing",
    "invalid",
    "ambiguous",
]

ObservationRecordStatus = Literal[
    "complete",
    "partial",
    "unavailable",
]


# =========================================================
# Historical patient location
# =========================================================

class ObservationLocation(
    ObservationResponseBase
):

    admission_location_id: str

    facility_code: str

    department_code: Optional[str]

    department_name: Optional[str]

    room_code: Optional[str]

    room_name: Optional[str]

    bed_code: Optional[str]

    bed_name: Optional[str]


# =========================================================
# Vital-sign values
# =========================================================

class VitalSigns(
    ObservationResponseBase
):

    heart_rate: Optional[Decimal]

    spo2: Optional[Decimal]

    respiratory_rate: Optional[Decimal]

    systolic_bp: Optional[Decimal]

    diastolic_bp: Optional[Decimal]

    mean_arterial_pressure: Optional[Decimal]

    temperature: Optional[Decimal]

    cvp: Optional[Decimal]

    @field_serializer(
        "heart_rate",
        "spo2",
        "respiratory_rate",
        "systolic_bp",
        "diastolic_bp",
        "mean_arterial_pressure",
        "temperature",
        "cvp",
        when_used="json",
        return_type=Optional[float],
    )
    def serialize_numeric_value(self, value):

        if value is None:

            return None

        numeric = float(value)

        if not math.isfinite(numeric):

            raise ValueError(
                "Measurement cannot be represented "
                "as a finite JSON number"
            )

        return numeric


# =========================================================
# Measurement units
# =========================================================

class VitalSignUnits(
    ObservationResponseBase
):

    heart_rate: Literal["bpm"]

    spo2: Literal["%"]

    respiratory_rate: Literal["breaths/min"]

    systolic_bp: Literal["mmHg"]

    diastolic_bp: Literal["mmHg"]

    mean_arterial_pressure: Literal["mmHg"]

    temperature: Literal["Cel"]

    cvp: Literal["mmHg"]


# =========================================================
# Individual measurement provenance
# =========================================================

class MeasurementMetadata(
    ObservationResponseBase
):

    status: MeasurementStatus

    unit: str

    measurement_source: str

    observation_code: str

    coding_system: str

    candidate_count: int = Field(
        ge=0,
    )

    observation_id: Optional[int]

    observed_at: Optional[AwareDatetime]

    equipment_instance_id: Optional[str]

    sub_id: Optional[str]

    resolved_admission_location_id: Optional[str]

    abnormal_flags: Optional[str]

    result_status: Optional[
        Literal["F", "R"]
    ]

    confirmed_by_user: Optional[bool]


class VitalSignMeasurements(
    ObservationResponseBase
):

    heart_rate: MeasurementMetadata

    spo2: MeasurementMetadata

    respiratory_rate: MeasurementMetadata

    systolic_bp: MeasurementMetadata

    diastolic_bp: MeasurementMetadata

    mean_arterial_pressure: MeasurementMetadata

    temperature: MeasurementMetadata

    cvp: MeasurementMetadata


# =========================================================
# Observation availability summary
# =========================================================

class ObservationSummary(
    ObservationResponseBase
):

    supported_parameters: Literal[8]

    available: int = Field(
        ge=0,
        le=8,
    )

    missing: int = Field(
        ge=0,
        le=8,
    )

    invalid: int = Field(
        ge=0,
        le=8,
    )

    ambiguous: int = Field(
        ge=0,
        le=8,
    )


# =========================================================
# Single observation record
# =========================================================

class ObservationRecord(
    ObservationResponseBase
):

    observation_group_id: str

    visit_number: str

    observed_at: AwareDatetime

    received_at: AwareDatetime

    record_status: ObservationRecordStatus

    location: Optional[ObservationLocation]

    location_status: Literal[
        "resolved",
        "unresolved",
    ]

    vital_signs: VitalSigns

    units: VitalSignUnits

    measurements: VitalSignMeasurements

    summary: ObservationSummary


# =========================================================
# Historical retrieval pagination
# =========================================================

class ObservationPagination(
    ObservationResponseBase
):

    limit: int = Field(
        ge=1,
        le=500,
    )

    offset: int = Field(
        ge=0,
        le=100_000,
    )

    returned: int = Field(
        ge=0,
        le=500,
    )

    has_more: bool

    next_offset: Optional[int]

    offset_limit_reached: bool


# =========================================================
# Historical observation response
# =========================================================

class HistoricalObservationResponse(
    ObservationResponseBase
):

    visit_number: str

    start_date: date

    end_date: date

    timezone: str

    pagination: ObservationPagination

    records: List[ObservationRecord]