
from dataclasses import dataclass
from types import MappingProxyType
from typing import Optional, Tuple

from app.mapping.clinical_parameter_registry import (
    CLINICAL_PARAMETER_DEFINITIONS,
    resolve_clinical_parameter,
)

from app.mapping.observation_source_mapper import (
    resolve_record_source,
)

from app.observations.clinical_eligibility import (
    ClinicalEligibilityResult,
    evaluate_clinical_observation,
    reject,
)

from app.integration.obr_classifier import (
    is_parameter_block,
)


# =========================================================
# Clinical candidate model
# =========================================================

@dataclass(frozen=True)
class ClinicalCandidate:

    record: dict

    eligibility: ClinicalEligibilityResult


# =========================================================
# Aggregated parameter result
# =========================================================

@dataclass(frozen=True)
class AggregatedClinicalParameter:

    field_name: str

    status: str

    candidates: Tuple[ClinicalCandidate, ...]

    selected: Optional[ClinicalCandidate] = None

    reason: Optional[str] = None

    @property
    def candidate_count(self):

        return len(self.candidates)

    @property
    def value(self):

        if self.selected is None:
            return None

        return self.selected.eligibility.mapped.value

    @property
    def mapped(self):

        if self.selected is None:
            return None

        return self.selected.eligibility.mapped


# =========================================================
# Clinical parameter lookup by observation code
# =========================================================

def build_code_index():

    index = {}

    for definition in (
        CLINICAL_PARAMETER_DEFINITIONS
    ):

        key = (
            definition.coding_system,
            definition.observation_code,
        )

        fields = index.setdefault(key, [])

        if definition.field_name not in fields:

            fields.append(
                definition.field_name
            )

    return MappingProxyType({

        key: tuple(fields)

        for key, fields in index.items()
    })


CLINICAL_CODE_INDEX = build_code_index()


CLINICAL_FIELDS = tuple(dict.fromkeys(

    definition.field_name

    for definition
    in CLINICAL_PARAMETER_DEFINITIONS
))


# =========================================================
# Candidate collection
# =========================================================

def collect_clinical_candidates(
    observations,
    *,
    service_identifier,
    service_coding_system,
    admitted_at,
    discharged_at=None,
    as_of,
):

    candidates = {

        field: []

        for field in CLINICAL_FIELDS
    }

    for record in observations:

        coding_system = record.get(
            "coding_system"
        )

        observation_code = record.get(
            "observation_code"
        )

        if not all(
            isinstance(value, str)

            for value in (
                coding_system,
                observation_code,
            )
        ):

            continue

        possible_fields = (
            CLINICAL_CODE_INDEX.get(
                (
                    coding_system,
                    observation_code,
                ),
                (),
            )
        )

        # Structural definitions and unrelated
        # observation codes are not candidates.

        if not possible_fields:

            continue

        source = resolve_record_source(
            record
        )

        # A recognized clinical code with unknown
        # source cannot safely be ignored.

        if source is None:

            candidate = ClinicalCandidate(

                record=record,

                eligibility=reject(
                    "unresolved_measurement_source"
                ),
            )

            for field in possible_fields:

                candidates[field].append(
                    candidate
                )

            continue

        definition = resolve_clinical_parameter(
            coding_system,
            observation_code,
            source.source,
        )

        # Known source, but not an accepted source
        # for the basic clinical parameter.
        #
        # Example: averaged NIBP or NIBP-associated HR.

        if definition is None:

            continue

        eligibility = evaluate_clinical_observation(
            record,

            service_identifier=(
                service_identifier
            ),

            service_coding_system=(
                service_coding_system
            ),

            admitted_at=admitted_at,

            discharged_at=discharged_at,

            as_of=as_of,
        )

        candidates[
            definition.field_name
        ].append(

            ClinicalCandidate(

                record=record,

                eligibility=eligibility,
            )
        )

    return candidates


# =========================================================
# Resolve one clinical parameter
# =========================================================

def aggregate_clinical_parameter(
    field_name,
    candidates,
):

    candidates = tuple(candidates)

    candidate_count = len(candidates)

    if candidate_count == 0:

        return AggregatedClinicalParameter(

            field_name=field_name,

            status="missing",

            candidates=candidates,

            reason="no_target_measurement",
        )

    # Never choose a candidate arbitrarily.
    #
    # This also includes multiple identical values
    # and valid + invalid competing observations.

    if candidate_count > 1:

        return AggregatedClinicalParameter(

            field_name=field_name,

            status="ambiguous",

            candidates=candidates,

            reason="multiple_target_measurements",
        )

    candidate = candidates[0]

    if not candidate.eligibility.eligible:

        return AggregatedClinicalParameter(

            field_name=field_name,

            status="invalid",

            candidates=candidates,

            reason=candidate.eligibility.reason,
        )

    return AggregatedClinicalParameter(

        field_name=field_name,

        status="available",

        candidates=candidates,

        selected=candidate,
    )


# =========================================================
# Aggregate one OBR observation group
# =========================================================

def aggregate_clinical_group(
    observations,
    *,
    service_identifier,
    service_coding_system,
    admitted_at,
    discharged_at=None,
    as_of,
):

    """
    Aggregate measurements from exactly one OBR group.

    The caller is responsible for verifying the
    patient and encounter association and ensuring
    all observations belong to the same group.

    Returns internal aggregation results.
    Does not construct the public API response.
    """

    if not is_parameter_block(
        service_identifier,
        service_coding_system,
    ):

        raise ValueError(
            "Ineligible observation group"
        )

    candidates = collect_clinical_candidates(

        observations,

        service_identifier=service_identifier,

        service_coding_system=service_coding_system,

        admitted_at=admitted_at,

        discharged_at=discharged_at,

        as_of=as_of,
    )

    measurements = {

        field: aggregate_clinical_parameter(
            field,
            candidates[field],
        )

        for field in CLINICAL_FIELDS
    }

    summary = {

        "supported_parameters": len(
            CLINICAL_FIELDS
        ),

        "available_parameters": 0,

        "missing_parameters": 0,

        "invalid_parameters": 0,

        "ambiguous_parameters": 0,
    }

    for measurement in measurements.values():

        summary[
            f"{measurement.status}_parameters"
        ] += 1

    available = summary[
        "available_parameters"
    ]

    if available == len(CLINICAL_FIELDS):

        record_status = "complete"

    elif available > 0:

        record_status = "partial"

    else:

        record_status = "unavailable"

    return {

        "record_status": record_status,

        "vital_signs": {

            field: measurement.value

            for field, measurement
            in measurements.items()
        },

        "measurements": measurements,

        "summary": summary,
    }
