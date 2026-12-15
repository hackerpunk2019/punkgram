"""Relevance filter — expanded lexicon + relaxed query match."""

from __future__ import annotations

from modules.cybercrime import is_relevant_hit


def test_ransomware_brand_and_relaxed_query():
    assert is_relevant_hit(
        {"title": "LockBit 3.0 Official", "username": "lockbitupdates"},
        "ransomware",
        query="lockbit",
    )
    assert is_relevant_hit(
        {"title": "Akira Leak Blog", "username": "akiraleaks"},
        "ransomware",
        query="akira ransomware",
    )
    # noise still blocked
    assert not is_relevant_hit(
        {"title": "Ransomware Protection Tips", "username": "backup_tips"},
        "ransomware",
        query="ransomware",
    )


def test_stealers_relaxed_and_noise():
    assert is_relevant_hit(
        {"title": "Lumma Logs Market", "username": "lummalogs"},
        "stealers",
        query="lumma stealer",
    )
    assert is_relevant_hit(
        {"title": "Fresh Stealer Logs Dump", "username": "logsdump24"},
        "stealers",
        query="stealer logs",
    )
    assert not is_relevant_hit(
        {"title": "TryHackMe Stealer Lab", "username": "thm"},
        "stealers",
        query="stealer",
    )


def test_carding_and_documents():
    assert is_relevant_hit(
        {"title": "CC Dump Shop", "username": "ccdump"},
        "carding",
        query="cvv shop",
    )
    assert is_relevant_hit(
        {"title": "EU Passport PSD Templates", "username": "passpsd"},
        "documents",
        query="fake passport",
    )
    assert not is_relevant_hit(
        {"title": "World News Daily", "username": "worldnews"},
        "carding",
        query="carding",
    )
