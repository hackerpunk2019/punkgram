"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Advanced intel for broadcast / restricted channels where member lists are hidden.

When GetParticipants fails (ChatAdminRequired / can_view_participants=False),
this module gathers pivot intelligence:
  - full channel metadata
  - linked discussion group (+ optional member scrape there)
  - t.me / invite / bot / @mention pivots from about + recent posts
  - post_author signatures, forward origins
  - related dialogs already visible to the session
"""

from __future__ import annotations

import asyncio
import re
from collections import Counter
from datetime import datetime
from urllib.parse import urlparse, parse_qs

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich import box
from telethon import TelegramClient
from telethon.tl.functions.channels import GetFullChannelRequest
from telethon.tl.types import (
    Channel,
    MessageEntityMention,
    MessageEntityMentionName,
    MessageEntityTextUrl,
    MessageEntityUrl,
)

from client import resolve_entity

import i18n
import ui
from modules.channel_geo import apply_geo_to_channel


def _geo_kv(ch: dict) -> str | None:
    from modules.channel_geo import format_geo_label

    if not ch.get("geo"):
        apply_geo_to_channel(ch)
    return format_geo_label(ch)

console = Console()

TME_RE = re.compile(
    r"(?:https?://)?(?:www\.)?t\.me/([A-Za-z0-9_+/=.-]+(?:\?[^\s]*)?)",
    re.I,
)
AT_RE = re.compile(r"(?<![A-Za-z0-9_])@([A-Za-z][A-Za-z0-9_]{3,})")
URL_RE = re.compile(r"https?://[^\s<>\"']+", re.I)


def _uniq(seq: list) -> list:
    out, seen = [], set()
    for x in seq:
        key = x if not isinstance(x, dict) else tuple(sorted(x.items()))
        if key in seen:
            continue
        seen.add(key)
        out.append(x)
    return out


def _classify_tme(path: str) -> dict:
    """Classify a t.me path into username / invite / bot-deep-link / other."""
    path = path.strip().strip("/")
    low = path.lower()
    if low.startswith("+") or low.startswith("joinchat/"):
        return {"kind": "invite", "value": f"https://t.me/{path}", "raw": path}
    if "?" in path and ("start=" in path or "startapp=" in path):
        user = path.split("?")[0]
        qs = parse_qs(urlparse("https://t.me/" + path).query)
        return {
            "kind": "bot_deeplink",
            "value": f"@{user.lstrip('@')}",
            "username": user.split("/")[0],
            "start": (qs.get("start") or qs.get("startapp") or [None])[0],
            "raw": path,
        }
    user = path.split("/")[0].split("?")[0]
    if user.lower() in ("addstickers", "addemoji", "share", "socks", "proxy"):
        return {"kind": "special", "value": path, "raw": path}
    return {"kind": "username", "value": f"@{user.lstrip('@')}", "username": user, "raw": path}


def extract_pivots_from_text(text: str) -> list[dict]:
    if not text:
        return []
    pivots = []
    for m in TME_RE.finditer(text):
        pivots.append(_classify_tme(m.group(1)))
    for m in AT_RE.finditer(text):
        pivots.append({"kind": "mention", "value": f"@{m.group(1)}", "username": m.group(1)})
    for m in URL_RE.finditer(text):
        url = m.group(0).rstrip(").,;]")
        if "t.me/" in url.lower():
            continue
        pivots.append({"kind": "url", "value": url})
    return pivots


async def _harvest_message_intel(
    client: TelegramClient,
    entity,
    *,
    limit: int = 200,
) -> dict:
    senders: Counter = Counter()
    authors: Counter = Counter()
    forwards: Counter = Counter()
    pivots: list[dict] = []
    sample_posts: list[dict] = []

    count = 0
    async for msg in client.iter_messages(entity, limit=limit):
        count += 1
        senders[str(msg.sender_id)] += 1

        if getattr(msg, "post_author", None):
            authors[msg.post_author] += 1

        if msg.forward:
            fwd_id = getattr(msg.forward, "from_id", None)
            forwards[str(fwd_id)] += 1
            if getattr(msg.forward, "from_name", None):
                forwards[f"name:{msg.forward.from_name}"] += 1
            if getattr(msg.forward, "channel_post", None):
                forwards[f"channel_post:{msg.forward.channel_post}"] += 1

        text = msg.message or ""
        pivots.extend(extract_pivots_from_text(text))

        if msg.entities:
            for ent in msg.entities:
                if isinstance(ent, MessageEntityMention):
                    token = text[ent.offset : ent.offset + ent.length]
                    pivots.append({"kind": "mention", "value": token})
                elif isinstance(ent, MessageEntityMentionName):
                    pivots.append(
                        {"kind": "mention_id", "value": f"id:{ent.user_id}", "user_id": ent.user_id}
                    )
                elif isinstance(ent, (MessageEntityUrl, MessageEntityTextUrl)):
                    url = (
                        ent.url
                        if isinstance(ent, MessageEntityTextUrl)
                        else text[ent.offset : ent.offset + ent.length]
                    )
                    if "t.me/" in (url or "").lower():
                        m = TME_RE.search(url)
                        if m:
                            pivots.append(_classify_tme(m.group(1)))
                    else:
                        pivots.append({"kind": "url", "value": url})

        if getattr(msg, "via_bot_id", None):
            pivots.append({"kind": "via_bot", "value": f"id:{msg.via_bot_id}", "user_id": msg.via_bot_id})

        if len(sample_posts) < 8:
            sample_posts.append(
                {
                    "message_id": msg.id,
                    "date": msg.date.isoformat() if msg.date else None,
                    "views": getattr(msg, "views", 0) or 0,
                    "text": (text[:180] + ("..." if len(text) > 180 else "")) if text else None,
                    "has_media": msg.media is not None,
                    "post_author": getattr(msg, "post_author", None),
                }
            )

        await asyncio.sleep(0.05)

    # dedupe pivots by kind+value
    deduped, seen = [], set()
    for p in pivots:
        key = (p.get("kind"), p.get("value"))
        if key in seen:
            continue
        seen.add(key)
        deduped.append(p)

    return {
        "messages_scanned": count,
        "senders": dict(senders),
        "post_authors": dict(authors),
        "forwards": dict(forwards),
        "pivots": deduped,
        "sample_posts": sample_posts,
    }


async def _try_linked_members(
    client: TelegramClient,
    linked_entity,
    *,
    max_members: int = 200,
) -> dict:
    """If linked discussion is a megagroup, attempt member scrape there."""
    from modules.members import scrape_members

    meta = {
        "id": linked_entity.id,
        "title": getattr(linked_entity, "title", None),
        "username": getattr(linked_entity, "username", None),
        "megagroup": getattr(linked_entity, "megagroup", None),
        "broadcast": getattr(linked_entity, "broadcast", None),
        "members": [],
        "members_error": None,
    }
    if not getattr(linked_entity, "megagroup", False):
        meta["members_error"] = "linked chat is not a megagroup"
        return meta

    target = (
        f"@{linked_entity.username}"
        if getattr(linked_entity, "username", None)
        else str(linked_entity.id)
    )
    try:
        ui.progress(f"Linked discussion enumerable → scraping {target}…")
        members = await scrape_members(client, target, max_members=max_members)
        meta["members"] = members
    except Exception as e:
        meta["members_error"] = f"{type(e).__name__}: {e}"
    return meta


async def _related_dialogs(client: TelegramClient, title: str, about: str) -> list[dict]:
    """Find already-joined dialogs whose title/username resembles this channel."""
    tokens = set()
    for blob in (title or "", about or ""):
        for tok in re.findall(r"[A-Za-z0-9_]{4,}", blob):
            if tok.lower() not in {"https", "http", "telegram", "contact", "start"}:
                tokens.add(tok.lower())
    # keep strongest tokens
    tokens = {t for t in tokens if any(c.isdigit() for c in t) or len(t) >= 6}
    if not tokens:
        return []

    hits = []
    async for d in client.iter_dialogs():
        name = (d.name or "").lower()
        uname = (getattr(d.entity, "username", None) or "").lower()
        blob = f"{name} {uname}"
        if any(t in blob for t in tokens):
            # skip exact same id later by caller
            hits.append(
                {
                    "id": d.id,
                    "title": d.name,
                    "username": getattr(d.entity, "username", None),
                    "is_channel": isinstance(d.entity, Channel),
                    "megagroup": getattr(d.entity, "megagroup", None),
                    "broadcast": getattr(d.entity, "broadcast", None),
                }
            )
        if len(hits) >= 25:
            break
    return hits


async def gather_admin_log(
    client: TelegramClient,
    entity,
    *,
    limit: int = 60,
) -> dict:
    """channels.GetAdminLog — admin actions (ban/title/photo/perm changes).

    Requires admin rights on the channel; otherwise returns a clean error.
    High value on groups the operator owns or was granted rights on.
    """
    from telethon.tl.functions.channels import GetAdminLogRequest

    out: dict = {"available": False, "events": [], "actors": {}, "error": None}
    try:
        res = await client(
            GetAdminLogRequest(
                channel=entity,
                q="",
                max_id=0,
                min_id=0,
                limit=limit,
                events_filter=None,
                admins=None,
            )
        )
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"
        return out

    users = {u.id: u for u in getattr(res, "users", None) or []}
    actors: Counter = Counter()
    for ev in getattr(res, "events", None) or []:
        action = type(getattr(ev, "action", None)).__name__.replace(
            "ChannelAdminLogEventAction", ""
        )
        uid = getattr(ev, "user_id", None)
        u = users.get(uid)
        actor = (
            f"@{u.username}" if u and getattr(u, "username", None)
            else (f"{(u.first_name or '').strip()}".strip() if u else str(uid))
        )
        actors[actor or str(uid)] += 1
        out["events"].append(
            {
                "id": getattr(ev, "id", None),
                "date": getattr(ev, "date", None).isoformat() if getattr(ev, "date", None) else None,
                "action": action,
                "user_id": uid,
                "actor": actor,
            }
        )
    out["available"] = True
    out["actors"] = dict(actors)
    return out


async def gather_channel_intel(
    client: TelegramClient,
    target: str,
    *,
    join_invite: bool = False,
    message_limit: int = 200,
    linked_member_limit: int = 200,
    admin_log: bool = True,
) -> dict:
    """Collect advanced intel for restricted/broadcast channels."""
    entity = await resolve_entity(client, target, join_invite=join_invite)
    scraped_at = datetime.utcnow().isoformat() + "Z"

    report = {
        "queried_target": target,
        "scraped_at": scraped_at,
        "channel": {},
        "restrictions": {},
        "linked_discussion": None,
        "message_intel": {},
        "related_dialogs": [],
        "notes": [],
    }

    if not isinstance(entity, Channel):
        report["notes"].append("Target is not a Channel — module optimized for broadcast channels.")
        report["channel"] = {
            "id": getattr(entity, "id", None),
            "title": getattr(entity, "title", None) or getattr(entity, "first_name", None),
            "type": type(entity).__name__,
        }
        return report

    full = await client(GetFullChannelRequest(entity))
    fc = full.full_chat
    about = getattr(fc, "about", None) or ""

    report["channel"] = apply_geo_to_channel(
        {
            "id": entity.id,
            "access_hash": getattr(entity, "access_hash", None),
            "title": entity.title,
            "username": entity.username,
            "megagroup": bool(entity.megagroup),
            "broadcast": bool(entity.broadcast),
            "verified": bool(getattr(entity, "verified", False)),
            "scam": bool(getattr(entity, "scam", False)),
            "fake": bool(getattr(entity, "fake", False)),
            "participants_count": getattr(fc, "participants_count", None),
            "online_count": getattr(fc, "online_count", None),
            "about": about,
            "linked_chat_id": getattr(fc, "linked_chat_id", None),
        }
    )
    report["restrictions"] = {
        "can_view_participants": bool(getattr(fc, "can_view_participants", False)),
        "hidden_prehistory": bool(getattr(fc, "hidden_prehistory", False)),
        "members_hidden": entity.broadcast and not bool(getattr(fc, "can_view_participants", False)),
    }

    if report["restrictions"]["members_hidden"]:
        report["notes"].append(
            "Broadcast channel with hidden participants — direct member/admin enum impossible without admin rights."
        )

    # About pivots
    about_pivots = extract_pivots_from_text(about)
    report["about_pivots"] = about_pivots

    # Linked discussion
    linked_id = getattr(fc, "linked_chat_id", None)
    if linked_id:
        try:
            linked = await client.get_entity(linked_id)
            report["linked_discussion"] = await _try_linked_members(
                client, linked, max_members=linked_member_limit
            )
            if report["linked_discussion"].get("members"):
                report["notes"].append(
                    f"Recovered {len(report['linked_discussion']['members'])} identities "
                    f"from linked discussion group."
                )
        except Exception as e:
            report["linked_discussion"] = {
                "id": linked_id,
                "members": [],
                "members_error": f"{type(e).__name__}: {e}",
            }
    else:
        report["notes"].append("No linked discussion group on this channel.")

    # Message harvest
    ui.progress(f"Scanning last {message_limit} posts for pivots / signatures…")
    report["message_intel"] = await _harvest_message_intel(
        client, entity, limit=message_limit
    )

    # Admin log (owned/joined groups where we hold rights) — best effort
    if admin_log:
        ui.progress("GetAdminLog (admin actions) — best effort…")
        report["admin_log"] = await gather_admin_log(client, entity, limit=60)
        if report["admin_log"].get("available") and report["admin_log"].get("events"):
            report["notes"].append(
                f"AdminLog accessibile → {len(report['admin_log']['events'])} eventi "
                "(hai diritti admin su questo canale)."
            )

    # Related dialogs in this session
    related = await _related_dialogs(client, entity.title or "", about)
    report["related_dialogs"] = [
        r for r in related if r.get("id") not in (entity.id, -entity.id, int(f"-100{entity.id}"))
    ]

    # Resolve public pivot usernames lightly (no join)
    resolved_pivots = []
    for p in _uniq(about_pivots + report["message_intel"].get("pivots", []))[:40]:
        entry = dict(p)
        if p.get("kind") in ("username", "mention", "bot_deeplink") and p.get("username"):
            try:
                ent = await client.get_entity(p["username"])
                entry["resolved"] = {
                    "id": ent.id,
                    "type": type(ent).__name__,
                    "title": getattr(ent, "title", None) or getattr(ent, "first_name", None),
                    "username": getattr(ent, "username", None),
                    "megagroup": getattr(ent, "megagroup", None),
                    "broadcast": getattr(ent, "broadcast", None),
                    "bot": getattr(ent, "bot", None),
                }
            except Exception as ex:
                entry["resolved_error"] = f"{type(ex).__name__}: {ex}"
            await asyncio.sleep(0.15)
        resolved_pivots.append(entry)
    report["resolved_pivots"] = resolved_pivots

    return report


def display_channel_intel(report: dict):
    """Rich terminal report — ordered tables only (no free-form scan noise)."""
    from modules.report_guide import print_howto

    ch = report.get("channel") or {}
    restr = report.get("restrictions") or {}
    ui.report_begin(
        i18n.t("rpt_intel"),
        subtitle=str(ch.get("title") or report.get("queried_target") or ""),
        kind="intel",
    )
    print_howto("intel")

    if restr.get("members_hidden"):
        surface = (
            "lista iscritti nascosta — usa People-Hunt"
            if i18n.get_lang() == "it"
            else "members hidden — use People-Hunt"
        )
    else:
        surface = (
            "lista iscritti forse disponibile"
            if i18n.get_lang() == "it"
            else "member list may be available"
        )

    ch_type = (
        "broadcast"
        if ch.get("broadcast")
        else "megagroup"
        if ch.get("megagroup")
        else "channel/group"
    )
    ui.report_kv(
        i18n.t("tbl_summary"),
        [
            ("Title", ch.get("title") or report.get("queried_target")),
            ("ID", ch.get("id")),
            ("Username", f"@{ch['username']}" if ch.get("username") else "-"),
            ("Type", ch_type),
            ("Subscribers≈", ch.get("participants_count")),
            (i18n.t("th_geo_full"), _geo_kv(ch)),
            ("members_hidden", restr.get("members_hidden")),
            ("Surface", surface),
            ("About", (ch.get("about") or "")[:500] or None),
        ],
    )
    ui.report_notes(report.get("notes"))

    linked = report.get("linked_discussion")
    if linked:
        lt = ui.report_table(i18n.t("tbl_linked"))
        lt.add_column(i18n.t("th_field"), style="cyan")
        lt.add_column(i18n.t("th_value"))
        for k in ("id", "title", "username", "megagroup", "broadcast", "members_error"):
            if linked.get(k) is not None:
                lt.add_row(k, str(linked.get(k)))
        lt.add_row("members_recovered", str(len(linked.get("members") or [])))
        ui.report_print(lt)
        members = linked.get("members") or []
        if members:
            mt = ui.report_table(i18n.t("tbl_linked_members"))
            mt.add_column("#", style="dim", justify="right", width=4)
            mt.add_column(i18n.t("th_role"), style="magenta")
            mt.add_column(i18n.t("th_id"), style="cyan")
            mt.add_column(i18n.t("th_username"), style="green")
            mt.add_column(i18n.t("th_name"))
            ranked = sorted(
                members,
                key=lambda m: (
                    0 if m.get("role") in ("creator", "admin") else 1,
                    str(m.get("id") or ""),
                ),
            )
            for i, m in enumerate(ranked[:30], 1):
                name = f"{m.get('first_name', '')} {m.get('last_name', '')}".strip() or "-"
                uname = f"@{m['username']}" if m.get("username") else "-"
                mt.add_row(
                    str(i),
                    m.get("role") or "member",
                    str(m.get("id")),
                    uname,
                    name,
                )
            ui.report_print(mt)

    pivots = report.get("resolved_pivots") or report.get("about_pivots") or []
    if pivots:
        pt = ui.report_table(i18n.t("tbl_pivots"))
        pt.add_column("#", style="dim", justify="right", width=4)
        pt.add_column(i18n.t("th_kind"), style="magenta")
        pt.add_column(i18n.t("th_value"), style="green")
        pt.add_column(i18n.t("th_resolved"))
        for i, p in enumerate(pivots[:40], 1):
            resolved = p.get("resolved")
            if resolved:
                rtxt = (
                    f"{resolved.get('type')} id={resolved.get('id')} "
                    f"{resolved.get('title') or ''} @{resolved.get('username') or '-'}"
                )
            else:
                rtxt = p.get("resolved_error") or "-"
            pt.add_row(str(i), str(p.get("kind")), str(p.get("value"))[:48], rtxt[:80])
        ui.report_print(pt)

    mi = report.get("message_intel") or {}
    authors = mi.get("post_authors") or {}
    senders = mi.get("senders") or {}
    scanned = int(mi.get("messages_scanned") or 0)
    if scanned or authors or senders:
        ui.report_kv(
            "Message intel",
            [
                ("messages_scanned", scanned or None),
                ("post_authors", authors or None),
                ("senders", senders or None),
            ],
        )

    samples = mi.get("sample_posts") or []
    if samples:
        st = ui.report_table(i18n.t("tbl_posts_sample"))
        st.add_column("#", style="dim", justify="right", width=4)
        st.add_column(i18n.t("th_id"), style="cyan", width=8)
        st.add_column(i18n.t("th_date"), width=20)
        st.add_column(i18n.t("th_views"), justify="right", width=6)
        st.add_column(i18n.t("th_text"))
        for i, s in enumerate(samples, 1):
            st.add_row(
                str(i),
                str(s.get("message_id")),
                str(s.get("date") or "-")[:19],
                str(s.get("views") or 0),
                (s.get("text") or "-").replace("\n", " ")[:70],
            )
        ui.report_print(st)

    alog = report.get("admin_log") or {}
    if alog.get("available") and (alog.get("events") or alog.get("actors")):
        ui.report_kv(
            i18n.t("tbl_admin_log"),
            [
                ("events", len(alog.get("events") or [])),
                ("actors", alog.get("actors") or None),
            ],
        )
        events = alog.get("events") or []
        if events:
            at = ui.report_table(i18n.t("tbl_admin_log_events"))
            at.add_column("#", style="dim", justify="right", width=4)
            at.add_column(i18n.t("th_date"), width=20)
            at.add_column(i18n.t("th_action") if i18n.t("th_action") != "th_action" else "Action", style="magenta")
            at.add_column("actor", style="green")
            for i, ev in enumerate(events[:20], 1):
                at.add_row(
                    str(i),
                    str(ev.get("date") or "-")[:19],
                    str(ev.get("action") or "-"),
                    str(ev.get("actor") or ev.get("user_id") or "-")[:28],
                )
            ui.report_print(at)

    related = report.get("related_dialogs") or []
    if related:
        rt = ui.report_table(i18n.t("tbl_related_dialogs"))
        rt.add_column("#", style="dim", justify="right", width=4)
        rt.add_column(i18n.t("th_id"), style="cyan")
        rt.add_column(i18n.t("th_title"))
        rt.add_column(i18n.t("th_username"), style="green")
        rt.add_column(i18n.t("th_type"))
        for i, r in enumerate(related[:20], 1):
            kind = (
                "megagroup"
                if r.get("megagroup")
                else ("channel" if r.get("broadcast") else "chat/other")
            )
            rt.add_row(
                str(i),
                str(r.get("id")),
                str(r.get("title") or "-")[:40],
                f"@{r['username']}" if r.get("username") else "-",
                kind,
            )
        ui.report_print(rt)

    ui.report_end()
