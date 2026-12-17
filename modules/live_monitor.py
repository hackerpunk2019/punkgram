"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Live monitoring + bulk keyword search across many Telegram channels.

  • bulk_keyword_search  — messages.Search over a LIST of channels for keywords
                           → single aggregated report (who/where/when).
  • live_monitor         — events.NewMessage handler on a channel list for a
                           bounded duration → captured keyword hits report.

Authorized lab / threat-intel use only.
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime
from typing import Any

from telethon import TelegramClient, events
from telethon.errors import FloodWaitError
from telethon.tl.functions.messages import SearchRequest
from telethon.tl.types import InputMessagesFilterEmpty, User

import i18n
import ui
from client import resolve_entity


def _match_any(text: str, keywords: list[str]) -> list[str]:
    low = (text or "").lower()
    return [k for k in keywords if k.lower() in low]


async def bulk_keyword_search(
    client: TelegramClient,
    targets: list[str],
    keywords: list[str],
    *,
    per_query_limit: int = 30,
    join_invite: bool = False,
) -> dict[str, Any]:
    """Run messages.Search for each keyword across each channel in `targets`."""
    scraped_at = datetime.utcnow().isoformat() + "Z"
    report: dict[str, Any] = {
        "scraped_at": scraped_at,
        "targets": targets,
        "keywords": keywords,
        "hits": [],
        "per_channel": {},
        "errors": [],
    }
    for tgt in targets:
        try:
            entity = await resolve_entity(client, tgt, join_invite=join_invite)
        except Exception as e:
            report["errors"].append(f"{tgt}: resolve {type(e).__name__}: {e}")
            continue
        peer = await client.get_input_entity(entity)
        ch_hits = 0
        for kw in keywords:
            try:
                res = await client(
                    SearchRequest(
                        peer=peer,
                        q=kw,
                        filter=InputMessagesFilterEmpty(),
                        min_date=None,
                        max_date=None,
                        offset_id=0,
                        add_offset=0,
                        limit=per_query_limit,
                        max_id=0,
                        min_id=0,
                        hash=0,
                        from_id=None,
                        top_msg_id=None,
                    )
                )
            except FloodWaitError as e:
                report["errors"].append(f"{tgt}/{kw}: FloodWait {e.seconds}s — aborted")
                break
            except Exception as e:
                report["errors"].append(f"{tgt}/{kw}: {type(e).__name__}: {e}")
                continue
            for msg in getattr(res, "messages", None) or []:
                text = getattr(msg, "message", "") or ""
                report["hits"].append(
                    {
                        "channel": getattr(entity, "username", None) or getattr(entity, "title", None) or tgt,
                        "channel_id": getattr(entity, "id", None),
                        "keyword": kw,
                        "message_id": getattr(msg, "id", None),
                        "date": getattr(msg, "date", None).isoformat() if getattr(msg, "date", None) else None,
                        "sender_id": getattr(msg, "sender_id", None),
                        "text": text[:200].replace("\n", " "),
                    }
                )
                ch_hits += 1
            await asyncio.sleep(0.25)
        report["per_channel"][str(tgt)] = ch_hits
    report["hits"].sort(key=lambda h: str(h.get("date") or ""), reverse=True)
    return report


def display_bulk_search(report: dict) -> None:
    ui.report_begin(
        i18n.t("rpt_bulk_search"),
        subtitle=f"{len(report.get('targets') or [])} channels · {len(report.get('keywords') or [])} kw",
        kind="bulk",
    )
    ui.report_kv(
        i18n.t("tbl_summary"),
        [
            ("channels", len(report.get("targets") or [])),
            ("keywords", ", ".join(report.get("keywords") or [])),
            ("hits", len(report.get("hits") or [])),
            ("errors", len(report.get("errors") or []) or None),
        ],
    )
    hits = report.get("hits") or []
    if hits:
        t = ui.report_table(i18n.t("tbl_bulk_hits"))
        t.add_column("#", style="dim", justify="right", width=4)
        t.add_column(i18n.t("th_date"), width=20)
        t.add_column("channel", style="green")
        t.add_column("kw", style="magenta")
        t.add_column(i18n.t("th_msg_id"), style="cyan", width=8)
        t.add_column(i18n.t("th_text"), overflow="fold")
        for i, h in enumerate(hits[:50], 1):
            t.add_row(
                str(i),
                str(h.get("date") or "-")[:19],
                str(h.get("channel") or "-")[:20],
                str(h.get("keyword") or "-")[:14],
                str(h.get("message_id") or "-"),
                str(h.get("text") or "-")[:70],
            )
        ui.report_print(t)
    if report.get("errors"):
        ui.report_notes(report["errors"][:8])
    ui.report_end()


