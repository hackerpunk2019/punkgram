"""Credits: @hackerpunk2019 — PhD Curzi Fernando L."""
from __future__ import annotations

import atexit
import asyncio
import fcntl
import gc
import os
import re
import secrets
import shutil
import sqlite3
import time
from pathlib import Path

from telethon import TelegramClient
from telethon.errors import (
    SessionPasswordNeededError,
    UsernameNotOccupiedError,
    UsernameInvalidError,
    InviteHashExpiredError,
    InviteHashInvalidError,
    UserAlreadyParticipantError,
    FloodWaitError,
)
from telethon.tl.functions.messages import CheckChatInviteRequest, ImportChatInviteRequest
from telethon.tl.types import ChatInviteAlready, ChatInvite, ChatInvitePeek
from rich.console import Console

import config
import ui

console = Console()

# ---------------------------------------------------------------------------
# Isolated per-process Telethon sessions
#
# Canonical auth lives at «SESSION_NAME.session».
# Every process clones it into sessions/<name>/run_<pid>_<hex>.session and
# works only on that copy — so previous/crashed/concurrent runs never lock
# or corrupt each other. Auth updates are synced back on disconnect/exit.
# ---------------------------------------------------------------------------

_ROOT = Path(__file__).resolve().parent
_SESSIONS_ROOT = _ROOT / "sessions"

_session_lock_fd = None
_canonical_lock_fd = None
_run_session_stem: str | None = None  # path stem passed to TelegramClient
_run_id: str | None = None
_cleanup_registered = False

# Process-wide ResolveUsername FloodWait budget — stop storms that re-hit @resolve
_username_flood_until: float = 0.0
_username_flood_secs: int = 0
_username_flood_announced: bool = False


def note_username_flood(seconds: int) -> None:
    """Record Telegram ResolveUsername FloodWait; block further @resolves until expiry."""
    global _username_flood_until, _username_flood_secs, _username_flood_announced
    secs = max(1, int(seconds or 0))
    until = time.time() + secs
    if until > _username_flood_until:
        _username_flood_until = until
        _username_flood_secs = secs
        _username_flood_announced = False


def username_flood_remaining() -> int:
    """Seconds left on username-resolve cooldown (0 = clear)."""
    rem = int(_username_flood_until - time.time())
    return rem if rem > 0 else 0


def username_flood_blocked() -> bool:
    return username_flood_remaining() > 0


def _mark_username_flood_announced() -> bool:
    """Return True if this is the first announcement for the current cooldown."""
    global _username_flood_announced
    if _username_flood_announced:
        return False
    _username_flood_announced = True
    return True


def _is_username_resolve_key(key) -> bool:
    """True when get_entity would call ResolveUsername (not numeric id / invite)."""
    if not isinstance(key, str):
        return False
    s = key.strip()
    if re.fullmatch(r"-?\d{5,}", s):
        return False
    if s.startswith("+"):
        return False
    return True
_shutting_down = False


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    try:
        os.kill(pid, 0)
        return True
    except OSError:
        return False


def _canonical_session_file() -> Path:
    return _ROOT / f"{config.SESSION_NAME}.session"


def _canonical_lock_path() -> Path:
    return _ROOT / f"{config.SESSION_NAME}.canon.lock"


def _run_dir() -> Path:
    return _SESSIONS_ROOT / config.SESSION_NAME


def _session_sidecar_paths(session_file: Path) -> list[Path]:
    """SQLite sidecars Telethon may leave next to the .session file."""
    s = str(session_file)
    return [
        Path(s + "-journal"),
        Path(s + "-wal"),
        Path(s + "-shm"),
    ]


def _unlink_quiet(path: Path) -> None:
    try:
        path.unlink(missing_ok=True)
    except Exception:
        pass


