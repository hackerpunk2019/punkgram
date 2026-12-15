"""Credits: @hackerpunk2019 — PhD Curzi Fernando L. Professional terminal UI helpers for PunkGram."""

from __future__ import annotations

import os
from enum import Enum
from pathlib import Path
from typing import Optional

import click
from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule
from rich.status import Status
from rich.table import Table
from rich.text import Text
from rich import box

import i18n

console = Console()

# Interactive guide color (violet / magenta) — y/n, defaults, choose option, empty hints
GUIDE_FG = "bright_magenta"

# Visual layers: progress (soft slate) vs REPORT (structured case blocks) vs prompts
_PROGRESS_STYLE = "#64748b"  # slate — tenui durante i caricamenti
_PROGRESS_PREFIX = "···"
_REPORT_STYLE = "green"
_CASE_STYLE = "bright_blue"


class Phase(str, Enum):
    IDLE = "idle"
    SCAN = "scan"
    REPORT = "report"


_phase: Phase = Phase.IDLE
_status: Optional[Status] = None
_scan_label: str = ""
# Test hook: count scroll lines that would pollute reports (scan_log should stay 0)
_test_scroll_lines: int = 0

# Active investigation / multi-report context (linking related reports)
_case_ctx: dict = {
    "active": False,
    "label": "",
    "target": "",
    "case_dir": "",
    "index": 0,
}


def is_verbose() -> bool:
    return os.environ.get("PUNKGRAM_VERBOSE", "").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def get_phase() -> Phase:
    return _phase

# --- Identity ---------------------------------------------------------------
TOOL_NAME = "PunkGram"
TOOL_SLUG = "punkgram"
TOOL_TAGLINE = "HackerPunk Telegram OSINT Toolkit"
TOOL_VERSION = "0.5.1-test"
TOOL_STAGE = "sessions · persistent client · invite health"
AUTHOR = "@hackerpunk2019 — PhD Curzi Fernando L."
LAB = "HackerPunk Lab"
BLOG_URL = "https://hackerpunk.it"
GITHUB_URL = "https://github.com/hackerpunk2019/punkgram"

NAME_CANDIDATES = [
    ("PunkGram", "current — HackerPunk + Telegram brand"),
    ("PunkSight", "vision/intel variant on the same brand"),
    ("PunkWire", "operator / wiretap metaphor"),
    ("PunkLens", "analysis/lens focus on chats"),
    ("GramPunk", "inverted; less natural in CLI"),
]

# Split so only PUNK is violet; GRAM stays cyan
LOGO_PUNK = [
    "██████╗ ██╗   ██╗███╗   ██╗██╗  ██╗",
    "██╔══██╗██║   ██║████╗  ██║██║ ██╔╝",
    "██████╔╝██║   ██║██╔██╗ ██║█████╔╝ ",
    "██╔═══╝ ██║   ██║██║╚██╗██║██╔═██╗ ",
    "██║     ╚██████╔╝██║ ╚████║██║  ██╗",
    "╚═╝      ╚═════╝ ╚═╝  ╚═══╝╚═╝  ╚═╝",
]
LOGO_GRAM = [
    " ██████╗ ██████╗  █████╗ ███╗   ███╗",
    "██╔════╝ ██╔══██╗██╔══██╗████╗ ████║",
    "██║  ███╗██████╔╝███████║██╔████╔██║",
    "██║   ██║██╔══██╗██╔══██║██║╚██╔╝██║",
    "╚██████╔╝██║  ██║██║  ██║██║ ╚═╝ ██║",
    " ╚═════╝ ╚═╝  ╚═╝╚═╝  ╚═╝╚═╝     ╚═╝",
]


def PLACEHOLDERS() -> dict[str, str]:
    """Language-aware placeholders (call each time, not a frozen dict)."""
    return i18n.placeholders()


def guide(text: str) -> str:
    """High-visibility magenta/violet guide for interactive prompts."""
    return click.style(text, fg=GUIDE_FG, bold=True)


def print_logo():
    """ASCII logo: PUNK in violet/magenta, GRAM in cyan."""
    for punk, gram in zip(LOGO_PUNK, LOGO_GRAM):
        console.print(
            Text.assemble(
                (punk, "bold bright_magenta"),
                (gram, "bold cyan"),
            )
        )


def banner(*, compact: bool = False):
    """Full logo + slim identity on boot; one-line header on menu loops."""
    if compact:
        console.print(
            Text.assemble(
                ("Punk", "bold bright_magenta"),
                ("Gram", "bold cyan"),
                (f"  v{TOOL_VERSION}", "dim"),
                ("  ·  ", "dim"),
                (i18n.get_lang().upper(), "cyan"),
                ("  ·  ", "dim"),
                (i18n.t("mode_lab"), "dim"),
            )
        )
        console.print(Rule(style="dim cyan"))
        return

    print_logo()
    console.print()
    # Slim identity — no fat kv panel (details live in System → Credits)
    console.print(
        Text.assemble(
            ("Punk", "bold bright_magenta"),
            ("Gram", "bold cyan"),
            (f"  v{TOOL_VERSION}", "bold white"),
            (f"  ·  {TOOL_TAGLINE}", "dim"),
        )
    )
    console.print(
        Text.assemble(
            (AUTHOR, "cyan"),
            ("  ·  ", "dim"),
            (LAB, "dim"),
            ("  ·  ", "dim"),
            (i18n.get_lang().upper(), "cyan"),
        )
    )
    console.print(
        Text.assemble(
            (BLOG_URL, "dim cyan"),
            ("  ·  ", "dim"),
            (GITHUB_URL, "dim cyan"),
        )
    )
    console.print(
        Text.assemble(
            (i18n.t("mode_lab"), "dim"),
            ("  ·  ", "dim"),
            ("1–3 investigate · 4–7 tools", "dim"),
        )
    )
    console.print(Rule(style="cyan"))


