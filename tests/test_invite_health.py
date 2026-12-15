"""Invite health normalization — no Telethon network."""

from __future__ import annotations

from modules.people_hunt.engine import normalize_invite_health


def test_normalize_invite_health_map():
    assert normalize_invite_health("preview") == "valid"
    assert normalize_invite_health("peek") == "valid"
    assert normalize_invite_health("already_member") == "already_member"
    assert normalize_invite_health("expired") == "expired"
    assert normalize_invite_health("invalid") == "invalid"
    assert normalize_invite_health(None) == "unknown"