def _acquire_file_lock(path: Path, *, blocking: bool = True, timeout_s: float = 8.0):
    """Exclusive flock helper. Returns open file object holding the lock."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = open(path, "w", encoding="utf-8")
    flags = fcntl.LOCK_EX if blocking else (fcntl.LOCK_EX | fcntl.LOCK_NB)
    if not blocking:
        try:
            fcntl.flock(fd.fileno(), flags)
        except BlockingIOError:
            fd.close()
            raise
        fd.write(f"pid={os.getpid()}\n")
        fd.flush()
        return fd

    # blocking with soft timeout via retries
    import time

    deadline = time.monotonic() + timeout_s
    while True:
        try:
            fcntl.flock(fd.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            fd.write(f"pid={os.getpid()}\n")
            fd.flush()
            return fd
        except BlockingIOError:
            if time.monotonic() >= deadline:
                fd.close()
                raise TimeoutError(f"Could not lock {path.name} within {timeout_s}s")
            time.sleep(0.15)


def _release_file_lock(fd) -> None:
    if fd is None:
        return
    try:
        fcntl.flock(fd.fileno(), fcntl.LOCK_UN)
        fd.close()
    except Exception:
        pass


def _copy_session_file(src: Path, dst: Path) -> None:
    """Copy .session (+ drop stale sidecars on destination)."""
    dst.parent.mkdir(parents=True, exist_ok=True)
    for sc in _session_sidecar_paths(dst):
        _unlink_quiet(sc)
    if not src.exists():
        # Fresh login path — Telethon will create the file
        _unlink_quiet(dst)
        return
    shutil.copy2(src, dst)
    # Never carry over WAL/journal from source — clone must be self-contained
    for sc in _session_sidecar_paths(src):
        pass  # leave source alone; destination sidecars already cleared


def _path_size(path: Path) -> int:
    try:
        return path.stat().st_size if path.is_file() else 0
    except OSError:
        return 0


def session_storage_bytes() -> dict:
    """Disk footprint of canonical + run clones (bytes)."""
    canon = _canonical_session_file()
    canon_bytes = _path_size(canon)
    for sc in _session_sidecar_paths(canon):
        canon_bytes += _path_size(sc)
    run_bytes = 0
    run_files = 0
    if _SESSIONS_ROOT.exists():
        for p in _SESSIONS_ROOT.rglob("*"):
            if p.is_file():
                run_bytes += _path_size(p)
                run_files += 1
    return {
        "canonical_bytes": canon_bytes,
        "run_bytes": run_bytes,
        "run_files": run_files,
        "total_bytes": canon_bytes + run_bytes,
    }


def cleanup_orphan_run_sessions() -> int:
    """Delete run clones whose owning PID is dead. Returns count removed."""
    removed = 0
    if not _SESSIONS_ROOT.exists():
        return 0
    for d in _SESSIONS_ROOT.iterdir():
        if not d.is_dir():
            continue
        for f in d.glob("run_*.session"):
            # run_<pid>_<hex>.session
            m = re.match(r"run_(\d+)_([0-9a-f]+)\.session$", f.name, re.I)
            if not m:
                continue
            pid = int(m.group(1))
            if _pid_alive(pid):
                continue
            stem = f.with_suffix("")  # strip .session → path stem
            for p in [f, Path(str(stem) + ".lock"), *_session_sidecar_paths(f)]:
                if p.exists():
                    _unlink_quiet(p)
                    removed += 1
        # Drop empty run dirs after scrub
        try:
            if d.is_dir() and not any(d.iterdir()):
                d.rmdir()
        except OSError:
            pass
    # Legacy top-level lock from pre-isolation builds
    legacy = _ROOT / f"{config.SESSION_NAME}.lock"
    if legacy.exists():
        try:
            text = legacy.read_text(encoding="utf-8")
            m = re.search(r"pid=(\d+)", text)
            if not m or not _pid_alive(int(m.group(1))):
                _unlink_quiet(legacy)
                removed += 1
        except Exception:
            _unlink_quiet(legacy)
            removed += 1
    # Stale canon.lock if owner PID is dead
    clock = _canonical_lock_path()
    if clock.exists():
        try:
            text = clock.read_text(encoding="utf-8")
            m = re.search(r"pid=(\d+)", text)
            if m and not _pid_alive(int(m.group(1))):
                _unlink_quiet(clock)
                removed += 1
        except Exception:
            pass
    return removed


def _scrub_sidecars(session_file: Path) -> int:
    """Remove SQLite -journal/-wal/-shm next to a closed session. Returns files removed."""
    n = 0
    for sc in _session_sidecar_paths(session_file):
        if sc.exists():
            _unlink_quiet(sc)
            n += 1
    return n


def compact_canonical_session() -> dict:
    """VACUUM canonical .session under lock; drop leftover sidecars.

    Safe only when no run clone holds the DB open. Returns before/after sizes.
    """
    dest = _canonical_session_file()
    before = _path_size(dest)
    sidecars = _scrub_sidecars(dest)
    if not dest.exists() or before < 64:
        return {"ok": False, "before": before, "after": before, "sidecars": sidecars}
    cfd = None
    try:
        cfd = _acquire_file_lock(_canonical_lock_path(), blocking=True, timeout_s=8.0)
        # Ensure no live run clone for this process
        if _run_session_stem:
            return {
                "ok": False,
                "before": before,
                "after": before,
                "sidecars": sidecars,
                "reason": "run_session_active",
            }
        uri = f"file:{dest}?mode=rw"
        conn = sqlite3.connect(uri, uri=True, timeout=5.0)
        try:
            conn.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        except sqlite3.Error:
            pass
        try:
            conn.execute("VACUUM")
            conn.commit()
        finally:
            conn.close()
        _scrub_sidecars(dest)
        after = _path_size(dest)
        return {
            "ok": True,
            "before": before,
            "after": after,
            "saved": max(0, before - after),
            "sidecars": sidecars,
        }
    except Exception as e:
        return {
            "ok": False,
            "before": before,
            "after": _path_size(dest),
            "sidecars": sidecars,
            "reason": f"{type(e).__name__}: {e}",
        }
    finally:
        _release_file_lock(cfd)


def prepare_run_session() -> str:
    """Clone canonical auth into an isolated per-process session stem."""
    global _run_session_stem, _run_id, _cleanup_registered

    if _run_session_stem:
        return _run_session_stem

    config.require_config()
    n_orphans = cleanup_orphan_run_sessions()
    if n_orphans:
        console.print(
            f"[dim] Session cleanup: removed {n_orphans} orphan file(s) "
            f"from previous runs.[/dim]"
        )

    run_dir = _run_dir()
    run_dir.mkdir(parents=True, exist_ok=True)
    _run_id = f"run_{os.getpid()}_{secrets.token_hex(4)}"
    stem_path = run_dir / _run_id
    stem = str(stem_path)

    canon = _canonical_session_file()
    dest = Path(f"{stem}.session")

    # Short exclusive lock on canonical while cloning (auth store only)
    cfd = None
    try:
        cfd = _acquire_file_lock(_canonical_lock_path(), blocking=True, timeout_s=10.0)
        _copy_session_file(canon, dest)
    finally:
        _release_file_lock(cfd)

    _run_session_stem = stem
    _register_cleanup_hooks()
    console.print(
        f"[dim] Session isolata: {_run_id} "
        f"(clone di «{config.SESSION_NAME}.session»)[/dim]"
    )
    return stem


def sync_run_session_to_canonical() -> bool:
    """Push auth updates from this run clone back to the canonical .session."""
    if not _run_session_stem:
        return False
    src = Path(f"{_run_session_stem}.session")
    if not src.exists() or src.stat().st_size < 64:
        return False
    dest = _canonical_session_file()
    cfd = None
    try:
        cfd = _acquire_file_lock(_canonical_lock_path(), blocking=True, timeout_s=10.0)
        _copy_session_file(src, dest)
        return True
    except Exception as e:
        console.print(f"[yellow] Session sync → canonical fallita: {e}[/yellow]")
        return False
    finally:
        _release_file_lock(cfd)


def destroy_run_session(*, sync: bool = True) -> dict:
    """Sync (optional) then delete this process' isolated session files.

    Returns ``{removed_files, bytes_freed, synced}``.
    """
    global _run_session_stem, _run_id, _session_lock_fd

    release_session_lock()
    if not _run_session_stem:
        return {"removed_files": 0, "bytes_freed": 0, "synced": False}

    synced = False
    if sync:
        synced = bool(sync_run_session_to_canonical())

    stem = _run_session_stem
    session_file = Path(f"{stem}.session")
    lock_file = Path(f"{stem}.lock")
    removed = 0
    freed = 0
    for p in [session_file, lock_file, *_session_sidecar_paths(session_file)]:
        if p.exists():
            freed += _path_size(p)
            _unlink_quiet(p)
            removed += 1

    # Drop empty per-session run directory (never touch outside sessions/)
    try:
        run_dir = Path(stem).parent.resolve()
        root = _SESSIONS_ROOT.resolve()
        if run_dir.is_dir() and (run_dir == root or root in run_dir.parents):
            if not any(run_dir.iterdir()):
                run_dir.rmdir()
    except OSError:
        pass

    _run_session_stem = None
    _run_id = None
    return {"removed_files": removed, "bytes_freed": freed, "synced": synced}


def reclaim_session_storage(*, compact: bool = True, verbose: bool = True) -> dict:
    """End-of-investigation reclaim: destroy run clone, scrub orphans, VACUUM canonical.

    Call after ``client.disconnect()``. Frees disk under ``sessions/`` and drops
    leftover SQLite journals; runs ``gc.collect()`` to release Python refs.
    """
    before = session_storage_bytes()
    destroyed = destroy_run_session(sync=True)
    orphans = cleanup_orphan_run_sessions()
    compact_info: dict = {"ok": False, "saved": 0}
    if compact and not _run_session_stem:
        compact_info = compact_canonical_session()
    # Scrub any leftover journal next to canonical even if vacuum skipped
    sidecars = _scrub_sidecars(_canonical_session_file())
    gc.collect()
    after = session_storage_bytes()
    stats = {
        "before_bytes": before["total_bytes"],
        "after_bytes": after["total_bytes"],
        "freed_bytes": max(0, before["total_bytes"] - after["total_bytes"]),
        "run_removed": destroyed.get("removed_files", 0),
        "run_bytes_freed": destroyed.get("bytes_freed", 0),
        "orphans_removed": orphans,
        "canonical_compact": compact_info,
        "sidecars_removed": sidecars,
        "run_files_left": after["run_files"],
    }
    if verbose:
        freed_kb = stats["freed_bytes"] / 1024
        left = stats["run_files_left"]
        console.print(
            f"[dim] Session reclaim: −{freed_kb:.1f} KiB disk · "
            f"run_files={destroyed.get('removed_files', 0)} · "
            f"orphans={orphans} · leftover={left}[/dim]"
        )
        if compact_info.get("ok") and compact_info.get("saved", 0) > 0:
            console.print(
                f"[dim] Canonical VACUUM: "
                f"{compact_info['before'] // 1024}→{compact_info['after'] // 1024} KiB[/dim]"
            )
    return stats


def _register_cleanup_hooks() -> None:
    global _cleanup_registered
    if _cleanup_registered:
        return
    _cleanup_registered = True

    def _atexit_cleanup():
        global _shutting_down
        if _shutting_down:
            return
        _shutting_down = True
        try:
            reclaim_session_storage(compact=True, verbose=False)
        except Exception:
            try:
                destroy_run_session(sync=True)
            except Exception:
                pass

    atexit.register(_atexit_cleanup)
    # SIGINT/SIGTERM: leave default handlers (Click/asyncio). atexit still runs
    # on graceful exit; crashed PIDs are scrubbed by cleanup_orphan_run_sessions.


def _session_lock_path() -> Path:
    if _run_session_stem:
        return Path(f"{_run_session_stem}.lock")
    return _ROOT / f"{config.SESSION_NAME}.lock"


def acquire_session_lock() -> None:
    """Exclusive flock on this process' run session lock (never shared)."""
    global _session_lock_fd
    if _session_lock_fd is not None:
        return
    if not _run_session_stem:
        prepare_run_session()
    path = _session_lock_path()
    try:
        fd = _acquire_file_lock(path, blocking=False)
    except BlockingIOError:
        raise RuntimeError(
            f"Session lock busy for this run («{path.name}»). "
            f"Internal re-entry — wait for the current Telethon call to finish."
        )
    _session_lock_fd = fd


