"""Reconnect cadence is bounded independently of device signing."""

import math

import pytest

from kicad_mcp.cloud_reconnect_policy import reconnect_delay_seconds


@pytest.mark.parametrize(
    ("failures", "expected"),
    [(0, 15.0), (1, 30.0), (2, 60.0), (3, 120.0), (4, 120.0), (10**5, 120.0)],
)
def test_retries_respect_enrolled_device_rate_limit(failures: int, expected: float) -> None:
    assert reconnect_delay_seconds(failures) == expected


def test_jitter_is_bounded_and_never_removes_minimum_spacing() -> None:
    assert reconnect_delay_seconds(0, 0.5) == 16.0
    assert reconnect_delay_seconds(0, 1.0) == 17.0
    assert reconnect_delay_seconds(200, 1.0) == 122.0


@pytest.mark.parametrize("invalid", [-1, True, 1.0, "1", None])
def test_invalid_failure_counts_are_denied(invalid: object) -> None:
    with pytest.raises(ValueError):
        reconnect_delay_seconds(invalid)  # type: ignore[arg-type]


@pytest.mark.parametrize("invalid", [-0.01, 1.01, math.nan, math.inf, -math.inf, True, "0.5"])
def test_invalid_jitter_is_denied(invalid: object) -> None:
    with pytest.raises(ValueError):
        reconnect_delay_seconds(0, invalid)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("session_seconds", "expected"), [(0.0, 15.0), (5.0, 10.0), (15.0, 0.5), (280.0, 0.5)]
)
def test_routine_session_refresh_does_not_leave_the_device_offline(
    session_seconds: float, expected: float
) -> None:
    # Attempts stay at least fifteen seconds apart, counted from the last start.
    assert reconnect_delay_seconds(0, 0.0, session_seconds) == expected


def test_a_long_session_does_not_shorten_the_wait_after_a_failure() -> None:
    assert reconnect_delay_seconds(1, 0.0, 280.0) == 30.0


@pytest.mark.parametrize("invalid", [-1.0, math.nan, math.inf, True, "5"])
def test_invalid_session_durations_are_denied(invalid: object) -> None:
    with pytest.raises(ValueError):
        reconnect_delay_seconds(0, 0.0, invalid)  # type: ignore[arg-type]
