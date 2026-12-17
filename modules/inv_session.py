"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Investigation session store under relative ``output/session/``.

Each session is a cataloged workspace: every report is numbered and indexed
in ``catalog.json``. Active session is tracked in ``_index.json``.
"""
from __future__ import annotations

import json
import re
import shutil
import zipfile
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path
from typing import Any, Iterator

try:
    import fcntl
except ImportError:  # pragma: no cover — non-POSIX
    fcntl = None  # type: ignore

SESSIONS_ROOT = Path("output/session")
INDEX_PATH = SESSIONS_ROOT / "_index.json"
LEGACY_CASES_ROOT = Path("output/cases")

# Subfolders created inside every session / investigation run
SESSION_LAYOUT = (
    "reports",
    "media",
    "photos",
    "stories",
    "files",
    "pivot",
    "graphs",
    "exports",
)

# Legacy top-level dirs (pre-session) — migrated then deleted
_LEGACY_ARTIFACT_DIRS = ("media", "photos", "stories", "pivot", "cases", "osint_chain")

# Top-level output paths that are managed / kept (not orphan junk)
# Recovered intel lives ONLY under output/session/ — no parallel media/photos/pivot trees.
_KEEP_OUTPUT_NAMES = frozenset(
    {
        "session",
        "web_jobs",  # web UI job queue (not OSINT artifacts)
        "telegram_osint.db",
    }
)

# Loose file prefixes/suffixes in output/ treated as unmanaged leftovers
_ORPHAN_FILE_PREFIXES = (
    "cybercrime_",
    "fingerprint_",
    "people_hunt_",
    "invite_peek_",
    "watch_hunt_",
    "messages_",
    "demo_",
    "_layout_test_",
    "qa_",
)


def _utc_now() -> str:
    return datetime.utcnow().strftime("%Y-%m-%dT%H:%M:%SZ")


def _stamp() -> str:
    return datetime.utcnow().strftime("%Y%m%d_%H%M%S")


def _slug(text: str, max_len: int = 48) -> str:
    s = re.sub(r"^https?://", "", (text or "").strip(), flags=re.I)
    s = s.lstrip("@").replace("t.me/", "").replace("+", "inv_")
    s = re.sub(r"[^A-Za-z0-9._+-]+", "_", s).strip("_")
    return (s[:max_len] or "session").lower()


def ensure_root() -> Path:
    SESSIONS_ROOT.mkdir(parents=True, exist_ok=True)
    if not INDEX_PATH.exists():
        INDEX_PATH.write_text(
            json.dumps({"version": 1, "active_id": None, "sessions": []}, indent=2)
            + "\n",
            encoding="utf-8",
        )
    return SESSIONS_ROOT


def ensure_layout(root: Path | str) -> Path:
    """Create the standard session subfolders under ``root``."""
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    for sub in SESSION_LAYOUT:
        (root / sub).mkdir(parents=True, exist_ok=True)
    return root


def workspace_root(*, create_session: bool = True) -> Path:
    """Active investigation run dir if a case is open, else active session root.

    All recovered media/text/files must land under this tree (never ``output/media`` etc.).
    """
    try:
        import ui as _ui

        ctx = getattr(_ui, "_case_ctx", None) or {}
        case_dir = str(ctx.get("case_dir") or "").strip()
        if ctx.get("active") and case_dir:
            return ensure_layout(case_dir)
    except Exception:
        pass

    if create_session:
        meta = ensure_active_session(name="adhoc", kind="adhoc")
        return ensure_layout(_session_dir(meta["id"]))

    sid = get_active_id()
    if not sid:
        raise RuntimeError("no active investigation session")
    return ensure_layout(_session_dir(sid))


def artifact_dir(kind: str = "media", *, create: bool = True) -> Path:
    """Resolve ``session|run / <kind>/`` for downloads (media, photos, stories, …)."""
    key = (kind or "media").strip().strip("/").lower() or "media"
    if key not in SESSION_LAYOUT and key not in {"media", "photos", "stories", "files", "pivot", "graphs", "exports", "reports"}:
        key = "files"
    root = workspace_root(create_session=True)
    path = root / key
    if create:
        path.mkdir(parents=True, exist_ok=True)
    return path


def _read_index() -> dict:
    ensure_root()
    try:
        return json.loads(INDEX_PATH.read_text(encoding="utf-8"))
    except Exception:
        return {"version": 1, "active_id": None, "sessions": []}


def _write_index(data: dict) -> None:
    SESSIONS_ROOT.mkdir(parents=True, exist_ok=True)
    INDEX_PATH.write_text(
        json.dumps(data, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )


def _session_dir(session_id: str) -> Path:
    return SESSIONS_ROOT / session_id


def _meta_path(session_id: str) -> Path:
    return _session_dir(session_id) / "session.json"


def _catalog_path(session_id: str) -> Path:
    return _session_dir(session_id) / "catalog.json"


def read_session_meta(session_id: str) -> dict | None:
    p = _meta_path(session_id)
    if not p.exists():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return None


def read_catalog(session_id: str) -> dict:
    p = _catalog_path(session_id)
    if not p.exists():
        return {"session_id": session_id, "reports": [], "updated_at": None}
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except Exception:
        return {"session_id": session_id, "reports": [], "updated_at": None}


def _write_catalog(session_id: str, catalog: dict) -> None:
    catalog["session_id"] = session_id
    catalog["updated_at"] = _utc_now()
    _catalog_path(session_id).write_text(
        json.dumps(catalog, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )


def list_sessions(limit: int = 50) -> list[dict]:
    idx = _read_index()
    active = idx.get("active_id")
    rows: list[dict] = []
    for entry in idx.get("sessions") or []:
        sid = entry.get("id")
        if not sid:
            continue
        meta = read_session_meta(sid) or {}
        cat = read_catalog(sid)
        rows.append(
            {
                "id": sid,
                "name": meta.get("name") or entry.get("name") or sid,
                "label": meta.get("label") or entry.get("label") or "",
                "target": meta.get("target") or entry.get("target") or "",
                "created_at": meta.get("created_at") or entry.get("created_at"),
                "updated_at": meta.get("updated_at") or cat.get("updated_at"),
                "reports": len(cat.get("reports") or []),
                "active": sid == active,
                "path": str(_session_dir(sid)),
            }
        )
    rows.sort(key=lambda r: r.get("updated_at") or r.get("created_at") or "", reverse=True)
    return rows[:limit]


def get_active_id() -> str | None:
    return _read_index().get("active_id")


def get_active() -> dict | None:
    sid = get_active_id()
    if not sid:
        return None
    meta = read_session_meta(sid)
    if not meta:
        return None
    cat = read_catalog(sid)
    reports = cat.get("reports") or []
    meta["id"] = sid
    meta["path"] = str(_session_dir(sid))
    meta["active"] = True
    meta["reports"] = len(reports)
    meta["next_seq"] = int(cat.get("next_seq") or (len(reports) + 1))
    meta["last_report"] = reports[-1] if reports else None
    meta["updated_at"] = meta.get("updated_at") or cat.get("updated_at")
    return meta


def set_active(session_id: str) -> dict:
    if not _meta_path(session_id).exists():
        raise FileNotFoundError(f"session not found: {session_id}")
    idx = _read_index()
    idx["active_id"] = session_id
    # touch updated
    meta = read_session_meta(session_id) or {}
    meta["updated_at"] = _utc_now()
    _meta_path(session_id).write_text(
        json.dumps(meta, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    for s in idx.get("sessions") or []:
        if s.get("id") == session_id:
            s["updated_at"] = meta["updated_at"]
    _write_index(idx)
    return get_active() or meta


def close_active() -> str | None:
    idx = _read_index()
    prev = idx.get("active_id")
    idx["active_id"] = None
    _write_index(idx)
    return prev


def delete_session(session_id: str) -> bool:
    """Remove one session directory and drop it from the index."""
    ensure_root()
    root = _session_dir(session_id)
    if root.exists() and root.is_dir():
        shutil.rmtree(root, ignore_errors=True)
    idx = _read_index()
    idx["sessions"] = [s for s in (idx.get("sessions") or []) if s.get("id") != session_id]
    if idx.get("active_id") == session_id:
        idx["active_id"] = None
    _write_index(idx)
    return True


def delete_all_sessions() -> dict:
    """Wipe every investigation session under output/session/ (keeps _index.json empty)."""
    ensure_root()
    deleted: list[str] = []
    for p in list(SESSIONS_ROOT.iterdir()):
        if p.name.startswith("_"):
            continue
        if p.is_dir():
            shutil.rmtree(p, ignore_errors=True)
            deleted.append(p.name)
        elif p.is_file() and p.name != "_index.json":
            try:
                p.unlink()
                deleted.append(p.name)
            except OSError:
                pass
    _write_index({"version": 1, "active_id": None, "sessions": []})
    return {"deleted": deleted, "count": len(deleted)}


def create_session(
    name: str,
    *,
    label: str | None = None,
    target: str | None = None,
    kind: str = "investigation",
    activate: bool = True,
) -> dict:
    """Create a new investigation session under output/session/<id>/."""
    ensure_root()
    slug = _slug(name)
    session_id = f"{_stamp()}_{slug}"
    # collision guard
    n = 1
    while _session_dir(session_id).exists():
        session_id = f"{_stamp()}_{slug}_{n}"
        n += 1

    root = ensure_layout(_session_dir(session_id))

    meta = {
        "id": session_id,
        "name": (name or slug).strip() or slug,
        "label": (label or name or slug).strip(),
        "target": target or "",
        "kind": kind,
        "created_at": _utc_now(),
        "updated_at": _utc_now(),
        "path": str(root),
    }
    _meta_path(session_id).write_text(
        json.dumps(meta, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    _write_catalog(session_id, {"session_id": session_id, "reports": []})

    idx = _read_index()
    idx.setdefault("sessions", []).append(
        {
            "id": session_id,
            "name": meta["name"],
            "label": meta["label"],
            "target": meta["target"],
            "created_at": meta["created_at"],
            "updated_at": meta["updated_at"],
        }
    )
    if activate:
        idx["active_id"] = session_id
    _write_index(idx)
    return meta


def ensure_active_session(
    *,
    name: str | None = None,
    target: str | None = None,
    kind: str = "investigation",
) -> dict:
    """Return active session, creating one from target/name if none."""
    active = get_active()
    if active:
        if target and not active.get("target"):
            active["target"] = target
            active["updated_at"] = _utc_now()
            sid = active["id"]
            _meta_path(sid).write_text(
                json.dumps(active, indent=2, ensure_ascii=False, default=str) + "\n",
                encoding="utf-8",
            )
        return active
    label = name or target or f"case_{_stamp()}"
    return create_session(label, label=label, target=target, kind=kind, activate=True)


def session_path(session_id: str | None = None) -> Path:
    sid = session_id or get_active_id()
    if not sid:
        raise RuntimeError("no active investigation session")
    return _session_dir(sid)


def _lock_path(session_id: str) -> Path:
    return _session_dir(session_id) / ".catalog.lock"


@contextmanager
def _catalog_lock(session_id: str) -> Iterator[None]:
    """Exclusive flock around catalog seq allocation / writes."""
    root = _session_dir(session_id)
    root.mkdir(parents=True, exist_ok=True)
    lock_file = _lock_path(session_id)
    fh = open(lock_file, "a+", encoding="utf-8")
    try:
        if fcntl is not None:
            fcntl.flock(fh.fileno(), fcntl.LOCK_EX)
        yield
    finally:
        try:
            if fcntl is not None:
                fcntl.flock(fh.fileno(), fcntl.LOCK_UN)
        except Exception:
            pass
        fh.close()


def _seq_from_rel(rel_path: str) -> int | None:
    name = Path(rel_path).name
    m = re.match(r"^(\d{3,})_", name)
    if m:
        return int(m.group(1))
    return None


def _ensure_next_seq(cat: dict) -> int:
    """Return the next seq to assign; keep ``cat['next_seq']`` coherent."""
    reports = cat.get("reports") or []
    max_seen = 0
    for r in reports:
        try:
            max_seen = max(max_seen, int(r.get("seq") or 0))
        except (TypeError, ValueError):
            pass
        derived = _seq_from_rel(str(r.get("path") or ""))
        if derived:
            max_seen = max(max_seen, derived)
    stored = int(cat.get("next_seq") or 0)
    return max(stored, max_seen + 1, 1)


def next_report_seq(session_id: str | None = None) -> int:
    """Peek next report sequence (does not consume)."""
    sid = session_id or get_active_id()
    if not sid:
        return 1
    with _catalog_lock(sid):
        cat = read_catalog(sid)
        return _ensure_next_seq(cat)


def allocate_report_path(
    kind: str,
    *,
    slug: str | None = None,
    ext: str = ".json",
    session_id: str | None = None,
) -> Path:
    """Atomically reserve the next ``NNN_kind_slug.ext`` path (consumes seq)."""
    active = ensure_active_session(name=slug or kind, kind=kind)
    sid = session_id or active["id"]
    root = _session_dir(sid)
    reports = root / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    bit = _slug(slug or kind, max_len=32)
    with _catalog_lock(sid):
        cat = read_catalog(sid)
        seq = _ensure_next_seq(cat)
        cat["next_seq"] = seq + 1
        _write_catalog(sid, cat)
    fname = f"{seq:03d}_{_slug(kind, 24)}_{bit}{ext}"
    return reports / fname


def catalog_add(
    kind: str,
    rel_path: str,
    *,
    title: str | None = None,
    target: str | None = None,
    extra: dict | None = None,
    session_id: str | None = None,
    seq: int | None = None,
) -> dict:
    """Append a report entry to the session catalog (locked)."""
    sid = session_id or get_active_id()
    if not sid:
        raise RuntimeError("no active investigation session")
    with _catalog_lock(sid):
        cat = read_catalog(sid)
        derived = seq if seq is not None else _seq_from_rel(rel_path)
        if derived is None:
            derived = _ensure_next_seq(cat)
            cat["next_seq"] = derived + 1
        else:
            cat["next_seq"] = max(_ensure_next_seq(cat), derived + 1)
        entry = {
            "seq": derived,
            "kind": kind,
            "title": title or kind,
            "path": rel_path,
            "target": target or "",
            "saved_at": _utc_now(),
        }
        if extra:
            entry["extra"] = extra
        cat.setdefault("reports", []).append(entry)
        _write_catalog(sid, cat)

    meta = read_session_meta(sid) or {"id": sid}
    meta["updated_at"] = _utc_now()
    if target and not meta.get("target"):
        meta["target"] = target
    _meta_path(sid).write_text(
        json.dumps(meta, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    idx = _read_index()
    for s in idx.get("sessions") or []:
        if s.get("id") == sid:
            s["updated_at"] = meta["updated_at"]
    _write_index(idx)
    return entry


def propose_report_path(
    kind: str,
    *,
    slug: str | None = None,
    ext: str = ".json",
    session_id: str | None = None,
) -> Path:
    """Preview next path without consuming seq (safe for --no-save / decline)."""
    active = ensure_active_session(name=slug or kind, kind=kind)
    sid = session_id or active["id"]
    root = _session_dir(sid)
    reports = root / "reports"
    reports.mkdir(parents=True, exist_ok=True)
    seq = next_report_seq(sid)
    bit = _slug(slug or kind, max_len=32)
    fname = f"{seq:03d}_{_slug(kind, 24)}_{bit}{ext}"
    return reports / fname


def save_report(
    data: Any,
    kind: str,
    *,
    slug: str | None = None,
    title: str | None = None,
    target: str | None = None,
    path: Path | str | None = None,
    session_id: str | None = None,
) -> Path:
    """Write JSON into the active session and catalog it."""
    active = ensure_active_session(name=slug or target or kind, target=target, kind=kind)
    sid = session_id or active["id"]
    if path:
        out = Path(path)
    else:
        out = allocate_report_path(kind, slug=slug or target, session_id=sid)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(
        json.dumps(data, indent=2, ensure_ascii=False, default=str) + "\n",
        encoding="utf-8",
    )
    try:
        rel = str(out.relative_to(_session_dir(sid)))
    except ValueError:
        rel = str(out)
    catalog_add(
        kind,
        rel,
        title=title or f"{kind} · {slug or target or out.name}",
        target=target,
        session_id=sid,
    )
    return out


def export_session_zip(
    session_id: str | None = None,
    *,
    dest: Path | str | None = None,
) -> Path:
    """Zip session tree (reports, graphs, dossier, manifest) for handoff."""
    sid = session_id or get_active_id()
    if not sid:
        raise RuntimeError("no active investigation session")
    root = _session_dir(sid)
    if not root.is_dir():
        raise FileNotFoundError(f"session not found: {sid}")
    if dest:
        out = Path(dest)
    else:
        out = ensure_layout(root) / "exports" / f"session_export_{sid}_{_stamp()}.zip"
    out.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for path in sorted(root.rglob("*")):
            if not path.is_file():
                continue
            if path.name.startswith(".catalog.lock"):
                continue
            arc = Path(sid) / path.relative_to(root)
            zf.write(path, arcname=str(arc))
    return out.resolve()


def new_investigation_dir(
    target: str,
    *,
    kind: str = "target",
    session_name: str | None = None,
) -> Path:
    """
    Resolve workspace for a guided investigation.

    Uses the active session if set; otherwise creates one named from target.
    Returns the session root (reports land in reports/ + root artifacts).
    """
    active = get_active()
    if active:
        root = ensure_layout(_session_dir(active["id"]))
        # optional run subfolder for multiple investigations in one session
        run = ensure_layout(root / "runs" / f"{kind}_{_slug(target)}_{_stamp()}")
        catalog_add(
            "run_begin",
            str(run.relative_to(root)),
            title=f"Investigation run · {target}",
            target=target,
            session_id=active["id"],
            extra={"kind": kind},
        )
        return run

    meta = create_session(
        session_name or target,
        label=session_name or target,
        target=target,
        kind=kind,
        activate=True,
    )
    # first investigation writes at session root for clarity
    return ensure_layout(_session_dir(meta["id"]))


def migrate_legacy_artifact_dirs() -> dict:
    """Move leftover ``output/{media,photos,stories,pivot,cases}`` into a session."""
    ensure_root()
    moved: list[str] = []
    skipped: list[str] = []
    has_payload = False
    for name in _LEGACY_ARTIFACT_DIRS:
        src = Path("output") / name
        if src.is_dir() and any(src.iterdir()):
            has_payload = True
            break
    if not has_payload:
        # still remove empty husks
        for name in _LEGACY_ARTIFACT_DIRS:
            src = Path("output") / name
            if src.is_dir():
                try:
                    src.rmdir()
                    moved.append(f"{name}/ (empty removed)")
                except OSError:
                    skipped.append(str(src))
        return {"session_id": None, "moved": moved, "skipped": skipped}

    meta = create_session(
        f"legacy_import_{_stamp()}",
        label="Import cartelle legacy (media/photos/pivot)",
        kind="legacy_import",
        activate=False,
    )
    dest_root = ensure_layout(_session_dir(meta["id"]))
    for name in _LEGACY_ARTIFACT_DIRS:
        src = Path("output") / name
        if not src.exists() or not src.is_dir():
            continue
        if name == "cases":
            # cases/ → migrate_legacy_cases handles session registration
            continue
        target = dest_root / name
        target.mkdir(parents=True, exist_ok=True)
        try:
            for child in list(src.iterdir()):
                dest = target / child.name
                if dest.exists():
                    dest = target / f"{child.stem}_{_stamp()}{child.suffix}"
                shutil.move(str(child), str(dest))
            # remove empty source
            try:
                src.rmdir()
            except OSError:
                shutil.rmtree(src, ignore_errors=True)
            moved.append(f"{name}/ → session/{meta['id']}/{name}/")
        except OSError as e:
            skipped.append(f"{src}: {e}")
    return {"session_id": meta["id"], "moved": moved, "skipped": skipped}


def migrate_legacy_cases() -> list[str]:
    """Move ``output/cases/*`` into ``output/session/`` and refresh index."""
    ensure_root()
    moved: list[str] = []
    if not LEGACY_CASES_ROOT.exists():
        return moved
    idx = _read_index()
    known = {s.get("id") for s in (idx.get("sessions") or [])}
    for d in sorted(LEGACY_CASES_ROOT.iterdir()):
        if not d.is_dir():
            continue
        dest = SESSIONS_ROOT / d.name
        if dest.exists():
            # already migrated
            shutil.rmtree(d, ignore_errors=True)
            continue
        shutil.move(str(d), str(dest))
        moved.append(d.name)
        if d.name not in known:
            man = dest / "manifest.json"
            target = d.name
            kind = "legacy"
            created = None
            if man.exists():
                try:
                    data = json.loads(man.read_text(encoding="utf-8"))
                    target = data.get("target") or target
                    kind = data.get("kind") or kind
                    created = data.get("created_at")
                except Exception:
                    pass
            if not (dest / "session.json").exists():
                meta = {
                    "id": d.name,
                    "name": target,
                    "label": target,
                    "target": target,
                    "kind": kind,
                    "created_at": created or _utc_now(),
                    "updated_at": _utc_now(),
                    "path": str(dest),
                    "migrated_from": "output/cases",
                }
                (dest / "session.json").write_text(
                    json.dumps(meta, indent=2, ensure_ascii=False) + "\n",
                    encoding="utf-8",
                )
            if not (dest / "catalog.json").exists():
                reports = []
                for i, p in enumerate(sorted(dest.rglob("*")), 1):
                    if not p.is_file():
                        continue
                    if p.name in ("session.json", "catalog.json", "manifest.json"):
                        continue
                    try:
                        rel = str(p.relative_to(dest))
                    except ValueError:
                        continue
                    reports.append(
                        {
                            "seq": i,
                            "kind": p.suffix.lstrip(".") or "file",
                            "title": p.name,
                            "path": rel,
                            "target": target,
                            "saved_at": created or _utc_now(),
                        }
                    )
                _write_catalog(d.name, {"session_id": d.name, "reports": reports})
            idx.setdefault("sessions", []).append(
                {
                    "id": d.name,
                    "name": target,
                    "label": target,
                    "target": target,
                    "created_at": created or _utc_now(),
                    "updated_at": _utc_now(),
                }
            )
    _write_index(idx)
    # remove empty legacy root
    try:
        if LEGACY_CASES_ROOT.exists() and not any(LEGACY_CASES_ROOT.iterdir()):
            LEGACY_CASES_ROOT.rmdir()
    except OSError:
        pass
    return moved


def list_orphan_leftovers() -> list[Path]:
    """Unmanaged files/dirs under ``output/`` (excluding managed trees)."""
    out = Path("output")
    if not out.exists():
        return []
    orphans: list[Path] = []
    for p in out.iterdir():
        if p.name in _KEEP_OUTPUT_NAMES or p.name.startswith("."):
            continue
        if p.is_file():
            if (
                any(p.name.startswith(pref) for pref in _ORPHAN_FILE_PREFIXES)
                or p.suffix in {".json", ".html", ".py"}
                or p.name.endswith(".graph.json")
            ):
                orphans.append(p)
        elif p.is_dir():
            orphans.append(p)
    return sorted(orphans, key=lambda x: x.name)


def cleanup_orphans(*, dry_run: bool = False) -> dict:
    """
    Migrate legacy cases/artifact dirs into ``output/session/``, then delete leftovers.

    Keeps only: output/session/, output/web_jobs/, output/telegram_osint.db
    """
    pending_cases: list[str] = []
    if LEGACY_CASES_ROOT.exists():
        pending_cases = [p.name for p in LEGACY_CASES_ROOT.iterdir() if p.is_dir()]

    migrated_cases: list[str] = []
    legacy_artifacts: dict = {"session_id": None, "moved": [], "skipped": []}
    if not dry_run:
        migrated_cases = migrate_legacy_cases()
        legacy_artifacts = migrate_legacy_artifact_dirs()

    orphans = list_orphan_leftovers()
    if not dry_run:
        orphans = list_orphan_leftovers()

    deleted: list[str] = []
    if not dry_run:
        for p in orphans:
            try:
                if p.is_dir():
                    shutil.rmtree(p)
                else:
                    p.unlink(missing_ok=True)
                deleted.append(str(p))
            except OSError:
                pass
        # Explicit purge of legacy artifact husks if still present empty
        for name in _LEGACY_ARTIFACT_DIRS:
            husk = Path("output") / name
            if husk.is_dir():
                try:
                    if not any(husk.iterdir()):
                        husk.rmdir()
                        deleted.append(str(husk))
                    else:
                        shutil.rmtree(husk)
                        deleted.append(str(husk))
                except OSError:
                    pass
    else:
        # dry-run: also report legacy dirs as would-be-migrated
        seen = {str(p) for p in orphans}
        for name in _LEGACY_ARTIFACT_DIRS:
            p = Path("output") / name
            if p.exists() and str(p) not in seen:
                orphans.append(p)

    return {
        "migrated_cases": migrated_cases if not dry_run else pending_cases,
        "migrated_artifacts": legacy_artifacts,
        "orphans_found": [str(p) for p in orphans],
        "orphans_deleted": deleted,
        "dry_run": dry_run,
        "sessions_root": str(SESSIONS_ROOT),
    }
