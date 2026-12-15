"""Unit tests for slug helper and cybercrime pack catalog."""

from __future__ import annotations

from cli.slug import safe_target_slug
from modules.cybercrime import KEYWORD_PACKS, pack_names
from modules.report_guide import confidence_of


def test_safe_target_slug_username():
    assert safe_target_slug("@FooBar") == "FooBar"


def test_safe_target_slug_invite():
    slug = safe_target_slug("https://t.me/+abcDEF123")
    assert "abcDEF123" in slug or "+abcDEF123" in slug
    assert "/" not in slug


def test_safe_target_slug_strips_junk():
    slug = safe_target_slug("NoName057(16)🇮🇹")
    assert " " not in slug
    assert len(slug) <= 80


def test_pack_names_nonempty():
    names = pack_names()
    assert "fraud" in names
    assert "ransomware" in names
    assert "hacktivism" in names
    # CSAM packs must never appear
    lowered = {n.lower() for n in names}
    assert "csam" not in lowered
    assert "child" not in lowered


def test_keyword_packs_have_queries():
    for name in ("fraud", "ransomware", "stealers"):
        assert name in KEYWORD_PACKS
        assert len(KEYWORD_PACKS[name]) >= 1


def test_confidence_high_admin():
    assert confidence_of({"role": "admin", "sources": []}) == "high"


def test_confidence_high_confirmed():
    assert confidence_of({"role": "user", "membership": "confirmed", "sources": []}) == "high"


def test_confidence_medium_mention():
    assert (
        confidence_of({"role": "user", "sources": ["mention:@"], "membership": None})
        == "medium"
    )


def test_confidence_low_contacts_only():
    assert (
        confidence_of({"role": "user", "sources": ["contacts_search:foo"], "membership": None})
        == "low"
    )
