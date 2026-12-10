
import pytest

from app.mapping.waveform_registry import (
    WAVEFORM_DEFINITIONS,
    WAVEFORM_REGISTRY,
    WAVEFORM_METADATA_DEFINITIONS,
    WAVEFORM_METADATA_REGISTRY,
    REQUIRED_WAVEFORM_METADATA,
    WAVEFORM_SAMPLE_RATE_UNITS,
    WAVEFORM_MESSAGE_TYPE,
    resolve_waveform,
    resolve_waveform_metadata,
    is_bounded_waveform_service,
)

from app.mapping.waveform_containment import (
    resolve_waveform_containment,
)

from app.integration.obr_classifier import (
    SUPPORTED_RESULT_MESSAGE_TYPES,
    classify_obr_block,
    is_parameter_block,
)


# =========================================================
# Service definitions
# =========================================================

def test_bounded_waveform_service():

    assert is_bounded_waveform_service(
        "BOUNDED WAVEFORM",
        "",
    )

    assert is_bounded_waveform_service(
        "BOUNDED WAVEFORM",
        None,
    )

    assert classify_obr_block(
        "BOUNDED WAVEFORM",
        "",
    ) == "bounded_waveform"

    assert not is_parameter_block(
        "BOUNDED WAVEFORM",
        "",
    )


def test_continuous_waveform_not_bounded():

    assert not is_bounded_waveform_service(
        "100001",
        "99MNDRY",
    )


def test_wrong_waveform_service_system():

    assert not is_bounded_waveform_service(
        "BOUNDED WAVEFORM",
        "MDC",
    )


def test_waveform_not_standard_result_type():

    assert WAVEFORM_MESSAGE_TYPE not in (
        SUPPORTED_RESULT_MESSAGE_TYPES
    )


# =========================================================
# Waveform definitions
# =========================================================

def test_waveform_registry_size():

    assert len(WAVEFORM_REGISTRY) == 3


@pytest.mark.parametrize(
    "definition",
    WAVEFORM_DEFINITIONS,
)
def test_registered_waveforms(definition):

    result = resolve_waveform(

        definition.coding_system,

        definition.observation_code,

        definition.channel_path,

        definition.observation_text,
    )

    assert result == definition


def test_waveform_units():

    definitions = {

        d.field_name: d

        for d in WAVEFORM_DEFINITIONS
    }

    assert definitions[
        "ecg_lead_ii"
    ].unit_label == "mV"

    assert definitions[
        "spo2_pleth"
    ].unit_label == "1"

    assert definitions[
        "arterial_pressure"
    ].unit_label == "mmHg"


def test_wrong_waveform_source():

    assert resolve_waveform(

        "MDC",

        "131330",

        "1.3.1",
    ) is None


def test_wrong_waveform_coding_system():

    assert resolve_waveform(

        "99MNDRY",

        "131330",

        "1.7.6",
    ) is None


# =========================================================
# Metadata definitions
# =========================================================

def test_metadata_registry_size():

    assert len(
        WAVEFORM_METADATA_REGISTRY
    ) == 8


def test_required_metadata():

    assert REQUIRED_WAVEFORM_METADATA == {

        "sample_rate",

        "resolution",
    }


@pytest.mark.parametrize(
    "definition",
    WAVEFORM_METADATA_DEFINITIONS,
)
def test_registered_metadata(definition):

    for extension in (
        definition.accepted_extensions
    ):

        result = resolve_waveform_metadata(

            definition.coding_system,

            definition.observation_code,

            extension,

            definition.accepted_value_types[0],

            definition.observation_text,
        )

        assert result == definition


def test_sample_rate_unit_variants():

    assert (
        "MDC",
        "264608",
    ) in WAVEFORM_SAMPLE_RATE_UNITS

    assert (
        "MDC",
        "264640",
    ) in WAVEFORM_SAMPLE_RATE_UNITS


@pytest.mark.parametrize(
    "code,extension,role",
    [
        ("0", "1", "sample_rate"),
        ("68320", "1", "sample_rate"),
        ("67917", "2", "resolution"),
        ("2381", "2", "resolution"),
        ("68323", "3", "sample_range"),
        ("196660", "3", "invalid_marker"),
        ("196660", "4", "invalid_marker"),
        ("262196", "3", "invalid_marker"),
        ("262196", "4", "invalid_marker"),
    ],
)
def test_metadata_variants(
    code,
    extension,
    role,
):

    definition = resolve_waveform_metadata(

        "MDC",

        code,

        extension,

        "NM",
    )

    assert definition is not None

    assert definition.role == role


