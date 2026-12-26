"""Bounded reconnection timing, independent from Cloud credentials and IO.

Existing Cloud accepts at most five device challenges per rolling minute.
The first retry must not create a handshake flood after a short connection.
"""

from __future__ import annotations

import math

MIN_RETRY_SECONDS = 15.0
# A session that already lasted longer than the minimum spacing only needs a
# short pause: routine session refreshes must not look like an offline device.
REFRESH_SECONDS = 0.5
MAX_RETRY_SECONDS = 120.0
MAX_JITTER_SECONDS = 2.0


def reconnect_delay_seconds(
    failures: int, jitter_fraction: float = 0.0, session_seconds: float = 0.0
) -> float:
    """Time until another connection attempt, including after a clean close.

    failures=0 is a clean closure. Attempts still start at least fifteen
    seconds apart, so the time the closed session lasted counts toward the wait.
    Non-negative consecutive failures increase delay, capped at two minutes.
    Jitter fraction must be supplied by the runtime's random source.
    This function never handles a key, socket, grant, or process.
    """
    if type(failures) is not int or failures < 0:
        raise ValueError("Invalid reconnect failure count")
    if (
        type(jitter_fraction) not in (float, int)
        or not math.isfinite(jitter_fraction)
        or not 0 <= jitter_fraction <= 1
    ):
        raise ValueError("Invalid reconnect jitter")
    if (
        type(session_seconds) not in (float, int)
        or not math.isfinite(session_seconds)
        or session_seconds < 0
    ):
        raise ValueError("Invalid session duration")
    multiplier = (1, 2, 4, 8)[min(failures, 3)]
    base = min(MAX_RETRY_SECONDS, MIN_RETRY_SECONDS * multiplier)
    if failures == 0:
        base = max(REFRESH_SECONDS, base - float(session_seconds))
    return base + MAX_JITTER_SECONDS * float(jitter_fraction)
