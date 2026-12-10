import math
from datetime import date
from decimal import Decimal
from typing import Dict, List, Literal, Optional, Union

from pydantic import AwareDatetime, field_serializer, model_validator
from app.api.schemas.observations import (
    ObservationResponseBase, ObservationLocation, ObservationRecordStatus,
    ObservationPagination, MeasurementMetadata,
)
from app.api.schemas.hemodynamics import HemodynamicSourceSummary, HemodynamicSummary
from app.mapping.pump_parameter_registry import PUMP_PARAMETER_DEFINITIONS, get_pump_fields
from app.mapping.pump_status_registry import resolve_pump_status
from app.observations.pump_aggregation import CODED_VALUES


class PumpIdentity(ObservationResponseBase):
    equipment_identifier_type: Literal['EUI-64', 'DNS']
    equipment_instance_id: str
    equipment_namespace: Optional[str]
    equipment_device_type_hint: Optional[str]
    profile: Literal['legacy', 'dedicated']
    system_id: str
    pump_index: Optional[int]
    channel_path: str
    channel_role: Literal['legacy_delivery', 'primary_delivery', 'clinician_dose', 'delivery_information']

    @model_validator(mode='after')
    def check_path(self):
        from app.mapping.pump_containment import resolve_pump_containment
        path = resolve_pump_containment(self.channel_path + '.157993', '157993')
        if path is None or (path.profile, path.system_id, path.pump_index, path.channel_role) != (
                self.profile, self.system_id, self.pump_index, self.channel_role):
            raise ValueError('Invalid pump identity')
        return self


class PumpCodedValue(ObservationResponseBase):
    code: str
    text: str
    coding_system: str
    label: str


class PumpDeliveryGroup(ObservationResponseBase):
    identity: PumpIdentity
    record_status: ObservationRecordStatus
    values: Dict[str, Optional[Union[Decimal, str, PumpCodedValue]]]
    measurements: Dict[str, MeasurementMetadata]
    summary: HemodynamicSourceSummary

    @model_validator(mode='after')
    def check_values(self):
        role = self.identity.channel_role
        expected = set(get_pump_fields(role))
        if set(self.values) != expected or set(self.measurements) != expected:
            raise ValueError('Unexpected pump fields')
        counts = dict.fromkeys(('available','missing','invalid','ambiguous'), 0)
        for field, value in self.values.items():
            d = next(d for d in PUMP_PARAMETER_DEFINITIONS if d.field_name == field and role in d.roles)
            meta = self.measurements[field]
            if (meta.unit, meta.measurement_source, meta.observation_code, meta.coding_system) != (d.unit, role, d.observation_code, d.coding_system):
                raise ValueError('Unexpected pump metadata')
            if (value is not None) != (meta.status == 'available'):
                raise ValueError('Value/status mismatch')
            counts[meta.status] += 1
            if value is None:
                continue
            if d.value_type == 'NM':
                if not isinstance(value, Decimal) or not value.is_finite() or value < 0 or not math.isfinite(float(value)) or (value and not float(value)):
                    raise ValueError('Unsafe pump number')
            elif d.value_type == 'ST':
                if not isinstance(value, str) or not value.strip():
                    raise ValueError('Invalid pump text')
            else:
                if not isinstance(value, PumpCodedValue):
                    raise ValueError('Invalid coded value')
                if field == 'pump_status':
                    status = resolve_pump_status(value.coding_system, value.code, value.text)
                    label = status.label if status and status.text == value.text else None
                else:
                    label = CODED_VALUES.get(field, {}).get((value.coding_system, value.code, value.text))
                if label is None or value.label != label:
                    raise ValueError('Unrecognized pump code')
        if self.summary.supported_parameters != len(expected) or any(getattr(self.summary,k+'_parameters') != n for k,n in counts.items()):
            raise ValueError('Pump summary mismatch')
        return self

    @field_serializer('values', when_used='json')
    def serialize_values(self, values):
        return {k: float(v) if isinstance(v, Decimal) else v.model_dump() if isinstance(v, PumpCodedValue) else v for k,v in values.items()}


class UnresolvedPumpObservation(ObservationResponseBase):
    observation_id: int
    observation_code: str
    coding_system: str
    sub_id: Optional[str]
    reason: str


class InfusionRecord(ObservationResponseBase):
    observation_group_id: str
    visit_number: str
    observed_at: AwareDatetime
    received_at: AwareDatetime
    message_type: Literal['ORU^R42^ORU_R01']
    record_semantics: Literal['reported_event']
    record_status: ObservationRecordStatus
    location: Optional[ObservationLocation]
    location_status: Literal['resolved', 'unresolved']
    groups: List[PumpDeliveryGroup]
    unresolved: List[UnresolvedPumpObservation]
    summary: HemodynamicSummary


class HistoricalInfusionResponse(ObservationResponseBase):
    visit_number: str
    start_date: date
    end_date: date
    timezone: str
    pagination: ObservationPagination
    records: List[InfusionRecord]