def test_wrong_metadata_extension():

    assert resolve_waveform_metadata(

        "MDC",

        "68320",

        "2",

        "NM",
    ) is None


def test_wrong_metadata_value_type():

    assert resolve_waveform_metadata(

        "MDC",

        "68320",

        "1",

        "ST",
    ) is None


# =========================================================
# Base waveform containment
# =========================================================

@pytest.mark.parametrize(
    "definition",
    WAVEFORM_DEFINITIONS,
)
def test_waveform_sample_containment(definition):

    sub_id = (

        f"{definition.channel_path}."

        f"{definition.observation_code}"
    )

    result = resolve_waveform_containment(

        sub_id,

        definition.coding_system,

        definition.observation_code,

        "NA",

        definition.observation_text,
    )

    assert result is not None

    assert result.role == "samples"

    assert result.waveform == definition

    assert result.waveform_path == sub_id

    assert result.metadata is None


def test_sample_rate_containment():

    result = resolve_waveform_containment(

        "1.1.1.150032.1",

        "MDC",

        "68320",

        "NM",
    )

    assert result is not None

    assert result.role == "sample_rate"

    assert result.waveform_path == (
        "1.1.1.150032"
    )

    assert result.waveform.field_name == (
        "arterial_pressure"
    )


def test_resolution_containment():

    result = resolve_waveform_containment(

        "1.7.6.131330.2",

        "MDC",

        "2381",

        "NM",
    )

    assert result is not None

    assert result.role == "resolution"

    assert result.waveform_path == (
        "1.7.6.131330"
    )

    assert result.waveform.field_name == (
        "ecg_lead_ii"
    )


def test_range_and_invalid_marker_same_extension():

    sample_range = resolve_waveform_containment(

        "1.1.1.150032.3",

        "MDC",

        "68323",

        "NM",
    )

    invalid_marker = resolve_waveform_containment(

        "1.1.1.150032.3",

        "MDC",

        "196660",

        "NM",
    )

    assert sample_range is not None

    assert invalid_marker is not None

    assert sample_range.role == "sample_range"

    assert invalid_marker.role == "invalid_marker"


# =========================================================
# ECG pacing metadata
# =========================================================

def test_ecg_pacing_offsets():

    result = resolve_waveform_containment(

        "1.7.6.131330.5",

        "MDC",

        "664069",

        "NA",
    )

    assert result is not None

    assert result.role == "pacing_offsets"


def test_pacing_offsets_not_pleth():

    assert resolve_waveform_containment(

        "1.3.1.150452.5",

        "MDC",

        "664069",

        "NA",
    ) is None


# =========================================================
# Separation and malformed containment
# =========================================================

@pytest.mark.parametrize(
    "path,code,value_type",
    [
        (None, "150032", "NA"),
        ("invalid", "150032", "NA"),
        ("1.3.1.150032", "150032", "NA"),
        ("1.1.1.150032", "150452", "NA"),
        ("1.1.1.150032", "150032", "NM"),
        ("1.1.1.150032.1", "150032", "NA"),
        ("1.1.1.150032.2", "68320", "NM"),
        ("1.1.1.150032.8", "68320", "NM"),
        ("1.1.1.150032.01", "68320", "NM"),
        ("1.1.1.150032.1.2", "68320", "NM"),
        ("1.1.1.999999.1", "68320", "NM"),
    ],
)
def test_invalid_waveform_containment(
    path,
    code,
    value_type,
):

    assert resolve_waveform_containment(

        path,

        "MDC",

        code,

        value_type,
    ) is None


def test_distinct_waveform_paths():

    ecg = resolve_waveform_containment(

        "1.7.6.131330.1",

        "MDC",

        "68320",

        "NM",
    )

    abp = resolve_waveform_containment(

        "1.1.1.150032.1",

        "MDC",

        "68320",

        "NM",
    )

    assert ecg is not None

    assert abp is not None

    assert ecg.waveform_path != abp.waveform_path


def test_registry_immutable():

    with pytest.raises(TypeError):

        WAVEFORM_REGISTRY[
            ("MDC", "TEST", "1.1.1")
        ] = None