def release_session_lock() -> None:
    global _session_lock_fd
    _release_file_lock(_session_lock_fd)
    _session_lock_fd = None


def get_run_session_info() -> dict:
    return {
        "canonical": str(_canonical_session_file()),
        "run_id": _run_id,
        "run_stem": _run_session_stem,
        "isolated": bool(_run_session_stem),
    }


# Shared live client for interactive menu (one connect per process lifetime)
_shared_client: TelegramClient | None = None
_shared_started: bool = False


def get_client() -> TelegramClient:
    """Return Telethon client bound to an isolated per-process session clone."""
    global _shared_client
    if _shared_client is not None and _shared_started:
        return _shared_client
    config.require_config()
    stem = prepare_run_session()
    acquire_session_lock()
    return TelegramClient(
        stem,
        config.API_ID,
        config.API_HASH,
        connection_retries=5,
        retry_delay=2,
        request_retries=3,
        # Raise FloodWait immediately — callers abort/skip (no silent 14s sleep loops).
        flood_sleep_threshold=0,
    )


async def start_client(
    client: TelegramClient,
    *,
    promote_shared: bool = False,
) -> TelegramClient:
    """Connect; on first-ever login the clone is synced back as canonical auth.

    Set ``promote_shared=True`` only for menu keepalive (via ensure_shared_client).
    """
    global _shared_client, _shared_started
    # Already up (menu re-entry)
    if (
        client is _shared_client
        and _shared_started
        and client.is_connected()
    ):
        return client

    last_err: Exception | None = None
    for attempt in range(1, 6):
        try:
            await client.connect()
            if not await client.is_user_authorized():
                await client.send_code_request(config.PHONE)
                code = input("Enter the code you received on Telegram: ")
                try:
                    await client.sign_in(config.PHONE, code)
                except SessionPasswordNeededError:
                    pw = input("2FA enabled. Enter your password: ")
                    await client.sign_in(password=pw)
                # Persist fresh auth into canonical store immediately
                sync_run_session_to_canonical()
            info = get_run_session_info()
            console.print(
                f"[dim]Client connected[/dim] "
                f"[dim](run={info.get('run_id')})[/dim]"
            )
            if promote_shared:
                _shared_client = client
                _shared_started = True
            return client
        except sqlite3.OperationalError as e:
            last_err = e
            if "locked" not in str(e).lower():
                release_session_lock()
                raise
            console.print(
                f"[yellow] Session DB busy (attempt {attempt}/5). "
                f"Retry su clone isolato…[/yellow]"
            )
            try:
                await client.disconnect()
            except Exception:
                pass
            await asyncio.sleep(1.2 * attempt)
        except Exception:
            release_session_lock()
            raise

    release_session_lock()
    raise RuntimeError(
        f"Could not open isolated session «{_run_session_stem}» "
        f"(database locked)."
    ) from last_err