def show_credits_panel() -> None:
    """Full identity / credits (System menu) — replaces the old boot kv box."""
    meta = Table.grid(padding=(0, 2))
    meta.add_column(style="dim", min_width=10)
    meta.add_column(style="cyan")
    meta.add_row(i18n.t("meta_tool"), TOOL_NAME)
    meta.add_row(i18n.t("meta_version"), f"v{TOOL_VERSION}  ({TOOL_STAGE})")
    meta.add_row(i18n.t("meta_tagline"), TOOL_TAGLINE)
    meta.add_row(i18n.t("meta_author"), AUTHOR)
    meta.add_row(i18n.t("meta_lab"), LAB)
    meta.add_row(i18n.t("meta_blog"), BLOG_URL)
    meta.add_row(i18n.t("meta_github"), GITHUB_URL)
    meta.add_row(i18n.t("meta_lang"), i18n.get_lang().upper())
    meta.add_row(i18n.t("meta_mode"), i18n.t("mode_lab"))
    console.print(
        Panel(
            meta,
            border_style="cyan",
            box=box.ROUNDED,
            title=Text.assemble(
                ("Punk", "bold bright_magenta"),
                ("Gram", "bold cyan"),
                (" · credits", "dim"),
            ),
            subtitle=f"[dim]{TOOL_SLUG}[/dim]",
            subtitle_align="right",
        )
    )


def show_session_panel(
    active: dict | None,
    *,
    cfg: dict | None = None,
) -> None:
    """Home status card — investigation workspace vs Telethon auth."""
    grid = Table.grid(expand=True, padding=(0, 1))
    grid.add_column(ratio=1)
    grid.add_column(ratio=1)

    # --- Investigation session ---
    left = Table(
        box=box.SIMPLE,
        show_header=False,
        expand=True,
        padding=(0, 1),
    )
    left.add_column(style="dim", width=12, no_wrap=True)
    left.add_column(style="white", overflow="fold")
    if active:
        name = active.get("name") or active.get("id") or "?"
        left.add_row(i18n.t("home_inv_name"), f"[bold bright_green]● {name}[/bold bright_green]")
        left.add_row(i18n.t("home_inv_id"), f"[dim]{active.get('id')}[/dim]")
        left.add_row(
            i18n.t("home_inv_target"),
            str(active.get("target") or i18n.t("sess_none")),
        )
        n_rep = int(active.get("reports") or 0)
        nxt = active.get("next_seq") or (n_rep + 1)
        left.add_row(
            i18n.t("home_inv_reports"),
            f"[cyan]{n_rep}[/cyan]  ·  next [cyan]{int(nxt):03d}[/cyan]",
        )
        last = active.get("last_report") or {}
        if last:
            left.add_row(
                i18n.t("home_inv_last"),
                f"{last.get('kind') or '?'} · {last.get('title') or last.get('path') or ''}"[:48],
            )
        left.add_row(
            i18n.t("home_inv_updated"),
            str(active.get("updated_at") or "—"),
        )
        left.add_row(i18n.t("home_inv_path"), f"[dim]{active.get('path')}[/dim]")
    else:
        left.add_row(
            i18n.t("home_inv_name"),
            f"[yellow]○ {i18n.t('sess_none')}[/yellow]",
        )
        left.add_row("", f"[dim]{i18n.t('sess_need_active')}[/dim]")

    # --- Telethon auth (.env) ---
    right = Table(
        box=box.SIMPLE,
        show_header=False,
        expand=True,
        padding=(0, 1),
    )
    right.add_column(style="dim", width=12, no_wrap=True)
    right.add_column(style="white", overflow="fold")
    if cfg and cfg.get("configured"):
        phone = cfg.get("PHONE") or "—"
        sess = cfg.get("SESSION_NAME") or "—"
        right.add_row(i18n.t("home_tg_phone"), str(phone))
        right.add_row(i18n.t("home_tg_session"), f"[dim]{sess}[/dim]")
        right.add_row(
            i18n.t("home_tg_status"),
            f"[green]{i18n.t('config_ok')}[/green]",
        )
        right.add_row(
            i18n.t("home_tg_hint"),
            f"[dim]{i18n.t('home_tg_hint_text')}[/dim]",
        )
    else:
        right.add_row(
            i18n.t("home_tg_status"),
            f"[red]{i18n.t('config_bad')}[/red]",
        )
        right.add_row("", f"[dim]{i18n.t('env_incomplete')}[/dim]")

    left_panel = Panel(
        left,
        title=f"[bold]{i18n.t('home_inv_title')}[/bold]",
        border_style="bright_green" if active else "yellow",
        box=box.ROUNDED,
        padding=(0, 0),
    )
    right_panel = Panel(
        right,
        title=f"[bold]{i18n.t('home_tg_title')}[/bold]",
        border_style="cyan" if (cfg and cfg.get("configured")) else "red",
        box=box.ROUNDED,
        padding=(0, 0),
    )
    grid.add_row(left_panel, right_panel)
    console.print(grid)


