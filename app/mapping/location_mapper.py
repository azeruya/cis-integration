from dataclasses import dataclass
from typing import Dict, Iterable, Optional


# =========================================================
# Exceptions
# =========================================================

class LocationMappingError(ValueError):
    pass


class LocationMappingNotFoundError(LocationMappingError):
    pass


class LocationMappingConflictError(LocationMappingError):
    pass


# =========================================================
# Validation
# =========================================================

def validate_code(value, field, optional=False):

    if value is None and optional:

        return

    if not isinstance(value, str):

        raise LocationMappingError(
            f"{field} must be a string"
        )

    if not value or value != value.strip():

        raise LocationMappingError(
            f"{field} must be non-empty "
            "and normalized"
        )

    if any(
        ord(character) < 32
        or 127 <= ord(character) <= 159
        for character in value
    ):

        raise LocationMappingError(
            f"{field} contains control characters"
        )


# =========================================================
# Canonical location identity
# =========================================================

@dataclass(frozen=True)
class LocationIdentity:

    facility_code: str
    department_code: str
    room_code: Optional[str]
    bed_code: str

    def __post_init__(self):

        validate_code(
            self.facility_code,
            "facility_code",
        )

        validate_code(
            self.department_code,
            "department_code",
        )

        validate_code(
            self.room_code,
            "room_code",
            optional=True,
        )

        validate_code(
            self.bed_code,
            "bed_code",
        )


# =========================================================
# Mapping record
# =========================================================

@dataclass(frozen=True)
class LocationMapping:

    canonical: LocationIdentity
    mindray: LocationIdentity

    def __post_init__(self):

        if not isinstance(
            self.canonical,
            LocationIdentity,
        ):

            raise LocationMappingError(
                "Invalid canonical location"
            )

        if not isinstance(
            self.mindray,
            LocationIdentity,
        ):

            raise LocationMappingError(
                "Invalid Mindray location"
            )


# =========================================================
# Bidirectional location mapper
# =========================================================

class LocationMapper:

    def __init__(
        self,
        mappings: Iterable[LocationMapping],
    ):

        self._forward: Dict[
            LocationIdentity,
            LocationIdentity,
        ] = {}

        self._reverse: Dict[
            LocationIdentity,
            LocationIdentity,
        ] = {}

        for mapping in mappings:

            self._register(mapping)

    def _register(self, mapping):

        if not isinstance(
            mapping,
            LocationMapping,
        ):

            raise LocationMappingError(
                "Invalid location mapping record"
            )

        canonical = mapping.canonical
        mindray = mapping.mindray

        if canonical in self._forward:

            raise LocationMappingConflictError(
                "Duplicate canonical location mapping"
            )

        if mindray in self._reverse:

            raise LocationMappingConflictError(
                "Duplicate Mindray location mapping"
            )

        self._forward[canonical] = mindray
        self._reverse[mindray] = canonical

    def to_mindray(
        self,
        location: LocationIdentity,
    ) -> LocationIdentity:

        if not isinstance(
            location,
            LocationIdentity,
        ):

            raise LocationMappingError(
                "Invalid canonical location"
            )

        if location not in self._forward:

            raise LocationMappingNotFoundError(
                "No Mindray mapping for canonical location"
            )

        return self._forward[location]

    def to_canonical(
        self,
        location: LocationIdentity,
    ) -> LocationIdentity:

        if not isinstance(
            location,
            LocationIdentity,
        ):

            raise LocationMappingError(
                "Invalid Mindray location"
            )

        if location not in self._reverse:

            raise LocationMappingNotFoundError(
                "No canonical mapping for Mindray location"
            )

        return self._reverse[location]

    def __len__(self):

        return len(self._forward)