def _shared_client_loop_ok(client: TelegramClient) -> bool:
    """Telethon client must stay on the same asyncio loop that connected it."""
    try:
        client_loop = getattr(client, "loop", None)
        if client_loop is None or client_loop.is_closed():
            return False
        try:
            current = asyncio.get_running_loop()
        except RuntimeError:
            current = asyncio.get_event_loop()
        return client_loop is current
    except Exception:
        return False


async def ensure_shared_client() -> TelegramClient:
    """Return the process-wide connected client (connect once, reuse)."""
    global _shared_client, _shared_started
    if (
        _shared_client is not None
        and _shared_started
        and _shared_client.is_connected()
        and _shared_client_loop_ok(_shared_client)
    ):
        return _shared_client
    # Drop stale / wrong-loop handle before cloning a fresh run session
    if _shared_client is not None:
        try:
            await _shared_client.disconnect()
        except Exception:
            pass
        _shared_client = None
        _shared_started = False
    client = get_client()
    return await start_client(client, promote_shared=True)


async def shutdown_shared_client(*, reclaim: bool = True, verbose: bool = True) -> None:
    """Disconnect shared client and optionally reclaim session disk."""
    global _shared_client, _shared_started
    client = _shared_client
    _shared_client = None
    _shared_started = False
    if client is not None:
        try:
            await client.disconnect()
        except Exception:
            pass
    if reclaim:
        reclaim_session_storage(compact=True, verbose=verbose)