def section(title: str, subtitle: str | None = None):
    text = f"[bold]{title}[/bold]"
    if subtitle:
        text += f"\n[dim]{subtitle}[/dim]"
    console.print(Panel(text, border_style="blue", box=box.ROUNDED))


def blank(n: int = 1) -> None:
    for _ in range(max(0, n)):
        console.print()


def tip(msg: str):
    """Hint for the operator — quiet during SCAN unless verbose."""
    if _phase == Phase.SCAN and not is_verbose():
        scan_log(msg)
        return
    global _test_scroll_lines
    _test_scroll_lines += 1
    console.print(f"[dim]ℹ  {msg}[/dim]")


def path_link(path: str | Path, *, label: str | None = None) -> str:
    """Rich markup: clickable ``file://`` link (terminals that support OSC-8)."""
    from rich.markup import escape

    p = Path(path).expanduser().resolve()
    uri = p.as_uri()
    text = label or str(p)
    return f"[link={uri}][bold cyan underline]{escape(text)}[/bold cyan underline][/link]"


def announce_graph(path: str | Path | None) -> None:
    """Print graph path as a clickable link (all report surfaces)."""
    if not path:
        return
    p = Path(path).expanduser().resolve()
    if not p.exists():
        tip(i18n.t("graph_missing", path=str(path)))
        return
    if _phase == Phase.SCAN:
        scan_end()
    global _test_scroll_lines
    _test_scroll_lines += 1
    console.print(
        f"[green]✔  {i18n.t('graph_saved_label')}[/green] {path_link(p)}"
    )
    tip(i18n.t("open_graph_hint"))


def ok(msg: str):
    """Success line — always visible (never swallowed by SCAN)."""
    if _phase == Phase.SCAN:
        scan_end()
    global _test_scroll_lines
    _test_scroll_lines += 1
    console.print(f"[green]✔  {msg}[/green]")


def warn(msg: str):
    if _phase == Phase.SCAN and not is_verbose():
        scan_log(f"⚠ {msg}")
        return
    global _test_scroll_lines
    _test_scroll_lines += 1
    console.print(f"[yellow]⚠  {msg}[/yellow]")


def err(msg: str):
    """Errors always break out of the spinner so they are readable."""
    if _phase == Phase.SCAN:
        scan_end()
    global _test_scroll_lines
    _test_scroll_lines += 1
    console.print(f"[red]✖  {msg}[/red]")


def info(msg: str) -> None:
    """Dim note — during SCAN goes to spinner, not scroll."""
    if _phase == Phase.SCAN and not is_verbose():
        scan_log(msg)
        return
    global _test_scroll_lines
    _test_scroll_lines += 1
    console.print(f"[dim]·  {msg}[/dim]")


def scan_begin(label: str | None = None) -> None:
    """Enter SCAN phase: single Live/Status line, no scroll flood."""
    global _phase, _status, _scan_label
    if _phase == Phase.REPORT:
        report_end()
    if _status is not None:
        try:
            _status.stop()
        except Exception:
            pass
        _status = None
    _scan_label = (label or i18n.t("scan_working")).strip()
    _phase = Phase.SCAN
    text = f"[{_PROGRESS_STYLE}]{_PROGRESS_PREFIX} {_scan_label}[/{_PROGRESS_STYLE}]"
    try:
        _status = Status(text, console=console, spinner="dots", spinner_style=_PROGRESS_STYLE)
        _status.start()
    except Exception:
        _status = None
        console.print(text)


def scan_update(msg: str) -> None:
    """Update the single SCAN status line (or start SCAN if idle)."""
    global _phase, _status, _scan_label
    msg = (msg or "").strip()
    if not msg:
        return
    if _phase != Phase.SCAN or _status is None:
        scan_begin(msg)
        return
    _scan_label = msg
    try:
        _status.update(
            f"[{_PROGRESS_STYLE}]{_PROGRESS_PREFIX} {msg}[/{_PROGRESS_STYLE}]"
        )
    except Exception:
        pass


def scan_log(msg: str) -> None:
    """Module chatter during SCAN — updates Status only (no scroll)."""
    if _phase != Phase.SCAN:
        if is_verbose():
            global _test_scroll_lines
            _test_scroll_lines += 1
            console.print(
                f"[{_PROGRESS_STYLE}]{_PROGRESS_PREFIX} {msg}[/{_PROGRESS_STYLE}]"
            )
        return
    # Keep parent label visible; append short detail
    base = _scan_label or i18n.t("scan_working")
    detail = (msg or "").strip()
    if detail and detail != base:
        short = detail if len(detail) <= 72 else detail[:69] + "…"
        scan_update(f"{base} — {short}")
    else:
        scan_update(base)


def scan_end(done_msg: str | None = None) -> None:
    """Leave SCAN phase; stop spinner. Optional one-line done (dim)."""
    global _phase, _status, _scan_label
    if _status is not None:
        try:
            _status.stop()
        except Exception:
            pass
        _status = None
    was_scan = _phase == Phase.SCAN
    _phase = Phase.IDLE
    _scan_label = ""
    if was_scan and done_msg and is_verbose():
        global _test_scroll_lines
        _test_scroll_lines += 1
        console.print(f"[dim]{_PROGRESS_PREFIX} {done_msg}[/dim]")


