import math
from datetime import date
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import AwareDatetime, Field, field_serializer, model_validator
from app.api.schemas.observations import (
    ObservationResponseBase, ObservationLocation, ObservationRecordStatus,
    ObservationPagination, MeasurementMetadata,
)

HemodynamicField = Literal[
    "ibp_systolic", "ibp_diastolic", "ibp_mean", "arterial_systolic",
    "arterial_diastolic", "arterial_mean", "etco2",
]


class HemodynamicIdentity(ObservationResponseBase):
    equipment_identifier_type: Literal["EUI-64", "DNS"]
    equipment_instance_id: str
    equipment_namespace: Optional[str]
    equipment_device_type_hint: Optional[str]
    measurement_source: Literal[
        "IBP_CHANNEL_1", "IBP_CHANNEL_2", "ART_CHANNEL_1", "ART_CHANNEL_2",
        "CAPNOGRAPHY_ETCO2",
    ]
    channel_path: str


class HemodynamicSourceSummary(ObservationResponseBase):
    supported_parameters: int = Field(ge=0)
    available_parameters: int = Field(ge=0)
    missing_parameters: int = Field(ge=0)
    invalid_parameters: int = Field(ge=0)
    ambiguous_parameters: int = Field(ge=0)


class HemodynamicSummary(HemodynamicSourceSummary):
    recognized_observations: int = Field(ge=0)
    measurement_groups: int = Field(ge=0)
    unresolved_observations: int = Field(ge=0)


class HemodynamicSourceGroup(ObservationResponseBase):
    identity: HemodynamicIdentity
    record_status: ObservationRecordStatus
    values: Dict[HemodynamicField, Optional[Decimal]]
    measurements: Dict[HemodynamicField, MeasurementMetadata]
    summary: HemodynamicSourceSummary

    @model_validator(mode="after")
    def validate_fields(self):
        source = self.identity.measurement_source
        expected = ({"etco2"} if source == "CAPNOGRAPHY_ETCO2" else
                    {f"{'ibp' if source.startswith('IBP') else 'arterial'}_{suffix}"
                     for suffix in ("systolic", "diastolic", "mean")})
        if set(self.values) != expected or set(self.measurements) != expected:
            raise ValueError("Incorrect fields for hemodynamic source")
        for field, value in self.values.items():
            metadata = self.measurements[field]
            if (value is not None) != (metadata.status == "available"):
                raise ValueError("Value and measurement status disagree")
            if metadata.unit != "mmHg" or metadata.measurement_source != source:
                raise ValueError("Unexpected hemodynamic unit or source")
            if value is not None:
                numeric = float(value)
                if not math.isfinite(numeric) or (value != 0 and numeric == 0):
                    raise ValueError("Unsafe JSON numeric value")
        return self

    @field_serializer("values", when_used="json", return_type=Dict[str, Optional[float]])
    def serialize_values(self, values):
        return {field: None if value is None else float(value) for field, value in values.items()}


class UnresolvedHemodynamicObservation(ObservationResponseBase):
    observation_id: int
    observation_code: str
    coding_system: str
    sub_id: Optional[str]
    reason: str


class HemodynamicRecord(ObservationResponseBase):
    observation_group_id: str
    visit_number: str
    observed_at: AwareDatetime
    received_at: AwareDatetime
    record_status: ObservationRecordStatus
    location: Optional[ObservationLocation]
    location_status: Literal["resolved", "unresolved"]
    groups: List[HemodynamicSourceGroup]
    unresolved: List[UnresolvedHemodynamicObservation]
    summary: HemodynamicSummary


class HistoricalHemodynamicResponse(ObservationResponseBase):
    visit_number: str
    start_date: date
    end_date: date
    timezone: str
    pagination: ObservationPagination
    records: List[HemodynamicRecord]