# Lookalike / stylized letters → ASCII (Cherokee, Greek, etc. used in channel titles)
_TITLE_FOLD_MAP = str.maketrans(
    {
        "Ꮪ": "S",
        "Ꮖ": "I",
        "Ꮮ": "L",
        "Ꭼ": "E",
        "Ν": "N",
        "Ꭲ": "T",
        "Ꭱ": "R",
        "Ꭺ": "A",
        "Ꮯ": "C",
        "Ꭰ": "D",
        "Ο": "O",
        "ο": "o",
        "Α": "A",
        "Ε": "E",
        "Ι": "I",
        "Κ": "K",
        "Μ": "M",
        "Ρ": "P",
        "Τ": "T",
        "Χ": "X",
        "Ѕ": "S",
        "І": "I",
        "А": "A",
        "В": "B",
        "Е": "E",
        "К": "K",
        "М": "M",
        "Н": "H",
        "О": "O",
        "Р": "P",
        "С": "C",
        "Т": "T",
        "Х": "X",
    }
)


def ascii_fold_title(text: str) -> str:
    """Fold stylized unicode titles toward ASCII for search/resolve candidates."""
    if not text:
        return ""
    folded = text.translate(_TITLE_FOLD_MAP)
    # Keep letters/digits/spaces/underscore
    folded = re.sub(r"[^\w\s]+", " ", folded, flags=re.UNICODE)
    folded = re.sub(r"\s+", " ", folded).strip()
    # Drop leftover non-ASCII letters
    folded = "".join(ch if ord(ch) < 128 else " " for ch in folded)
    return re.sub(r"\s+", " ", folded).strip()