def progress(msg: str) -> None:
    """Loading / live-scan — Status line (compat alias for scan_update)."""
    scan_update(msg)


def step(n: int, total: int, label: str):
    """Progress step during a run (not a report)."""
    scan_update(f"[{n}/{total}] {label}")


def rule(title: str | None = None, *, style: str = "dim") -> None:
    if _phase == Phase.SCAN:
        scan_end()
    if title:
        console.print(Rule(title, style=style))
    else:
        console.print(Rule(style=style))


def case_begin(
    *,
    target: str | None = None,
    case_dir: str | None = None,
    label: str | None = None,
) -> None:
    """Open a multi-report investigation context so later reports show linkage."""
    _case_ctx["active"] = True
    _case_ctx["label"] = label or i18n.t("case_ctx_label")
    _case_ctx["target"] = target or ""
    _case_ctx["case_dir"] = str(case_dir or "")
    _case_ctx["index"] = 0
    blank(1)
    bits = [f"[bold]{_case_ctx['label']}[/bold]"]
    if _case_ctx["target"]:
        bits.append(f"target [cyan]{_case_ctx['target']}[/cyan]")
    if _case_ctx["case_dir"]:
        bits.append(f"[dim]{_case_ctx['case_dir']}[/dim]")
    console.print(
        Panel(
            " · ".join(bits)
            + "\n"
            + f"[dim]{i18n.t('case_ctx_hint')}[/dim]",
            title=i18n.t("case_ctx_title"),
            border_style=_CASE_STYLE,
            box=box.ROUNDED,
            padding=(0, 1),
        )
    )


def case_end(summary: str | None = None) -> None:
    """Close investigation context after the last related report."""
    if not _case_ctx.get("active"):
        return
    n = int(_case_ctx.get("index") or 0)
    blank(1)
    body = i18n.t("case_ctx_end", n=n)
    if summary:
        body += f"\n{summary}"
    if _case_ctx.get("case_dir"):
        body += f"\n[dim]→ {_case_ctx['case_dir']}[/dim]"
    console.print(
        Panel(body, title=i18n.t("case_ctx_end_title"), border_style=_CASE_STYLE, box=box.ROUNDED)
    )
    _case_ctx["active"] = False
    _case_ctx["index"] = 0


def report_begin(
    title: str,
    subtitle: str | None = None,
    *,
    kind: str | None = None,
    explain: str | None = None,
    relate: str | None = None,
) -> None:
    """Structured report block: optional case linkage + what you are reading."""
    global _phase
    # Never mix spinner with report tables
    if _phase == Phase.SCAN:
        scan_end()
    _phase = Phase.REPORT

    blank(1)
    console.print(Rule(style=_REPORT_STYLE))
    part_tag = ""
    if _case_ctx.get("active"):
        _case_ctx["index"] = int(_case_ctx.get("index") or 0) + 1
        part_tag = f"  #{_case_ctx['index']}"
        link = i18n.t(
            "case_ctx_part",
            n=_case_ctx["index"],
            target=_case_ctx.get("target") or "—",
        )
        console.print(f"[{_CASE_STYLE}]┌─ {link}[/{_CASE_STYLE}]")

    badge = i18n.t("report_badge").rstrip() + f"{part_tag} "
    console.print(
        Rule(
            Text.assemble(
                (badge, "bold white on dark_green"),
                (" ", ""),
                (title, "bold green"),
            ),
            style=_REPORT_STYLE,
        )
    )
    if subtitle:
        console.print(f"[dim]{subtitle}[/dim]")

    # What am I reading? + how it links to other reports
    exp = explain
    rel = relate
    if kind:
        if exp is None:
            key = f"explain_{kind}"
            val = i18n.t(key)
            exp = val if val != key else None
        if rel is None:
            key = f"relate_{kind}"
            val = i18n.t(key)
            rel = val if val != key else None
    if exp or rel:
        lines = []
        if exp:
            lines.append(f"[bold]{i18n.t('report_reading')}[/bold]\n{exp}")
        if rel:
            lines.append(f"[bold]{i18n.t('report_links')}[/bold]\n[cyan]→ {rel}[/cyan]")
        console.print(
            Panel(
                "\n\n".join(lines),
                title=i18n.t("report_context_title"),
                border_style="dim cyan",
                box=box.ROUNDED,
                padding=(0, 1),
            )
        )


def report_end() -> None:
    """Close the report block so the next prompt/save stands apart."""
    global _phase
    if _case_ctx.get("active"):
        console.print(f"[{_CASE_STYLE}]└─ {i18n.t('case_ctx_part_end')}[/{_CASE_STYLE}]")
    end_label = i18n.t("report_end_badge")
    console.print(
        Rule(
            Text(end_label, style="bold white on dark_green"),
            style=_REPORT_STYLE,
        )
    )
    blank(1)
    if _phase == Phase.REPORT:
        _phase = Phase.IDLE


def report_table(
    title: str,
    *,
    box_style=box.ROUNDED,
    show_lines: bool = False,
) -> Table:
    """Standard ordered table for REPORT blocks (never use during SCAN)."""
    return Table(
        title=f"[bold]{title}[/bold]",
        box=box_style,
        show_header=True,
        header_style="bold cyan",
        border_style=_REPORT_STYLE,
        show_lines=show_lines,
        pad_edge=True,
        padding=(0, 1),
    )


