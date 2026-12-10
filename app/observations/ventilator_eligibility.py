
from app.mapping.ventilator_parameter_registry import (
    resolve_ventilator_parameter,
)

from app.mapping.ventilation_mode_mapper import (
    map_ventilation_mode,
)

from app.observations.clinical_eligibility import (
    evaluate_clinical_observation,
)


def evaluate_ventilator_observation(
    record,
    *,
    service_identifier,
    service_coding_system,
    admitted_at,
    discharged_at=None,
    as_of,
):

    context = {
        "service_identifier": service_identifier,
        "service_coding_system": service_coding_system,
        "admitted_at": admitted_at,
        "discharged_at": discharged_at,
        "as_of": as_of,
    }

    if record.get("observation_code") == "184352":

        return evaluate_clinical_observation(

            record,

            value_mapper=map_ventilation_mode,

            **context,
        )

    return evaluate_clinical_observation(

        record,

        parameter_resolver=(
            resolve_ventilator_parameter
        ),

        **context,
    )
