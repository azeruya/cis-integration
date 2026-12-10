
from dataclasses import dataclass
from typing import Optional

from app.integration.equipment_resolver import (
    parse_containment_path,
)

from app.mapping.alarm_registry import (
    AlarmFacetDefinition,
    resolve_alarm_facet,
)


@dataclass(frozen=True)
class AlarmContainment:

    system_id: str

    virtual_device_id: str

    channel_id: str

    metric_id: str

    channel_path: str

    source_path: str

    facet: int

    definition: AlarmFacetDefinition


def resolve_alarm_containment(
    sub_id,
) -> Optional[AlarmContainment]:

    path = parse_containment_path(sub_id)

    if path is None:
        return None

    extension_id = path["extension_id"]

    if extension_id not in {

        "1",
        "2",
        "3",
        "4",
        "5",
        "6",
        "7",
    }:

        return None

    facet = int(extension_id)

    definition = resolve_alarm_facet(facet)

    if definition is None:
        return None

    return AlarmContainment(

        system_id=path["system_id"],

        virtual_device_id=path[
            "virtual_device_id"
        ],

        channel_id=path["channel_id"],

        metric_id=path["metric_id"],

        channel_path=path["channel_path"],

        source_path=path["metric_path"],

        facet=facet,

        definition=definition,
    )