def report_kv(title: str, rows: list[tuple[str, object]]) -> None:
    """Key/value summary table — preferred over free-form Panel dumps."""
    t = report_table(title)
    t.add_column(i18n.t("th_field"), style="cyan", no_wrap=True)
    t.add_column(i18n.t("th_value"), overflow="fold")
    for k, v in rows:
        if v is None:
            continue
        t.add_row(str(k), str(v))
    if t.row_count:
        console.print(t)


def report_notes(notes: list | None, *, title: str | None = None) -> None:
    """Ordered notes table (deduped)."""
    seen: set[str] = set()
    clean: list[str] = []
    for n in notes or []:
        s = str(n).strip()
        if not s or s in seen:
            continue
        seen.add(s)
        clean.append(s)
    if not clean:
        return
    t = report_table(title or i18n.t("tbl_notes"))
    t.add_column("#", style="dim", width=4, justify="right")
    t.add_column(i18n.t("th_note"), overflow="fold")
    for i, n in enumerate(clean, 1):
        t.add_row(str(i), n)
    console.print(t)


def report_print(renderable) -> None:
    """Print a table/panel only inside an open REPORT fence."""
    if _phase != Phase.REPORT:
        # Ensure we never dump report tables into SCAN spinner
        if _phase == Phase.SCAN:
            scan_end()
        _phase_set_report()
    console.print(renderable)


def _phase_set_report() -> None:
    global _phase
    _phase = Phase.REPORT


def _menu_table(title_key: str) -> Table:
    return Table(
        box=box.ROUNDED,
        show_header=True,
        header_style="bold cyan",
        border_style="cyan",
        title=f"[bold cyan]{i18n.t(title_key)}[/bold cyan]",
        expand=True,
        pad_edge=True,
        padding=(0, 1),
        show_lines=False,
    )


def _menu_sep(table: Table) -> None:
    """Visual category separator row."""
    table.add_row(
        "",
        Text("─" * 14, style="dim magenta"),
        Text("─" * 36, style="dim"),
    )


def _menu_cat(table: Table, key: str, tip_key: str, *, first: bool = False) -> None:
    if not first:
        _menu_sep(table)
    table.add_row(
        "",
        Text(f"▸ {i18n.t(key)}", style="bold magenta"),
        Text(i18n.t(tip_key), style="dim"),
    )


def show_main_menu():
    """Investigation-first menu — contiguous 0–7."""
    table = _menu_table("menu_title")
    table.add_column("#", style="bold cyan", justify="right", width=3, no_wrap=True)
    table.add_column(i18n.t("col_module"), style="bold white", min_width=16, no_wrap=True)
    table.add_column(i18n.t("col_desc"), style="white", ratio=1, overflow="fold")

    def row(num: str, name_key: str, desc_key: str, *, hot: bool = False) -> None:
        name = i18n.t(name_key)
        if hot:
            table.add_row(
                f"[bold bright_green]{num}[/bold bright_green]",
                f"[bold bright_green]{name}[/bold bright_green]",
                f"[bright_green]★[/bright_green] {i18n.t(desc_key)}",
            )
        else:
            table.add_row(num, name, i18n.t(desc_key))

    _menu_cat(table, "cat_investigations", "cat_investigations_tip", first=True)
    row("1", "act_known", "menu_inv_1", hot=True)
    row("2", "act_discover", "menu_inv_2", hot=True)
    row("3", "act_monitor", "menu_inv_3", hot=True)
    _menu_cat(table, "cat_tools", "cat_tools_tip")
    row("4", "act_cases", "menu_inv_4")
    row("5", "act_advanced", "menu_inv_5")
    row("6", "act_guides", "menu_inv_6")
    row("7", "act_system", "menu_inv_7")
    _menu_sep(table)
    row("0", "act_exit", "menu_0")
    console.print(table)
    console.print(
        f"  [bold bright_green]{i18n.t('ui_default')}[/bold bright_green]\n"
        f"  [dim]{i18n.t('howto_title')}:[/dim] "
        f"[cyan]@user[/cyan] · [cyan]t.me/name[/cyan] · [cyan]t.me/+INVITE[/cyan] · "
        f"[cyan]'title'[/cyan] · [cyan]id[/cyan]\n"
        f"  [dim]{i18n.t('home_flow_hint')}[/dim]"
    )


def show_advanced_menu():
    """Raw module menu — contiguous 0–11."""
    table = _menu_table("adv_menu_title")
    table.add_column("#", style="bold cyan", justify="right", width=3, no_wrap=True)
    table.add_column(i18n.t("col_module"), style="bold white", min_width=14, no_wrap=True)
    table.add_column(i18n.t("col_desc"), style="white", ratio=1, overflow="fold")

    def row(num: str, name_key: str, desc_key: str) -> None:
        table.add_row(num, i18n.t(name_key), i18n.t(desc_key))

    _menu_cat(table, "cat_lookup", "cat_lookup_tip", first=True)
    row("1", "act_profile", "menu_1")
    row("2", "act_members", "menu_2")
    row("3", "act_messages", "menu_3")
    row("4", "act_media", "menu_4")
    _menu_cat(table, "cat_intel", "cat_intel_tip")
    row("5", "act_intel", "menu_5")
    row("6", "act_people", "menu_6")
    _menu_cat(table, "cat_pipeline", "cat_pipeline_tip")
    row("7", "act_cybercrime", "menu_7")
    row("8", "act_chain", "menu_8")
    row("9", "act_watchlist", "menu_9")
    row("10", "act_track", "menu_10")
    row("11", "act_pivot", "menu_15")
    _menu_sep(table)
    row("0", "act_back", "menu_back")
    console.print(table)


