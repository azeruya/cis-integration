from datetime import date
from typing import Dict, List, Literal, Optional, Union
from pydantic import AwareDatetime, FiniteFloat, model_validator
from app.api.schemas.observations import ObservationResponseBase, ObservationLocation, ObservationPagination
from app.mapping.alarm_registry import is_valid_priority_type


class AlarmCode(ObservationResponseBase):
    code: str
    text: str
    coding_system: str
    label: str


class AlarmEquipment(ObservationResponseBase):
    equipment_identifier_type: Literal['EUI-64', 'DNS']
    equipment_instance_id: str
    equipment_namespace: Optional[str]
    equipment_device_type_hint: Optional[str]


class ThresholdSource(ObservationResponseBase):
    kind: Literal['threshold']
    observation_code: str
    observation_text: Optional[str]
    coding_system: str
    measurement_source: str
    value: FiniteFloat
    unit: str
    unit_code: str
    unit_coding_system: str
    reference_range_raw: Optional[str]
    observed_at: AwareDatetime


class DeviceSource(ObservationResponseBase):
    kind: Literal['device']
    coding_system: str
    code: str
    text: str


class InactivationState(ObservationResponseBase):
    audio: Literal['enabled', 'audio-paused', 'audio-off']
    visual: Literal['enabled', 'alarm-paused', 'alarm-off']
    acknowledged_at_source: bool
    reported_values: List[str]


class AlarmFacet(ObservationResponseBase):
    observation_id: int
    sub_id: str
    result_status: Literal['F', 'R']
    observed_at: Optional[AwareDatetime]


class AlarmEvent(ObservationResponseBase):
    alarm: AlarmCode
    source_path: str
    equipment: AlarmEquipment
    source: Union[ThresholdSource, DeviceSource]
    event_phase: Literal['start','end','escalate','de-escalate','reset','inactivation','acknowledged']
    alarm_state: Literal['active','inactive','latched']
    priority: Literal['PH','PM','PL','PN']
    priority_label: str
    alert_type: Literal['SP','ST','SA']
    alert_type_label: str
    alarm_flag: Literal['H','L','E','A','N']
    inactivation_state: Optional[InactivationState]
    event_at: AwareDatetime
    obr_filler_order_raw: Optional[str]
    obr_parent_raw: Optional[str]
    facets: Dict[str, AlarmFacet]

    @model_validator(mode='after')
    def validate_event(self):
        if not is_valid_priority_type(self.priority, self.alert_type):
            raise ValueError('Invalid priority/category')
        if not {'1','2','3','4','6','7'} <= self.facets.keys() or set(self.facets) - set('1234567'):
            raise ValueError('Invalid alarm facets')
        if self.facets['1'].observed_at != self.event_at:
            raise ValueError('Alarm transition timestamp mismatch')
        return self


class AlarmRecord(ObservationResponseBase):
    observation_group_id: str
    visit_number: str
    observed_at: AwareDatetime
    received_at: AwareDatetime
    message_type: Literal['ORU^R40^ORU_R40']
    record_semantics: Literal['reported_event']
    record_status: Literal['available','unavailable']
    location: Optional[ObservationLocation]
    location_status: Literal['resolved','unresolved']
    event: Optional[AlarmEvent]
    reason: Optional[str]

    @model_validator(mode='after')
    def check_status(self):
        if self.record_status == 'available':
            if self.event is None or self.reason is not None:
                raise ValueError('Invalid available event')
        elif self.event is not None or not self.reason:
            raise ValueError('Invalid unavailable event')
        return self


class HistoricalAlarmResponse(ObservationResponseBase):
    visit_number: str
    start_date: date
    end_date: date
    timezone: str
    pagination: ObservationPagination
    records: List[AlarmRecord]
