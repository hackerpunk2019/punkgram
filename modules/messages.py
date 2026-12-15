"""Credits: @hackerpunk2019 — PhD Curzi Fernando L."""
import asyncio
from datetime import datetime

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich import box
from telethon import TelegramClient
from telethon.errors import FloodWaitError

from client import resolve_entity
import i18n
import ui

console = Console()


def _parse_forward(fwd) -> dict | None:
    if not fwd:
        return None
    return {
        "from_id": getattr(getattr(fwd, "from_id", None), "user_id", None)
        or getattr(getattr(fwd, "from_id", None), "channel_id", None),
        "from_name": getattr(fwd, "from_name", None),
        "date": fwd.date.isoformat() if getattr(fwd, "date", None) else None,
        "channel_post": getattr(fwd, "channel_post", None),
        "post_author": getattr(fwd, "post_author", None),
    }


def _parse_media(media) -> dict | None:
    if not media:
        return None
    return {
        "type": type(media).__name__,
        "document_id": getattr(getattr(media, "document", None), "id", None),
        "photo_id": getattr(getattr(media, "photo", None), "id", None),
        "mime_type": getattr(getattr(media, "document", None), "mime_type", None),
        "size": getattr(getattr(media, "document", None), "size", None),
    }


def serializable_messages(messages: list[dict]) -> list[dict]:
    """Strip in-memory Telethon objects before JSON/DB persistence."""
    return [{k: v for k, v in m.items() if k != "_raw_msg"} for m in messages]


def display_messages(target: str, messages: list[dict], preview: int = 30):
    """Messages report — ordered summary + table (newest-first as scraped)."""
    ui.report_begin(i18n.t("rpt_messages"), subtitle=str(target), kind="messages")
    if not messages:
        ui.report_notes(["Nessun messaggio da mostrare."])
        ui.report_end()
        return

    with_media = sum(1 for m in messages if m.get("has_media"))
    forwarded = sum(1 for m in messages if m.get("is_forwarded"))
    pinned = sum(1 for m in messages if m.get("pinned"))
    total_views = sum(int(m.get("views") or 0) for m in messages)

    ui.report_kv(
        i18n.t("tbl_summary"),
        [
            ("Target", target),
            ("Total", len(messages)),
            ("Media", with_media),
            ("Forwarded", forwarded),
            ("Pinned", pinned),
            ("Views sum", total_views),
        ],
    )

    table = ui.report_table(
        f"{i18n.t('tbl_messages')} ({min(preview, len(messages))}/{len(messages)})"
    )
    table.add_column("#", style="dim", width=4, justify="right")
    table.add_column(i18n.t("th_id"), style="cyan", width=8)
    table.add_column(i18n.t("th_date"), style="dim", width=20)
    table.add_column(i18n.t("th_sender"), style="green", width=16)
    table.add_column(i18n.t("th_views"), justify="right", width=6)
    table.add_column(i18n.t("th_flags"), width=10)
    table.add_column(i18n.t("th_text"), style="white")

    for i, m in enumerate(messages[:preview], 1):
        sender = (
            f"@{m['sender_username']}"
            if m.get("sender_username")
            else str(m.get("sender_id") or "-")
        )
        flags = []
        if m.get("has_media"):
            flags.append("media")
        if m.get("is_forwarded"):
            flags.append("fwd")
        if m.get("pinned"):
            flags.append("pin")
        text = (m.get("text") or "").replace("\n", " ")
        if len(text) > 80:
            text = text[:77] + "..."
        table.add_row(
            str(i),
            str(m.get("message_id", "")),
            str(m.get("date") or "-")[:19],
            sender[:16],
            str(m.get("views") or 0),
            ",".join(flags) or "-",
            text or "-",
        )

    ui.report_print(table)
    if len(messages) > preview:
        ui.report_notes(
            [
                f"… altri {len(messages) - preview} messaggi non mostrati "
                "(aumenta --preview o salva JSON)."
            ]
        )
    ui.report_end()


async def scrape_messages(
    client: TelegramClient,
    target: str,
    keyword: str = None,
    since: datetime = None,
    until: datetime = None,
    limit: int = 1000,
    join_invite: bool = False,
) -> list[dict]:
    """Scrape messages with optional keyword/date filters."""
    try:
        entity = await resolve_entity(client, target, join_invite=join_invite)
    except Exception as e:
        ui.err(f"Failed to access {target}: {e}")
        return []

    messages: list[dict] = []
    count = 0
    scraped_at = datetime.utcnow().isoformat() + "Z"
    kw = keyword.lower() if keyword else None

    ui.progress(f"Scraping messages… 0/{limit}")
    try:
        async for msg in client.iter_messages(entity, limit=None):
            if count >= limit:
                break
            if since and msg.date and msg.date.replace(tzinfo=None) < since:
                break
            if until and msg.date and msg.date.replace(tzinfo=None) > until:
                continue

            text = msg.message or ""
            if kw and kw not in text.lower():
                continue

            messages.append(
                {
                    "message_id": msg.id,
                    "source_target": target,
                    "date": msg.date.isoformat() if msg.date else None,
                    "sender_id": msg.sender_id,
                    "sender_username": (
                        getattr(msg.sender, "username", None) if msg.sender else None
                    ),
                    "text": text[:500] + ("..." if len(text) > 500 else ""),
                    "views": getattr(msg, "views", 0) or 0,
                    "forwards": getattr(msg, "forwards", 0) or 0,
                    "is_forwarded": msg.forward is not None,
                    "forward_info": _parse_forward(msg.forward),
                    "media": _parse_media(msg.media),
                    "has_media": msg.media is not None,
                    "pinned": bool(getattr(msg, "pinned", False)),
                    "scraped_at": scraped_at,
                    "_raw_msg": msg,  # in-memory only for media downloads
                }
            )
            count += 1
            if count == 1 or count % 10 == 0 or count >= limit:
                ui.progress(f"Scraping messages… {count}/{limit}")
            await asyncio.sleep(0.08)
    except FloodWaitError as e:
        ui.scan_log(
            f"FloodWait {e.seconds}s su messages — stop "
            f"(raccolti {len(messages)}; no sleep-loop)"
        )

    ui.progress(f"Collected {len(messages)} messages from {target}")
    return messages
