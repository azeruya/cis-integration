
import pytest

from app.integration.obr_classifier import (
    classify_obr_block,
    is_parameter_block,
    PARAMETER_SERVICE_IDENTIFIERS,
)


@pytest.mark.parametrize(
    "identifier,coding_system,expected",
    [
        (
            "182777000",
            "SCT",
            "continuous_parameters",
        ),
        (
            "463890002",
            "SCT",
            "spot_parameters",
        ),
        (
            "100001",
            "99MNDRY",
            "continuous_waveform",
        ),
        (
            "BOUNDED WAVEFORM",
            "",
            "bounded_waveform",
        ),
        (
            "BOUNDED WAVEFORM",
            None,
            "bounded_waveform",
        ),
        (
            "196616",
            "MDC",
            "alert",
        ),
        (
            "100000",
            "99MNDRY",
            "pump_event",
        ),
    ],
)
def test_recognized_obr_blocks(
    identifier,
    coding_system,
    expected,
):

    assert classify_obr_block(
        identifier,
        coding_system,
    ) == expected


@pytest.mark.parametrize(
    "identifier,coding_system",
    [
        ("UNKNOWN", "MDC"),
        ("182777000", "MDC"),
        ("182777000", None),
        ("463890002", "99MNDRY"),
        ("100001", "SCT"),
        ("100000", "MDC"),
        ("196616", "SCT"),
        ("BOUNDED WAVEFORM", "99MNDRY"),
        ("182777000", "sct"),
        ("182777000 ", "SCT"),
        ("", ""),
        (None, None),
        (182777000, "SCT"),
        ("182777000", 123),
    ],
)
def test_unrecognized_obr_blocks(
    identifier,
    coding_system,
):

    assert classify_obr_block(
        identifier,
        coding_system,
    ) == "unknown"


@pytest.mark.parametrize(
    "identifier,coding_system,expected",
    [
        ("182777000", "SCT", True),
        ("463890002", "SCT", True),
        ("100001", "99MNDRY", False),
        ("BOUNDED WAVEFORM", None, False),
        ("196616", "MDC", False),
        ("100000", "99MNDRY", False),
        ("UNKNOWN", "MDC", False),
        ("182777000", "MDC", False),
    ],
)
def test_parameter_block_eligibility(
    identifier,
    coding_system,
    expected,
):

    assert is_parameter_block(
        identifier,
        coding_system,
    ) is expected


def test_parameter_service_identifiers():

    assert set(PARAMETER_SERVICE_IDENTIFIERS) == {
        ("182777000", "SCT"),
        ("463890002", "SCT"),
    }
