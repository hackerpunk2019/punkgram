"""Unit tests for investigation session store — no Telethon."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from modules import inv_session


@pytest.fixture()
def session_root(tmp_path, monkeypatch):
    root = tmp_path / "output" / "session"
    monkeypatch.setattr(inv_session, "SESSIONS_ROOT", root)
    monkeypatch.setattr(inv_session, "INDEX_PATH", root / "_index.json")
    monkeypatch.setattr(inv_session, "LEGACY_CASES_ROOT", tmp_path / "output" / "cases")
    # work inside tmp so cleanup sees tmp output/
    monkeypatch.chdir(tmp_path)
    (tmp_path / "output").mkdir(parents=True, exist_ok=True)
    yield root


def test_create_and_activate(session_root):
    meta = inv_session.create_session("Operazione Z", target="@chan", activate=True)
    assert meta["id"]
    assert (session_root / meta["id"] / "session.json").exists()
    assert (session_root / meta["id"] / "catalog.json").exists()
    active = inv_session.get_active()
    assert active is not None
    assert active["id"] == meta["id"]
    assert active["name"] == "Operazione Z"


def test_save_report_cataloged(session_root):
    inv_session.create_session("Case A", activate=True)
    path = inv_session.save_report(
        {"ok": True}, "profile", slug="durov", target="@durov", title="Profile"
    )
    assert path.exists()
    assert "reports" in str(path)
    cat = inv_session.read_catalog(inv_session.get_active_id())
    assert len(cat["reports"]) == 1
    assert cat["reports"][0]["kind"] == "profile"


def test_close_active(session_root):
    inv_session.create_session("Tmp", activate=True)
    prev = inv_session.close_active()
    assert prev
    assert inv_session.get_active() is None


def test_migrate_legacy_cases(session_root, tmp_path):
    legacy = tmp_path / "output" / "cases"
    case = legacy / "target_demo_20260101_120000"
    case.mkdir(parents=True)
    (case / "manifest.json").write_text(
        json.dumps({"target": "@demo", "kind": "target", "created_at": "2026-01-01T12:00:00Z"}),
        encoding="utf-8",
    )
    (case / "01_profile.json").write_text("{}", encoding="utf-8")
    moved = inv_session.migrate_legacy_cases()
    assert "target_demo_20260101_120000" in moved
    dest = session_root / "target_demo_20260101_120000"
    assert dest.exists()
    assert (dest / "session.json").exists()
    assert (dest / "catalog.json").exists()
    ids = {s["id"] for s in inv_session.list_sessions()}
    assert "target_demo_20260101_120000" in ids


def test_cleanup_orphans(session_root, tmp_path):
    out = tmp_path / "output"
    junk = out / "people_hunt_orphan.json"
    junk.write_text("{}", encoding="utf-8")
    (out / "fingerprint_x.json").write_text("{}", encoding="utf-8")
    legacy_media = out / "media"
    legacy_media.mkdir(exist_ok=True)
    (legacy_media / "shot.jpg").write_bytes(b"fake")
    preview = inv_session.cleanup_orphans(dry_run=True)
    assert any("people_hunt_orphan" in p for p in preview["orphans_found"])
    result = inv_session.cleanup_orphans(dry_run=False)
    assert not junk.exists()
    # Legacy output/media is migrated into a session then removed
    assert not legacy_media.exists()
    mig = result.get("migrated_artifacts") or {}
    assert mig.get("session_id")
    assert (session_root / mig["session_id"] / "media" / "shot.jpg").exists()
    assert (out / "session").exists() or session_root.exists()


def test_artifact_dir_under_session(session_root):
    inv_session.create_session("Artifacts", activate=True)
    media = inv_session.artifact_dir("media")
    photos = inv_session.artifact_dir("photos")
    assert str(session_root) in str(media)
    assert media.name == "media"
    assert photos.name == "photos"
    assert media.is_dir() and photos.is_dir()


def test_maybe_save_json_never_writes_loose_output(session_root, monkeypatch):
    """Runner default_out like output/profile_x.json must land under session/."""
    import ui
    import utils

    inv_session.close_active()
    written: list[str] = []

    def _spy(data, path):
        written.append(str(path))
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text("{}", encoding="utf-8")

    monkeypatch.setattr(ui, "prompt_yes_no", lambda *a, **k: True)
    monkeypatch.setattr(ui, "rule", lambda *a, **k: None)
    monkeypatch.setattr(ui, "tip", lambda *a, **k: None)
    monkeypatch.setattr(ui, "ok", lambda *a, **k: None)
    monkeypatch.setattr(ui, "blank", lambda *a, **k: None)
    monkeypatch.setattr(utils, "save_json", _spy)

    assert ui.maybe_save_json({"a": 1}, "output/profile_demo.json", force_save=True)
    assert written
    assert "output/session" in written[0].replace("\\", "/")
    assert not Path("output/profile_demo.json").exists()


def test_new_investigation_dir_uses_active(session_root):
    inv_session.create_session("Live", activate=True)
    run = inv_session.new_investigation_dir("@Team1914", kind="target")
    assert run.exists()
    assert "runs" in str(run)
    cat = inv_session.read_catalog(inv_session.get_active_id())
    assert any(r.get("kind") == "run_begin" for r in cat["reports"])


def test_delete_all_sessions(session_root):
    a = inv_session.create_session("A", activate=True)
    b = inv_session.create_session("B", activate=True)
    assert (session_root / a["id"]).exists()
    assert (session_root / b["id"]).exists()
    result = inv_session.delete_all_sessions()
    assert result["count"] >= 2
    assert inv_session.get_active() is None
    assert inv_session.list_sessions() == []
    assert not (session_root / a["id"]).exists()


def test_propose_does_not_consume_seq(session_root):
    inv_session.create_session("Seq", activate=True)
    p1 = inv_session.propose_report_path("profile", slug="a")
    p2 = inv_session.propose_report_path("profile", slug="b")
    assert p1.name.startswith("001_")
    assert p2.name.startswith("001_")
    cat = inv_session.read_catalog(inv_session.get_active_id())
    assert cat.get("next_seq") in (None, 0, 1) or len(cat.get("reports") or []) == 0


def test_allocate_advances_seq(session_root):
    inv_session.create_session("Alloc", activate=True)
    a = inv_session.allocate_report_path("profile", slug="one")
    b = inv_session.allocate_report_path("profile", slug="two")
    assert a.name.startswith("001_")
    assert b.name.startswith("002_")
    inv_session.save_report({"x": 1}, "profile", slug="three")
    cat = inv_session.read_catalog(inv_session.get_active_id())
    seqs = [r["seq"] for r in cat["reports"]]
    assert 3 in seqs
    assert cat["next_seq"] >= 4


def test_export_session_zip(session_root, tmp_path):
    meta = inv_session.create_session("ZipMe", activate=True)
    inv_session.save_report({"ok": True}, "profile", slug="durov")
    zpath = inv_session.export_session_zip(meta["id"], dest=tmp_path / "out.zip")
    assert zpath.exists()
    assert zpath.stat().st_size > 0
    import zipfile

    with zipfile.ZipFile(zpath) as zf:
        names = zf.namelist()
    assert any("catalog.json" in n for n in names)
    assert any("session.json" in n for n in names)