async def live_monitor(
    client: TelegramClient,
    targets: list[str],
    keywords: list[str],
    *,
    duration_s: int = 120,
    join_invite: bool = False,
) -> dict[str, Any]:
    """Attach NewMessage handler on `targets`; capture keyword hits for duration_s."""
    scraped_at = datetime.utcnow().isoformat() + "Z"
    report: dict[str, Any] = {
        "scraped_at": scraped_at,
        "targets": targets,
        "keywords": keywords,
        "duration_s": duration_s,
        "hits": [],
        "errors": [],
    }
    entities = []
    for tgt in targets:
        try:
            entities.append(await resolve_entity(client, tgt, join_invite=join_invite))
        except Exception as e:
            report["errors"].append(f"{tgt}: resolve {type(e).__name__}: {e}")
    if not entities:
        report["errors"].append("no resolvable targets")
        return report

    kw_low = [k.lower() for k in keywords]

    async def _handler(event):
        text = event.raw_text or ""
        matched = _match_any(text, kw_low) if kw_low else ["*"]
        if not matched:
            return
        try:
            chat = await event.get_chat()
        except Exception:
            chat = None
        report["hits"].append(
            {
                "channel": getattr(chat, "username", None) or getattr(chat, "title", None),
                "channel_id": getattr(chat, "id", None),
                "message_id": event.id,
                "date": datetime.utcnow().isoformat() + "Z",
                "sender_id": getattr(event, "sender_id", None),
                "matched": matched,
                "text": text[:200].replace("\n", " "),
            }
        )
        ui.scan_log(f"LIVE hit: {matched} in {getattr(chat, 'title', '?')}")

    client.add_event_handler(_handler, events.NewMessage(chats=entities))
    ui.progress(f"Live monitor {len(entities)} channels for {duration_s}s…")
    try:
        await asyncio.sleep(max(1, duration_s))
    finally:
        client.remove_event_handler(_handler)
    return report


def display_live_monitor(report: dict) -> None:
    ui.report_begin(
        i18n.t("rpt_live_monitor"),
        subtitle=f"{len(report.get('targets') or [])} channels · {report.get('duration_s')}s",
        kind="monitor",
    )
    ui.report_kv(
        i18n.t("tbl_summary"),
        [
            ("channels", len(report.get("targets") or [])),
            ("keywords", ", ".join(report.get("keywords") or []) or "(all)"),
            ("duration_s", report.get("duration_s")),
            ("hits", len(report.get("hits") or [])),
        ],
    )
    hits = report.get("hits") or []
    if hits:
        t = ui.report_table(i18n.t("tbl_bulk_hits"))
        t.add_column("#", style="dim", justify="right", width=4)
        t.add_column(i18n.t("th_date"), width=20)
        t.add_column("channel", style="green")
        t.add_column(i18n.t("th_msg_id"), style="cyan", width=8)
        t.add_column(i18n.t("th_text"), overflow="fold")
        for i, h in enumerate(hits[:50], 1):
            t.add_row(
                str(i),
                str(h.get("date") or "-")[:19],
                str(h.get("channel") or "-")[:20],
                str(h.get("message_id") or "-"),
                str(h.get("text") or "-")[:70],
            )
        ui.report_print(t)
    if report.get("errors"):
        ui.report_notes(report["errors"][:8])
    ui.report_end()
