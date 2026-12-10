
from app.mapping.clinical_parameter_mapper import (
    map_clinical_numeric_value,
)

from app.mapping.hemodynamic_parameter_registry import (
    resolve_hemodynamic_parameter,
)


# =========================================================
# Hemodynamic numeric mapping
# =========================================================

def map_hemodynamic_numeric_value(record):

    """
    Map a numerical observation using the
    hemodynamic parameter registry.

    Full clinical eligibility must still be
    evaluated before retrieval.
    """

    return map_clinical_numeric_value(

        record,

        parameter_resolver=(
            resolve_hemodynamic_parameter
        ),
    )