def normalize_target(target: str) -> list[str]:
    """Build candidate identifiers from user input (username, link, title)."""
    raw = (target or "").strip().strip('"').strip("'")
    candidates: list[str] = []

    def add(x: str):
        x = x.strip()
        if x and x not in candidates:
            candidates.append(x)

    add(raw)

    # https://t.me/username  |  t.me/username  |  t.me/+invite
    m = re.match(r"(?:https?://)?(?:www\.)?t\.me/(.+)$", raw, re.I)
    if m:
        path = m.group(1).split("?")[0].strip("/")
        if path.startswith("+") or path.lower().startswith("joinchat/"):
            add(f"https://t.me/{path}")
        else:
            user = path.split("/")[0]
            add(user)
            add(f"@{user.lstrip('@')}")

    # Pure username (Telegram usernames: letters, digits, underscore)
    if re.fullmatch(r"@?[A-Za-z][A-Za-z0-9_]{3,}", raw):
        u = raw.lstrip("@")
        add(u)
        add(f"@{u}")

    # Numeric user/channel id (plain or -100… channel peer)
    if re.fullmatch(r"-?\d{5,}", raw):
        add(raw)
        # Also keep absolute for channel form variants Telethon accepts
        try:
            add(str(int(raw)))
        except ValueError:
            pass

    # Title with junk like NoName057(16) → also try stripped username-ish form
    # (skip for URLs — already handled above)
    if "://" not in raw and "t.me/" not in raw.lower():
        stripped = re.sub(r"[^A-Za-z0-9_]", "", raw)
        if stripped and len(stripped) >= 4:
            add(stripped)
            add(f"@{stripped}")
            add(stripped.lower())
            add(f"@{stripped.lower()}")
        # Unicode-stylized titles → ASCII fold (SILENT TRACE, etc.)
        folded = ascii_fold_title(raw)
        if folded and folded.lower() != raw.lower():
            add(folded)
            compact = re.sub(r"[^A-Za-z0-9_]", "", folded)
            if compact and len(compact) >= 4:
                add(compact)
                add(f"@{compact}")
                add(compact.lower())

    return candidates


