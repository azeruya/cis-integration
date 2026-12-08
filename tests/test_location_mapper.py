from dataclasses import FrozenInstanceError, replace

import pytest

from app.mapping.location_mapper import (
    LocationIdentity,
    LocationMapping,
    LocationMapper,
    LocationMappingError,
    LocationMappingNotFoundError,
    LocationMappingConflictError,
)


# =========================================================
# Fixtures
# =========================================================

@pytest.fixture
def canonical():

    return LocationIdentity(
        facility_code="1371010",
        department_code="ICU",
        room_code="24",
        bed_code="340",
    )


@pytest.fixture
def mindray():

    return LocationIdentity(
        facility_code="HOSPITAL01",
        department_code="ICU",
        room_code="TULIP2",
        bed_code="BED787",
    )


@pytest.fixture
def mapper(canonical, mindray):

    return LocationMapper([
        LocationMapping(
            canonical=canonical,
            mindray=mindray,
        ),
    ])


# =========================================================
# A. Basic bidirectional mapping
# =========================================================

def test_outbound_location_mapping(
    mapper,
    canonical,
    mindray,
):

    assert mapper.to_mindray(
        canonical
    ) == mindray


def test_inbound_location_mapping(
    mapper,
    canonical,
    mindray,
):

    assert mapper.to_canonical(
        mindray
    ) == canonical


def test_bidirectional_round_trip(
    mapper,
    canonical,
):

    translated = mapper.to_mindray(
        canonical
    )

    restored = mapper.to_canonical(
        translated
    )

    assert restored == canonical


def test_mapping_count(mapper):

    assert len(mapper) == 1


def test_empty_mapper():

    mapper = LocationMapper([])

    assert len(mapper) == 0


def test_explicit_identity_mapping(canonical):

    mapper = LocationMapper([
        LocationMapping(
            canonical=canonical,
            mindray=canonical,
        ),
    ])

    assert mapper.to_mindray(
        canonical
    ) == canonical

    assert mapper.to_canonical(
        canonical
    ) == canonical


# =========================================================
# B. Missing mappings
# =========================================================

@pytest.mark.parametrize(
    "field,value",
    [
        ("facility_code", "OTHER-HOSPITAL"),
        ("department_code", "WARD"),
        ("room_code", "99"),
        ("bed_code", "999"),
        ("room_code", None),
    ],
)
def test_unknown_canonical_location_rejected(
    mapper,
    canonical,
    field,
    value,
):

    unknown = replace(
        canonical,
        **{field: value},
    )

    with pytest.raises(
        LocationMappingNotFoundError
    ):

        mapper.to_mindray(unknown)


@pytest.mark.parametrize(
    "field,value",
    [
        ("facility_code", "OTHER-HOSPITAL"),
        ("department_code", "WARD"),
        ("room_code", "OTHER-ROOM"),
        ("bed_code", "OTHER-BED"),
        ("room_code", None),
    ],
)
def test_unknown_mindray_location_rejected(
    mapper,
    mindray,
    field,
    value,
):

    unknown = replace(
        mindray,
        **{field: value},
    )

    with pytest.raises(
        LocationMappingNotFoundError
    ):

        mapper.to_canonical(unknown)


# =========================================================
# C. Ambiguous and duplicate mappings
# =========================================================

def test_duplicate_canonical_mapping_rejected(
    canonical,
    mindray,
):

    second_mindray = replace(
        mindray,
        bed_code="BED788",
    )

    with pytest.raises(
        LocationMappingConflictError,
        match="Duplicate canonical",
    ):

        LocationMapper([
            LocationMapping(
                canonical,
                mindray,
            ),
            LocationMapping(
                canonical,
                second_mindray,
            ),
        ])


def test_duplicate_mindray_mapping_rejected(
    canonical,
    mindray,
):

    second_canonical = replace(
        canonical,
        bed_code="341",
    )

    with pytest.raises(
        LocationMappingConflictError,
        match="Duplicate Mindray",
    ):

        LocationMapper([
            LocationMapping(
                canonical,
                mindray,
            ),
            LocationMapping(
                second_canonical,
                mindray,
            ),
        ])


def test_identical_duplicate_mapping_rejected(
    canonical,
    mindray,
):

    mapping = LocationMapping(
        canonical,
        mindray,
    )

    with pytest.raises(
        LocationMappingConflictError
    ):

        LocationMapper([
            mapping,
            mapping,
        ])


