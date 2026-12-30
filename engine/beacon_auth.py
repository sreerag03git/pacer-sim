"""Reference frame authentication for the per-transformer Beacon radio.

PACER itself is communication-free; the Beacon is the optional add-on -- a
per-transformer node that broadcasts a fuse-awareness hint. On the shared
865-867 MHz ISM band a frame must not be forgeable or replayable, so this is the
reference construction the hardware signs with: HMAC-SHA256 (RFC 2104 /
FIPS 198-1) over a canonical {payload, rolling counter, time window}, with the
receiver rejecting a stale counter or an out-of-window timestamp.

Pure stdlib; deliberately NOT imported by the Monte-Carlo engine (the sim models
feeder physics, not the radio link) -- it exists so the security claim on the
hardware card is concrete and test-covered (tests/test_beacon_auth.py, including
the RFC 4231 HMAC-SHA256 known-answer vector).
"""
from __future__ import annotations

import hashlib
import hmac

WINDOW_SECONDS = 300  # 5-minute time window, per the hardware card


def _canonical(payload: bytes, counter: int, window: int) -> bytes:
    # length-prefixed so {payload, counter, window} cannot be re-split ambiguously
    return b"PACERB1|%d|%d|%d|%s" % (len(payload), counter, window, payload)


def frame_tag(key: bytes, payload: bytes, counter: int, window: int) -> bytes:
    """HMAC-SHA256 tag over {payload, rolling counter, time window}."""
    return hmac.new(key, _canonical(payload, counter, window), hashlib.sha256).digest()


def verify(key: bytes, payload: bytes, counter: int, window: int, tag: bytes,
           last_counter: int, now_window: int, window_tol: int = 1) -> bool:
    """True iff the tag authenticates AND the counter advances past last_counter
    AND the window is within +/- window_tol of now_window. Constant-time compare,
    so a captured frame cannot be replayed and a forged tag cannot be guessed."""
    if not hmac.compare_digest(tag, frame_tag(key, payload, counter, window)):
        return False
    if counter <= last_counter:
        return False  # replay / stale rolling counter
    if abs(window - now_window) > window_tol:
        return False  # out-of-window timestamp
    return True
