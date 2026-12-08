
from datetime import date
from typing import Annotated, Literal, Optional, Union

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    model_validator,
    field_validator,
)


# ---------------------------------------------------------
# Common types and configuration
# ---------------------------------------------------------

NonEmptyString = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
    ),
]

LocationName = Annotated[
    str,
    StringConstraints(
        strip_whitespace=True,
        min_length=1,
        max_length=255,
    ),
]

Sex = Literal["M", "F", "O", "U"]


class ADTBaseModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


# ---------------------------------------------------------
# Patient schemas
# ---------------------------------------------------------

class PatientReference(ADTBaseModel):
    mrn: NonEmptyString


class PatientDemographics(PatientReference):
    name: NonEmptyString
    dob: date
    sex: Sex


class PatientUpdate(PatientReference):
    name: Optional[NonEmptyString] = None
    dob: Optional[date] = None
    sex: Optional[Sex] = None

    @model_validator(mode="after")
    def validate_update_fields(self):
        fields = ("name", "dob", "sex")

        if not any(
            getattr(self, field) is not None
            for field in fields
        ):
            raise ValueError(
                "At least one demographic field must be supplied"
            )

        return self


# ---------------------------------------------------------
# Admission schemas
# ---------------------------------------------------------

class AdmissionReference(ADTBaseModel):
    visit_number: NonEmptyString


class AdmissionDetails(AdmissionReference):
    admitted_at: AwareDatetime


class DischargeDetails(AdmissionReference):
    discharged_at: AwareDatetime


# ---------------------------------------------------------
# Location schema
# ---------------------------------------------------------

class LocationDetails(ADTBaseModel):

    department_code: NonEmptyString
    department_name: Optional[LocationName] = None

    room_code: Optional[NonEmptyString] = None
    room_name: Optional[LocationName] = None

    bed_code: NonEmptyString
    bed_name: Optional[LocationName] = None

    @field_validator(
        "department_name",
        "room_name",
        "bed_name",
    )
    @classmethod
    def validate_location_name(cls, value):

        if value is None:

            return value

        if any(
            ord(character) < 32
            or 127 <= ord(character) <= 159
            for character in value
        ):

            raise ValueError(
                "Location name contains control characters"
            )

        return value


# ---------------------------------------------------------
# Event-specific payloads
# ---------------------------------------------------------

class AdmissionData(ADTBaseModel):
    patient: PatientDemographics
    admission: AdmissionDetails
    location: LocationDetails


class TransferData(ADTBaseModel):
    patient: PatientReference
    admission: AdmissionReference
    location: LocationDetails
    effective_at: AwareDatetime


class DischargeData(ADTBaseModel):
    patient: PatientReference
    admission: DischargeDetails


class PatientUpdateData(ADTBaseModel):
    patient: PatientUpdate


# ---------------------------------------------------------
# Common ADT event envelope
# ---------------------------------------------------------

class ADTEventBase(ADTBaseModel):
    event_id: NonEmptyString
    occurred_at: AwareDatetime
    source_system: NonEmptyString
    facility_code: NonEmptyString


# ---------------------------------------------------------
# Supported ADT events
# ---------------------------------------------------------

class AdmissionEvent(ADTEventBase):
    event_type: Literal["ADMISSION"]
    data: AdmissionData


class TransferEvent(ADTEventBase):
    event_type: Literal["TRANSFER"]
    data: TransferData


class DischargeEvent(ADTEventBase):
    event_type: Literal["DISCHARGE"]
    data: DischargeData


class PatientUpdateEvent(ADTEventBase):
    event_type: Literal["PATIENT_UPDATE"]
    data: PatientUpdateData


# ---------------------------------------------------------
# Discriminated union
# ---------------------------------------------------------

ADTEvent = Annotated[
    Union[
        AdmissionEvent,
        TransferEvent,
        DischargeEvent,
        PatientUpdateEvent,
    ],
    Field(discriminator="event_type"),
]