def show_system_menu():
    """System menu — contiguous 0–5."""
    table = _menu_table("sys_menu_title")
    table.add_column("#", style="bold cyan", justify="right", width=3, no_wrap=True)
    table.add_column(i18n.t("col_module"), style="bold white", min_width=16, no_wrap=True)
    table.add_column(i18n.t("col_desc"), style="white", ratio=1, overflow="fold")

    _menu_cat(table, "cat_system", "cat_system_tip", first=True)
    table.add_row("1", i18n.t("act_test"), i18n.t("menu_11"))
    table.add_row("2", i18n.t("act_config"), i18n.t("menu_12"))
    table.add_row("3", i18n.t("act_language"), i18n.t("menu_13"))
    table.add_row("4", i18n.t("act_credits"), i18n.t("menu_14"))
    table.add_row("5", i18n.t("act_session_reclaim"), i18n.t("menu_16"))
    _menu_sep(table)
    table.add_row("0", i18n.t("act_back"), i18n.t("menu_back"))
    console.print(table)






def prompt_choice(
    label: str | None = None,
    *,
    choices: list[str],
    default: str = "1",
    guide_text: str | None = None,
) -> str:
    """Numbered/menu choice with magenta guide."""
    text = label or i18n.t("choose_option")
    g = guide(guide_text or i18n.t("guide_menu"))
    return click.prompt(
        f"\n{text} {g}",
        type=click.Choice(choices, case_sensitive=False),
        default=default,
        show_choices=False,
        show_default=False,
    )


def prompt_str(
    label: str,
    *,
    default: str | None = None,
    show_default: bool = False,
    empty_hint: str | None = None,
) -> str:
    """String prompt with optional magenta empty/default guide."""
    parts = [label]
    if empty_hint:
        parts.append(guide(empty_hint))
    elif default is not None and show_default:
        parts.append(guide(i18n.t("default_guide", val=default)))
    prompt_text = " ".join(parts)
    kwargs = {"type": str, "show_default": False}
    if default is not None:
        kwargs["default"] = default
    else:
        kwargs["default"] = ""
    return click.prompt(prompt_text, **kwargs).strip().strip('"').strip("'")


def prompt_target(example: str | None = None) -> str:
    tip(i18n.t("target_formats", fmt=PLACEHOLDERS()["target"]))
    if example:
        tip(i18n.t("target_example", ex=example))
    return prompt_str(i18n.t("target_label"), default="", empty_hint=guide("<required>"))


def prompt_target_gated(
    example: str | None = None,
    *,
    max_attempts: int = 3,
) -> str | None:
    """Ask for a target; reject invalid input without starting any search.

    Returns cleaned target, or ``None`` if the user failed all attempts / cancelled.
    """
    from modules.input_gate import validate_target

    tip(i18n.t("target_formats", fmt=PLACEHOLDERS()["target"]))
    if example:
        tip(i18n.t("target_example", ex=example))
    tip(i18n.t("input_gate_hint"))

    for attempt in range(1, max_attempts + 1):
        raw = prompt_str(
            i18n.t("target_label"),
            default="",
            empty_hint=guide(i18n.t("input_cancel_hint")),
        )
        if not raw:
            warn(i18n.t("input_cancelled"))
            return None
        result = validate_target(raw)
        if result.ok and result.value:
            ok(i18n.t("input_target_ok", target=str(result.value)))
            return str(result.value)
        err(result.error or i18n.t("input_target_bad"))
        if attempt < max_attempts:
            tip(i18n.t("input_retry", n=max_attempts - attempt))
    err(i18n.t("input_abort_search"))
    return None


def prompt_pack_gated(
    label: str | None = None,
    *,
    default: str = "fraud",
    max_attempts: int = 3,
) -> str | None:
    """Validate cybercrime pack name; do not fall back silently."""
    from modules.input_gate import validate_pack

    for attempt in range(1, max_attempts + 1):
        raw = prompt_str(
            label or i18n.t("chain_pack"),
            default=default,
            show_default=True,
        )
        result = validate_pack(raw or default)
        if result.ok and result.value:
            return str(result.value)
        err(result.error or i18n.t("input_pack_bad"))
        if attempt < max_attempts:
            tip(i18n.t("input_retry", n=max_attempts - attempt))
    err(i18n.t("input_abort_search"))
    return None


def prompt_int_gated(
    label: str,
    default: int,
    *,
    minimum: int = 1,
    maximum: int = 10_000,
    field: str = "number",
    max_attempts: int = 3,
) -> int | None:
    """Integer prompt with range check — rejects out-of-range before run."""
    from modules.input_gate import validate_int

    for attempt in range(1, max_attempts + 1):
        raw = prompt_str(
            label,
            default=str(default),
            show_default=True,
            empty_hint=guide(i18n.t("default_guide", val=default)),
        )
        result = validate_int(
            raw if raw != "" else default,
            field=field,
            minimum=minimum,
            maximum=maximum,
            default=default,
        )
        if result.ok and result.value is not None:
            return int(result.value)
        err(result.error or i18n.t("input_int_bad"))
        if attempt < max_attempts:
            tip(i18n.t("input_retry", n=max_attempts - attempt))
    err(i18n.t("input_abort_search"))
    return None