def _extract_invite_hash(target: str) -> str | None:
    """Extract invite hash from t.me/+HASH or t.me/joinchat/HASH."""
    raw = (target or "").strip().strip('"').strip("'")
    m = re.match(
        r"(?:https?://)?(?:www\.)?t\.me/\+([A-Za-z0-9_-]+)$",
        raw,
        re.I,
    )
    if m:
        return m.group(1)
    m = re.match(
        r"(?:https?://)?(?:www\.)?t\.me/joinchat/([A-Za-z0-9_-]+)$",
        raw,
        re.I,
    )
    if m:
        return m.group(1)
    if raw.startswith("+") and re.fullmatch(r"\+[A-Za-z0-9_-]+", raw):
        return raw[1:]
    return None


async def resolve_invite(client: TelegramClient, invite_hash: str, *, join: bool = False):
    """Resolve a private invite link. If already a member, return the chat."""
    try:
        invite = await client(CheckChatInviteRequest(invite_hash))
    except (InviteHashExpiredError, InviteHashInvalidError) as e:
        ui.err(f"Invite link non valido/scaduto: {e}")
        raise ValueError(f"Invite link expired/invalid: {e}") from e

    if isinstance(invite, ChatInviteAlready):
        ui.scan_log(
            f"Invite già accettato → {getattr(invite.chat, 'title', invite.chat)}"
        )
        return invite.chat

    title = getattr(invite, "title", "?")
    participants = getattr(invite, "participants_count", "?")
    ui.scan_log(
        f"Invite privato '{title}' (≈{participants}) — account non ancora dentro"
    )

    if not join:
        ui.warn(
            "Entra dal client Telegram con quel link, oppure usa --join-invite "
            "/ un target già joinato (titolo/id)."
        )
        raise ValueError(f"Not a member of invite chat: {title}")

    try:
        updates = await client(ImportChatInviteRequest(invite_hash))
    except UserAlreadyParticipantError:
        # race: already joined
        invite2 = await client(CheckChatInviteRequest(invite_hash))
        if isinstance(invite2, ChatInviteAlready):
            return invite2.chat
        raise

    # Prefer chats/channels from updates
    for attr in ("chats", "channels"):
        items = getattr(updates, attr, None) or []
        if items:
            ui.ok(f"Join OK → {getattr(items[0], 'title', items[0])}")
            return items[0]
    raise ValueError("Joined invite but could not extract chat entity")


