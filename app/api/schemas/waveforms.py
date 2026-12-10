from datetime import date
from typing import Dict, List, Literal, Optional, Tuple
from pydantic import AwareDatetime, FiniteFloat, Field, model_validator
from app.api.schemas.observations import ObservationResponseBase, ObservationLocation, ObservationPagination
from app.api.schemas.alarms import AlarmEquipment


class Waveform(ObservationResponseBase):
    field_name: Literal['ecg_lead_ii', 'spo2_pleth', 'arterial_pressure']
    waveform_path: str
    equipment_identity: AlarmEquipment
    sample_rate_hz: FiniteFloat = Field(gt=0)
    sample_interval_seconds: FiniteFloat = Field(gt=0)
    resolution: FiniteFloat = Field(gt=0)
    unit: Literal['mV', '1', 'mmHg']
    sample_count: int = Field(ge=1, le=10000)
    invalid_sample_count: int = Field(ge=0, le=10000)
    raw_samples: List[int] = Field(max_length=10000)
    samples: List[Optional[FiniteFloat]] = Field(max_length=10000)
    sample_range: Optional[Tuple[int, int]]
    invalid_marker: Optional[int]
    pacing_offsets_ms: Optional[List[FiniteFloat]]
    recording_start_at: AwareDatetime
    recording_end_at: AwareDatetime
    provenance: Dict[str, Optional[int]]

    @model_validator(mode='after')
    def check_counts(self):
        if len(self.samples) != self.sample_count or len(self.raw_samples) != self.sample_count:
            raise ValueError('Sample count mismatch')
        if self.samples.count(None) != self.invalid_sample_count:
            raise ValueError('Invalid sample count mismatch')
        if any((v is None) != (raw == self.invalid_marker) for raw, v in zip(self.raw_samples, self.samples)):
            raise ValueError('Invalid sample position mismatch')
        return self


class WaveformRecord(ObservationResponseBase):
    observation_group_id: str
    visit_number: str
    observed_at: AwareDatetime
    recording_end_at: AwareDatetime
    received_at: AwareDatetime
    message_type: Literal['ORU^R40^ORU_R40']
    record_semantics: Literal['bounded_snapshot']
    associated_alarm_group_id: Optional[str]
    alarm_association: Literal['same_message_encounter','unresolved']
    location: Optional[ObservationLocation]
    location_status: Literal['resolved','unresolved']
    record_status: Literal['available','partial','unavailable']
    reason: Optional[str]
    waveforms: List[Waveform] = Field(max_length=3)

    @model_validator(mode='after')
    def check_record(self):
        if bool(self.associated_alarm_group_id) != (self.alarm_association == 'same_message_encounter'):
            raise ValueError('Alarm association mismatch')
        if self.recording_end_at <= self.observed_at:
            raise ValueError('Invalid recording interval')
        if any(w.recording_start_at != self.observed_at or w.recording_end_at != self.recording_end_at for w in self.waveforms):
            raise ValueError('Waveform interval mismatch')
        valid = sum(w.sample_count - w.invalid_sample_count for w in self.waveforms)
        invalid = sum(w.invalid_sample_count for w in self.waveforms)
        expected = 'unavailable' if not valid else 'partial' if invalid else 'available'
        if self.record_status != expected or bool(self.reason) != (expected == 'unavailable'):
            raise ValueError('Waveform availability mismatch')
        return self


class HistoricalWaveformResponse(ObservationResponseBase):
    visit_number: str
    start_date: date
    end_date: date
    timezone: str
    pagination: ObservationPagination
    records: List[WaveformRecord] = Field(max_length=10)
