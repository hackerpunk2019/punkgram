"""Unit tests for modules.input_gate — no Telethon."""

from __future__ import annotations

import pytest

from modules.input_gate import (
    InputRejected,
    require_target,
    validate_target,
)


def test_validate_username():
    r = validate_target("@Team1914_official")
    assert r.ok
    assert r.value == "@Team1914_official"


def test_validate_username_without_at():
    r = validate_target("durov")
    assert r.ok
    assert r.value == "@durov"


def test_validate_tme_link():
    r = validate_target("https://t.me/telegram")
    assert r.ok


def test_validate_invite():
    r = validate_target("https://t.me/+ajiWiLtdpZswYjg1")
    assert r.ok


def test_validate_numeric_id():
    r = validate_target("-1001234567890")
    assert r.ok


def test_reject_empty():
    r = validate_target("")
    assert not r.ok
    assert r.error


def test_reject_external_url():
    r = validate_target("https://evil.example/phish")
    assert not r.ok


def test_reject_shell_chars():
    r = validate_target("@user; rm -rf /")
    assert not r.ok


def test_require_target_raises():
    with pytest.raises(InputRejected):
        require_target("")


def test_require_target_ok():
    assert require_target("@abcdefg") == "@abcdefg"


def test_dialog_title_allowed():
    r = validate_target("NoName057(16)")
    assert r.ok