# =========================================================
# D. Location identity validation
# =========================================================

@pytest.mark.parametrize(
    "field",
    [
        "facility_code",
        "department_code",
        "bed_code",
    ],
)
@pytest.mark.parametrize(
    "value",
    [
        None,
        "",
        "   ",
        " ICU ",
        123,
        True,
        "Invalid\nCode",
        "Invalid\x00Code",
    ],
)
def test_invalid_required_location_code(
    canonical,
    field,
    value,
):

    with pytest.raises(
        LocationMappingError
    ):

        replace(
            canonical,
            **{field: value},
        )


@pytest.mark.parametrize(
    "value",
    [
        "",
        "   ",
        " ROOM ",
        123,
        "Invalid\nRoom",
    ],
)
def test_invalid_optional_room_code(
    canonical,
    value,
):

    with pytest.raises(
        LocationMappingError
    ):

        replace(
            canonical,
            room_code=value,
        )


def test_mapping_without_room_code(
    canonical,
    mindray,
):

    canonical = replace(
        canonical,
        room_code=None,
    )

    mindray = replace(
        mindray,
        room_code=None,
    )

    mapper = LocationMapper([
        LocationMapping(
            canonical,
            mindray,
        ),
    ])

    assert mapper.to_mindray(
        canonical
    ) == mindray

    assert mapper.to_canonical(
        mindray
    ) == canonical


# =========================================================
# E. Facility scope and exact matching
# =========================================================

def test_same_bed_code_in_different_facilities(
    canonical,
    mindray,
):

    second_canonical = replace(
        canonical,
        facility_code="OTHER-FACILITY",
    )

    second_mindray = replace(
        mindray,
        facility_code="OTHER-GATEWAY-FACILITY",
    )

    mapper = LocationMapper([
        LocationMapping(
            canonical,
            mindray,
        ),
        LocationMapping(
            second_canonical,
            second_mindray,
        ),
    ])

    assert len(mapper) == 2

    assert mapper.to_mindray(
        canonical
    ) == mindray

    assert mapper.to_mindray(
        second_canonical
    ) == second_mindray


def test_same_bed_code_in_different_rooms(
    canonical,
    mindray,
):

    second_canonical = replace(
        canonical,
        room_code="25",
    )

    second_mindray = replace(
        mindray,
        room_code="TULIP3",
    )

    mapper = LocationMapper([
        LocationMapping(
            canonical,
            mindray,
        ),
        LocationMapping(
            second_canonical,
            second_mindray,
        ),
    ])

    assert mapper.to_mindray(
        second_canonical
    ) == second_mindray


def test_matching_is_case_sensitive(
    mapper,
    canonical,
):

    lower_case = replace(
        canonical,
        department_code="icu",
    )

    with pytest.raises(
        LocationMappingNotFoundError
    ):

        mapper.to_mindray(lower_case)


# =========================================================
# F. Immutability and invalid objects
# =========================================================

def test_location_identity_is_immutable(
    canonical,
):

    with pytest.raises(
        FrozenInstanceError
    ):

        canonical.bed_code = "999"


def test_location_mapping_is_immutable(
    canonical,
    mindray,
):

    mapping = LocationMapping(
        canonical,
        mindray,
    )

    with pytest.raises(
        FrozenInstanceError
    ):

        mapping.canonical = mindray


@pytest.mark.parametrize(
    "value",
    [None, {}, "INVALID"],
)
def test_invalid_mapping_record(value):

    with pytest.raises(
        LocationMappingError
    ):

        LocationMapper([value])


def test_invalid_canonical_mapping_object(
    mindray,
):

    with pytest.raises(
        LocationMappingError
    ):

        LocationMapping(
            canonical="INVALID",
            mindray=mindray,
        )


def test_invalid_mindray_mapping_object(
    canonical,
):

    with pytest.raises(
        LocationMappingError
    ):

        LocationMapping(
            canonical=canonical,
            mindray="INVALID",
        )


@pytest.mark.parametrize(
    "method",
    ["to_mindray", "to_canonical"],
)
def test_invalid_lookup_object(
    mapper,
    method,
):

    with pytest.raises(
        LocationMappingError
    ):

        getattr(mapper, method)({})