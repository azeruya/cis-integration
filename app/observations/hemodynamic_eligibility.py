
from app.mapping.hemodynamic_parameter_registry import (
    resolve_hemodynamic_parameter,
)

from app.observations.clinical_eligibility import (
    evaluate_clinical_observation,
)


# =========================================================
# Hemodynamic clinical eligibility
# =========================================================

def evaluate_hemodynamic_observation(
    record,
    *,
    service_identifier,
    service_coding_system,
    admitted_at,
    discharged_at=None,
    as_of,
):

    return evaluate_clinical_observation(

        record,

        service_identifier=service_identifier,

        service_coding_system=service_coding_system,

        admitted_at=admitted_at,

        discharged_at=discharged_at,

        as_of=as_of,

        parameter_resolver=(
            resolve_hemodynamic_parameter
        ),
    )
