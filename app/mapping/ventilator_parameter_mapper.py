
from app.mapping.clinical_parameter_mapper import (
    map_clinical_numeric_value,
)

from app.mapping.ventilator_parameter_registry import (
    resolve_ventilator_parameter,
)


def map_ventilator_numeric_value(record):

    return map_clinical_numeric_value(

        record,

        parameter_resolver=(
            resolve_ventilator_parameter
        ),
    )
