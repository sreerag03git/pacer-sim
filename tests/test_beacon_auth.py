"""Validate the Beacon frame authentication (engine/beacon_auth.py).

Covers the HMAC construction against the RFC 4231 HMAC-SHA256 known-answer vector
(the RFC 2104 construction with SHA-256), then the replay/forgery rejections the
hardware card claims.
"""
import hashlib
import hmac

from engine.beacon_auth import _canonical, frame_tag, verify

KEY = b"k" * 16


def test_rfc4231_hmac_sha256_known_answer():
    # RFC 4231 Test Case 2 -- the canonical HMAC-SHA256 KAT (RFC 2104 construction).
    key, data = b"Jefe", b"what do ya want for nothing?"
    expected = "5bdcc146bf60754e6a042426089575c75a003f089d2739839dec58b964ec3843"
    assert hmac.new(key, data, hashlib.sha256).hexdigest() == expected


def test_frame_tag_is_hmac_sha256_over_canonical():
    tag = frame_tag(KEY, b"hint", 7, 1000)
    assert tag == hmac.new(KEY, _canonical(b"hint", 7, 1000), hashlib.sha256).digest()
    assert len(tag) == 32


def test_accepts_fresh_valid_frame():
    tag = frame_tag(KEY, b"hint", 8, 1000)
    assert verify(KEY, b"hint", 8, 1000, tag, last_counter=7, now_window=1000)


def test_rejects_replayed_or_stale_counter():
    tag = frame_tag(KEY, b"hint", 8, 1000)
    assert not verify(KEY, b"hint", 8, 1000, tag, last_counter=8, now_window=1000)   # replay
    assert not verify(KEY, b"hint", 8, 1000, tag, last_counter=9, now_window=1000)   # stale


def test_rejects_out_of_window():
    tag = frame_tag(KEY, b"hint", 8, 1000)
    assert not verify(KEY, b"hint", 8, 1000, tag, last_counter=7, now_window=1005)


def test_rejects_forged_or_tampered_frame():
    tag = frame_tag(KEY, b"hint", 8, 1000)
    assert not verify(b"x" * 16, b"hint", 8, 1000, tag, last_counter=7, now_window=1000)  # wrong key
    assert not verify(KEY, b"HINT", 8, 1000, tag, last_counter=7, now_window=1000)        # tampered payload