async def resolve_entity(client: TelegramClient, target: str | int, *, join_invite: bool = False):
    """
    Resolve a Telegram entity from @username, t.me link, private invite (+hash),
    numeric id, or dialog title (if the account already joined / can see it).
    """
    if isinstance(target, int):
        return await client.get_entity(target)
    target = str(target)
    invite_hash = _extract_invite_hash(target)
    if invite_hash:
        return await resolve_invite(client, invite_hash, join=join_invite)

    candidates = normalize_target(target)
    last_err = None
    flood_hit = False
    rem = username_flood_remaining()

    for cand in candidates:
        # Prefer int for pure numeric ids (user/channel peer)
        key = int(cand) if isinstance(cand, str) and re.fullmatch(r"-?\d{5,}", cand) else cand
        # Skip ResolveUsername API while cooldown is active (still try numeric ids)
        if _is_username_resolve_key(key) and rem > 0:
            flood_hit = True
            last_err = FloodWaitError(request=None, capture=rem)
            ui.scan_log(
                f"ResolveUsername cooldown ~{rem}s — skip API for '{cand}', "
                "try dialog/id fallback"
            )
            break
        try:
            entity = await client.get_entity(key)
            if str(cand) != str(target):
                ui.scan_log(
                    f"Resolved '{target}' → {cand} ({type(entity).__name__})"
                )
            return entity
        except FloodWaitError as e:
            flood_hit = True
            last_err = e
            note_username_flood(int(getattr(e, "seconds", 0) or 0))
            rem = username_flood_remaining()
            ui.scan_log(
                f"FloodWait {e.seconds}s su resolve '{cand}' — fallback dialog "
                f"(cooldown {rem}s)"
            )
            break
        except (UsernameNotOccupiedError, UsernameInvalidError, ValueError, TypeError) as e:
            last_err = e
            continue
        except Exception as e:
            last_err = e
            continue

    # Fallback: match by @username / dialog title among chats already visible.
    # Prefer exact title; substring only if unique (avoids NoName057(16) → wrong flag variant).
    needle = target.strip().strip('"').strip("'").lower()
    needle_user = needle.lstrip("@")
    needle_fold = ascii_fold_title(target).lower()
    exact = []
    by_username = []
    partial = []
    async for dialog in client.iter_dialogs():
        ent = dialog.entity
        uname = (getattr(ent, "username", None) or "").lower()
        if uname and uname == needle_user:
            by_username.append(((dialog.name or uname), ent))
            continue
        title = (dialog.name or "").strip()
        if not title:
            continue
        tl = title.lower()
        tf = ascii_fold_title(title).lower()
        if tl == needle or (needle_fold and tf == needle_fold):
            exact.append((title, ent))
        elif needle in tl or tl in needle or (
            needle_fold and len(needle_fold) >= 5 and (needle_fold in tf or tf in needle_fold)
        ):
            partial.append((title, ent))

    if by_username:
        title, entity = by_username[0]
        ui.scan_log(f"Resolved '{target}' via dialog @username → {title}")
        return entity
    if exact:
        title, entity = exact[0]
        ui.scan_log(f"Resolved '{target}' via dialog title → {title}")
        return entity
    if len(partial) == 1:
        title, entity = partial[0]
        ui.scan_log(f"Resolved '{target}' via dialog title → {title}")
        return entity
    if len(partial) > 1:
        opts = ", ".join(f"'{t}'" for t, _ in partial[:6])
        ui.warn(
            f"Titolo ambiguo '{target}' — {len(partial)} match: {opts}. "
            "Specifica titolo esatto o id numerico."
        )
        raise ValueError(f"Ambiguous dialog title: {target} → {opts}")

    rem = username_flood_remaining()
    flood_note = (
        f" (FloodWait — retry in ~{rem}s / {rem // 60}m, or use numeric id)"
        if flood_hit or rem > 0
        else ""
    )
    if _mark_username_flood_announced() or not (flood_hit or rem > 0):
        ui.err(f"Cannot resolve '{target}'{flood_note}.")
        ui.tip(
            "Username pubblico rimosso/migrato? Opzioni: entra in Telegram e usa "
            "il titolo, invite t.me/+HASH, oppure id -100… "
            f"| tried={', '.join(candidates)} | last_error={last_err}"
        )
    else:
        ui.scan_log(
            f"Resolve skipped for '{target}' — username FloodWait ~{rem}s left "
            "(use numeric id / dialog title)"
        )
    # Re-raise FloodWait so callers can short-circuit storms
    if flood_hit and isinstance(last_err, FloodWaitError):
        raise last_err
    if rem > 0:
        raise FloodWaitError(request=None, capture=rem)
    raise ValueError(f"Cannot resolve target: {target}")