def prompt_yes_no(question: str, *, default: bool = False) -> bool:
    """Yes/no prompt with high-visibility [y/N] guide (magenta/violet)."""
    g = guide("[Y/n]" if default else "[y/N]")
    while True:
        raw = click.prompt(
            f"{question} {g}",
            default="",
            show_default=False,
            type=str,
        ).strip().lower()
        if raw == "":
            return default
        if raw in ("y", "yes", "s", "si", "sí"):
            return True
        if raw in ("n", "no"):
            return False
        console.print(click.style(i18n.t("type_yn"), fg="red", bold=True))


def prompt_int(label: str, default: int) -> int:
    g = guide(i18n.t("default_guide", val=default))
    return click.prompt(
        f"{label} {g}",
        type=int,
        default=default,
        show_default=False,
    )


def ask_join_if_needed(target: str) -> bool:
    if "t.me/+" in target or target.startswith("+"):
        return prompt_yes_no(i18n.t("join_invite"), default=True)
    return False


def show_env_status():
    """Show masked current .env configuration."""
    import config

    cfg = config.reload_config()
    table = Table(
        title=i18n.t("config_title", path=cfg["env_path"]),
        box=box.ROUNDED,
        border_style="cyan",
    )
    table.add_column(i18n.t("config_key"), style="bold cyan")
    table.add_column(i18n.t("config_value"), style="white")
    table.add_row("API_ID", str(cfg["API_ID"] or i18n.t("config_unset")))
    table.add_row("API_HASH", config.mask_secret(cfg["API_HASH"]))
    table.add_row("PHONE", cfg["PHONE"] or i18n.t("config_unset"))
    table.add_row("SESSION_NAME", cfg["SESSION_NAME"] or i18n.t("config_unset"))
    table.add_row("LANGUAGE", cfg.get("LANGUAGE") or "en")
    table.add_row(
        i18n.t("config_status"),
        f"[green]{i18n.t('config_ok')}[/green]"
        if cfg["configured"]
        else f"[red]{i18n.t('config_bad')}[/red]",
    )
    console.print(table)
    tip("API credentials: https://my.telegram.org/apps")


def configure_env_wizard() -> bool:
    """Interactive .env setup from the menu. Returns True if saved."""
    import config

    section("CONFIG .ENV", i18n.t("config_env_sub"))
    show_env_status()

    current = config.read_env_file()
    tip(i18n.t("config_keep_tip") + " " + guide(i18n.t("empty_keep")))

    api_id = prompt_str(
        "API_ID",
        default=current.get("API_ID", ""),
        show_default=bool(current.get("API_ID")),
        empty_hint=guide(i18n.t("empty_keep")) if current.get("API_ID") else None,
    )
    api_hash = prompt_str(
        "API_HASH",
        default=current.get("API_HASH", ""),
        empty_hint=guide(i18n.t("empty_keep")) if current.get("API_HASH") else None,
    )
    phone = prompt_str(
        i18n.t("phone_prompt"),
        default=current.get("PHONE", ""),
        show_default=bool(current.get("PHONE")),
        empty_hint=guide(i18n.t("empty_keep")) if current.get("PHONE") else None,
    )
    session = prompt_str(
        "SESSION_NAME",
        default=current.get("SESSION_NAME", "punkgram-session"),
        show_default=True,
    )
    lang = prompt_str(
        "LANGUAGE",
        default=current.get("LANGUAGE", config.LANGUAGE or "en"),
        show_default=True,
        empty_hint=guide("[en|it]"),
    ).lower()
    if lang not in ("en", "it"):
        lang = "en"

    if not api_id.isdigit():
        err(i18n.t("api_id_num"))
        return False
    if len(api_hash) < 16:
        err(i18n.t("api_hash_short"))
        return False
    if not phone.startswith("+") or len(phone) < 8:
        err(i18n.t("phone_fmt"))
        return False

    values = {
        **current,
        "API_ID": api_id,
        "API_HASH": api_hash,
        "PHONE": phone,
        "SESSION_NAME": session or "osint_session",
        "LANGUAGE": lang,
    }

    console.print(
        Panel(
            f"API_ID={api_id}\n"
            f"API_HASH={config.mask_secret(api_hash)}\n"
            f"PHONE={phone}\n"
            f"SESSION_NAME={values['SESSION_NAME']}\n"
            f"LANGUAGE={lang}\n"
            f"File → {config.ENV_PATH}",
            title=i18n.t("config_confirm"),
            border_style="yellow",
        )
    )
    if not prompt_yes_no(i18n.t("config_save"), default=True):
        tip(i18n.t("config_cancel"))
        return False

    path = config.write_env_file(values)
    ok(i18n.t("config_updated", path=path))
    show_env_status()
    tip(i18n.t("config_test_tip"))
    return True


