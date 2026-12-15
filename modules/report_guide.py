"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Plain-language legends for terminal reports — for operators who are not
Telegram API experts (LE / analysts).
"""
from __future__ import annotations

from rich.panel import Panel

import i18n
import ui


# Source codes → human meaning (IT/EN via i18n keys)
SOURCE_KEYS = {
    "invite_peek": "src_invite_peek",
    "admins_filter": "src_admins",
    "bots_filter": "src_bots",
    "alphabet_search": "src_alphabet",
    "contacts_search": "src_contacts",
    "mention": "src_mention",
    "mention_id": "src_mention",
    "mentions": "src_mention",
    "reactions": "src_reactions",
    "forwards": "src_forwards",
    "get_participant": "src_participant",
    "homonym": "src_homonym",
    "replies": "src_replies",
    "pivot": "src_pivot",
    "members": "src_members",
    "linked_discussion": "src_linked",
}


def _source_tokens(person: dict) -> set[str]:
    """Normalize 'mention:@foo' / 'contacts_search:X' → base tokens."""
    raw = list(person.get("sources") or [])
    if person.get("source"):
        raw.append(person["source"])
    out: set[str] = set()
    for s in raw:
        if not s:
            continue
        s = str(s)
        out.add(s)
        base = s.split(":", 1)[0].strip().lower()
        if base:
            out.add(base)
        # mention:@+contacts_fallback → mention
        if base.startswith("mention"):
            out.add("mention")
    return out


def confidence_of(person: dict) -> str:
    role = person.get("role") or ""
    memb = person.get("membership") or ""
    sources = _source_tokens(person)
    if role in ("creator", "admin") or memb == "confirmed":
        return "high"
    if "linked_discussion" in sources:
        # Linked megagroup roster is a strong path on broadcast channels
        if role in ("creator", "admin", "member") or memb == "confirmed":
            return "high"
        return "medium"
    if sources & {
        "mention",
        "mention_id",
        "mention_@",
        "invite_peek",
        "forwards",
        "reactions",
        "get_participant",
        "admins_filter",
        "bots_filter",
        "linked_discussion",
        "mentions_filter",
        "recent_filter",
        "contacts_filter",
        "msg_search",
    }:
        return "medium"
    return "low"


def confidence_label(level: str) -> str:
    return i18n.t(f"conf_{level}")


def membership_label(memb: str | None) -> str:
    if not memb:
        return i18n.t("memb_unknown")
    key = {
        "confirmed": "memb_confirmed",
        "unconfirmed": "memb_unconfirmed",
        "false": "memb_false",
    }.get(memb, "memb_unknown")
    return i18n.t(key)


def source_label(src: str) -> str:
    s = str(src or "")
    base = s.split(":", 1)[0].strip().lower()
    if base.startswith("mention"):
        base = "mention"
    key = SOURCE_KEYS.get(s) or SOURCE_KEYS.get(base)
    if key:
        return i18n.t(key)
    return s[:40]


def print_howto(kind: str) -> None:
    """Print a 'how to read this report' panel before tables."""
    title = i18n.t("howto_report_title")
    body = i18n.t(f"howto_{kind}")
    next_step = i18n.t(f"howto_{kind}_next")
    text = f"[bold]{body}[/bold]\n\n[cyan]→ {next_step}[/cyan]"
    ui.console.print(Panel(text, title=title, border_style="bright_blue", padding=(1, 2)))


def print_legend_people() -> None:
    """Legend for people-hunt columns / confidence."""
    lines = [
        f"[green]✔[/green] {i18n.t('memb_confirmed')}  ·  "
        f"[yellow]?[/yellow] {i18n.t('memb_unconfirmed')}  ·  "
        f"[red]✖[/red] {i18n.t('memb_false')}",
        f"[bold]{i18n.t('conf_high')}[/bold] = {i18n.t('conf_high_hint')}",
        f"[bold]{i18n.t('conf_medium')}[/bold] = {i18n.t('conf_medium_hint')}",
        f"[bold]{i18n.t('conf_low')}[/bold] = {i18n.t('conf_low_hint')}",
        i18n.t("legend_sources_hint"),
    ]
    ui.console.print(
        Panel("\n".join(lines), title=i18n.t("legend_title"), border_style="dim", padding=(0, 1))
    )


def summarize_people(people: list[dict]) -> dict:
    high = med = low = confirmed = 0
    for p in people:
        c = confidence_of(p)
        if c == "high":
            high += 1
        elif c == "medium":
            med += 1
        else:
            low += 1
        if p.get("membership") == "confirmed" or p.get("role") in ("creator", "admin"):
            confirmed += 1
    return {
        "total": len(people),
        "high": high,
        "medium": med,
        "low": low,
        "confirmed": confirmed,
    }


def print_people_summary(people: list[dict]) -> None:
    s = summarize_people(people)
    ui.console.print(
        Panel(
            i18n.t(
                "people_summary",
                total=s["total"],
                high=s["high"],
                medium=s["medium"],
                low=s["low"],
                confirmed=s["confirmed"],
            ),
            title=i18n.t("summary_title"),
            border_style="green",
        )
    )
