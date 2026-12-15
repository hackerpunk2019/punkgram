"""Home / session panel UI — no Telethon."""

from __future__ import annotations

from io import StringIO

from rich.console import Console

import ui


def test_banner_compact_no_crash():
    buf = StringIO()
    old = ui.console
    ui.console = Console(file=buf, force_terminal=True, width=100)
    try:
        ui.banner(compact=True)
        out = buf.getvalue()
        assert "Punk" in out or "Gram" in out or "v0." in out
    finally:
        ui.console = old


def test_banner_boot_slim_no_fat_panel():
    """Boot banner: logo + slim lines, not Tool/Version/Tagline kv box."""
    buf = StringIO()
    old = ui.console
    ui.console = Console(file=buf, force_terminal=True, width=100)
    try:
        ui.banner(compact=False)
        out = buf.getvalue()
        assert "HackerPunk" in out or "Telegram OSINT" in out
        # Fat panel labels should be gone from boot
        assert "Tagline" not in out
        assert "GitHub" not in out or "github.com" in out  # URL ok, label not
    finally:
        ui.console = old


def test_show_session_panel_active_and_empty():
    buf = StringIO()
    old = ui.console
    ui.console = Console(file=buf, force_terminal=True, width=120)
    try:
        active = {
            "id": "demo_session",
            "name": "Operazione Z",
            "target": "@chan",
            "reports": 3,
            "next_seq": 4,
            "updated_at": "2026-12-15T10:00:00Z",
            "path": "output/session/demo_session",
            "last_report": {"kind": "profile", "title": "Profile"},
        }
        cfg = {
            "configured": True,
            "PHONE": "+100000",
            "SESSION_NAME": "lab-session",
        }
        ui.show_session_panel(active, cfg=cfg)
        out = buf.getvalue()
        assert "Operazione Z" in out
        assert "lab-session" in out or "SESSION" in out

        buf2 = StringIO()
        ui.console = Console(file=buf2, force_terminal=True, width=120)
        ui.show_session_panel(None, cfg={"configured": False})
        out2 = buf2.getvalue()
        assert out2  # renders empty/warn state
    finally:
        ui.console = old


def test_main_menu_contiguous_keys():
    buf = StringIO()
    old = ui.console
    ui.console = Console(file=buf, force_terminal=True, width=120)
    try:
        ui.show_main_menu()
        out = buf.getvalue()
        # System is now 7, not 9
        assert "7" in out
        assert "SYSTEM" in out.upper() or "SISTEMA" in out.upper() or "System" in out
    finally:
        ui.console = old