def configure_language_wizard() -> str:
    """Switch UI language and persist to .env."""
    import config

    section(i18n.t("lang_title"), i18n.t("lang_sub"))
    tip(i18n.t("lang_current", lang=i18n.get_lang()))
    lang = prompt_str(
        i18n.t("lang_choose"),
        default=i18n.get_lang(),
        show_default=True,
        empty_hint=guide("[en|it]"),
    ).lower()
    if lang not in ("en", "it"):
        lang = "en"
    i18n.set_lang(lang)
    current = config.read_env_file()
    current["LANGUAGE"] = lang
    # Keep credentials if present
    if not current.get("SESSION_NAME"):
        current["SESSION_NAME"] = config.SESSION_NAME or "osint_session"
    config.write_env_file(current)
    ok(i18n.t("lang_saved", lang=lang))
    return lang


def maybe_save_json(
    data,
    default_out: str,
    output=None,
    force_save=False,
    no_save=False,
    *,
    kind: str | None = None,
    slug: str | None = None,
) -> bool:
    import utils
    from pathlib import Path

    # Prefer active investigation session under output/session/
    path = output or default_out
    session_bound = False
    if not output:
        try:
            from modules import inv_session

            if inv_session.get_active_id():
                stem = Path(default_out).stem
                k = kind or stem.split("_")[0] or "report"
                path = str(inv_session.propose_report_path(k, slug=slug or stem))
                session_bound = True
        except Exception:
            path = output or default_out

    rule(f"[dim]{i18n.t('save_report')}[/dim]", style="dim")
    tip(i18n.t("path_proposed", path=path))
    if no_save:
        tip(i18n.t("json_nosave"))
        return False

    def _after_save(saved_path: str) -> None:
        if session_bound or "output/session/" in str(saved_path).replace("\\", "/"):
            try:
                from modules import inv_session

                sid = inv_session.get_active_id()
                if sid:
                    p = Path(saved_path)
                    try:
                        rel = str(
                            p.resolve().relative_to(inv_session.session_path(sid).resolve())
                        )
                    except Exception:
                        rel = str(p)
                    inv_session.catalog_add(
                        kind or "report",
                        rel,
                        title=Path(saved_path).name,
                        session_id=sid,
                    )
            except Exception:
                pass
        try:
            from modules.graph_export import maybe_export_graph

            html_path = maybe_export_graph(data, saved_path)
            if html_path:
                announce_graph(html_path)
        except Exception as e:
            tip(f"graph export skipped: {type(e).__name__}: {e}")

    do_write = False
    if force_save or output:
        do_write = True
    elif session_bound:
        do_write = prompt_yes_no(i18n.t("save_json", path=path), default=True)
    else:
        do_write = prompt_yes_no(i18n.t("save_json", path=path), default=False)

    if do_write:
        # Re-allocate under lock so preview (--no-save / decline) never burns seq
        if session_bound and not output:
            try:
                from modules import inv_session

                stem = Path(default_out).stem
                k = kind or stem.split("_")[0] or "report"
                path = str(
                    inv_session.allocate_report_path(k, slug=slug or stem)
                )
            except Exception:
                pass
        utils.save_json(data, path)
        ok(i18n.t("json_saved", path=path))
        _after_save(path)
        blank(1)
        return True

    tip(i18n.t("json_skipped"))
    blank(1)
    return False


async def offer_channel_intel(
    client,
    target: str,
    *,
    join_invite: bool = False,
    intel_limit: int = 200,
    linked_member_limit: int = 200,
    output=None,
    force_save: bool = False,
    no_save: bool = False,
    default_yes: bool = False,
    slug: str = "target",
):
    from modules.channel_intel import gather_channel_intel, display_channel_intel

    section(i18n.t("offer_intel"), i18n.t("offer_intel_sub"))
    tip(PLACEHOLDERS()["intel"])

    if not prompt_yes_no(i18n.t("offer_intel_ask"), default=default_yes):
        tip(i18n.t("offer_intel_skip"))
        return None

    step(1, 2, "channel-intel…")
    report = await gather_channel_intel(
        client,
        target,
        join_invite=join_invite,
        message_limit=intel_limit,
        linked_member_limit=linked_member_limit,
    )
    step(2, 2, "channel-intel report")
    display_channel_intel(report)
    maybe_save_json(
        report,
        f"output/channel_intel_{slug}.json",
        output=output,
        force_save=force_save,
        no_save=no_save,
    )
    return report


async def offer_people_hunt(
    client,
    target: str,
    *,
    join_invite: bool = False,
    message_limit: int = 150,
    alphabet: bool = True,
    enrich: bool = True,
    output=None,
    force_save: bool = False,
    no_save: bool = False,
    default_yes: bool = False,
    slug: str = "target",
):
    from modules.people_hunt import gather_people_hunt, display_people_hunt

    section(i18n.t("offer_people"), i18n.t("offer_people_sub"))
    tip(PLACEHOLDERS()["people"])

    if not prompt_yes_no(i18n.t("offer_people_ask"), default=default_yes):
        tip(i18n.t("offer_people_skip"))
        return None

    step(1, 2, "people-hunt…")
    report = await gather_people_hunt(
        client,
        target,
        join_invite=join_invite,
        message_limit=message_limit,
        alphabet=alphabet,
        enrich=enrich,
    )
    step(2, 2, "people-hunt report")
    display_people_hunt(report)
    maybe_save_json(
        report,
        f"output/people_hunt_{slug}.json",
        output=output,
        force_save=force_save,
        no_save=no_save,
    )
    return report
