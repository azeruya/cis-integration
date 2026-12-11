import math
from datetime import date
from decimal import Decimal
from typing import Dict, List, Literal, Optional

from pydantic import AwareDatetime, field_serializer, model_validator
from app.api.schemas.observations import (
    ObservationResponseBase, ObservationLocation, ObservationRecordStatus,
    ObservationPagination, MeasurementMetadata,
)
from app.api.schemas.hemodynamics import HemodynamicSourceSummary, HemodynamicSummary
from app.mapping.ventilation_mode_registry import resolve_ventilation_mode


class VentilatorIdentity(ObservationResponseBase):
    equipment_identifier_type: Literal["EUI-64", "DNS"]
    equipment_instance_id: str
    equipment_namespace: Optional[str]
    equipment_device_type_hint: Optional[str]
    module_path: Literal["1.13"]


class VentilationMode(ObservationResponseBase):
    code: str
    text: str
    coding_system: Literal["99MNDRY"]
    label: str

    @model_validator(mode="after")
    def validate_mode(self):
        definition = resolve_ventilation_mode(self.coding_system, self.code, self.text)
        if definition is None or definition.label != self.label or definition.text != self.text:
            raise ValueError("Unrecognized ventilation mode")
        return self


class VentilatorMeasured(ObservationResponseBase):
    respiratory_rate_measured: Optional[Decimal]
    fio2_measured: Optional[Decimal]
    peep_measured: Optional[Decimal]
    peak_pressure: Optional[Decimal]

    @field_serializer("*", when_used="json", return_type=Optional[float])
    def serialize_number(self, value):
        return None if value is None else float(value)


class VentilatorSettings(ObservationResponseBase):
    respiratory_rate_set: Optional[Decimal]
    fio2_set: Optional[Decimal]
    peep_set: Optional[Decimal]

    @field_serializer("*", when_used="json", return_type=Optional[float])
    def serialize_number(self, value):
        return None if value is None else float(value)


# Explicit expected output units, sources and observation identities.
EXPECTED = {
    "ventilation_mode": ("1", "VENTILATOR_MODE", "184352"),
    "respiratory_rate_measured": ("breaths/min", "VENTILATOR_MEASURED", "152490"),
    "respiratory_rate_set": ("breaths/min", "VENTILATOR_SETTING", "16928802"),
    "fio2_measured": ("%", "VENTILATOR_MEASURED", "152196"),
    "fio2_set": ("%", "VENTILATOR_SETTING", "16930360"),
    "peep_measured": ("cmH2O", "VENTILATOR_MEASURED", "151976"),
    "peep_set": ("cmH2O", "VENTILATOR_SETTING", "16929192"),
    "peak_pressure": ("cmH2O", "VENTILATOR_MEASURED", "151817"),
}


class VentilatorDeviceGroup(ObservationResponseBase):
    identity: VentilatorIdentity
    record_status: ObservationRecordStatus
    ventilation_mode: Optional[VentilationMode]
    measured: VentilatorMeasured
    settings: VentilatorSettings
    measurements: Dict[str, MeasurementMetadata]
    summary: HemodynamicSourceSummary

    @model_validator(mode="after")
    def validate_fields(self):
        values = {**self.measured.model_dump(), **self.settings.model_dump(),
                  "ventilation_mode": self.ventilation_mode}
        if set(self.measurements) != set(EXPECTED):
            raise ValueError("Incorrect ventilator measurement fields")
        counts = {status: 0 for status in ("available", "missing", "invalid", "ambiguous")}
        for field, value in values.items():
            metadata = self.measurements[field]
            unit, source, code = EXPECTED[field]
            if (metadata.unit, metadata.measurement_source, metadata.observation_code,
                    metadata.coding_system) != (unit, source, code, "MDC"):
                raise ValueError("Unexpected ventilator metadata")
            if (value is not None) != (metadata.status == "available"):
                raise ValueError("Value and measurement status disagree")
            if value is not None and field != "ventilation_mode":
                numeric = float(value)
                if not math.isfinite(numeric) or (value != 0 and numeric == 0):
                    raise ValueError("Unsafe JSON numeric value")
            counts[metadata.status] += 1
        if self.summary.supported_parameters != len(EXPECTED) or any(
            getattr(self.summary, status + "_parameters") != count for status, count in counts.items()
        ):
            raise ValueError("Ventilator summary mismatch")
        return self


class UnresolvedVentilatorObservation(ObservationResponseBase):
    observation_id: int
    observation_code: str
    coding_system: str
    sub_id: Optional[str]
    reason: str


class VentilatorRecord(ObservationResponseBase):
    observation_group_id: str
    visit_number: str
    observed_at: AwareDatetime
    received_at: AwareDatetime
    record_status: ObservationRecordStatus
    location: Optional[ObservationLocation]
    location_status: Literal["resolved", "unresolved"]
    groups: List[VentilatorDeviceGroup]
    unresolved: List[UnresolvedVentilatorObservation]
    summary: HemodynamicSummary


class HistoricalVentilatorResponse(ObservationResponseBase):
    visit_number: str
    start_date: date
    end_date: date
    timezone: str
    pagination: ObservationPagination
    records: List[VentilatorRecord]
