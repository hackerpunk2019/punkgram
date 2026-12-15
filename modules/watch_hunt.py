"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Cross-channel watchlist hunt — follow watched user ids / @usernames into
less-protected surfaces (common chats, public megagroups, soft fingerprints).

Goal: re-appearance / pivot, not phone/GPS.
"""
from __future__ import annotations

import asyncio
import re
from datetime import datetime
from typing import Any

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich import box
from telethon import TelegramClient
from telethon.errors import ChatAdminRequiredError, FloodWaitError, UserNotParticipantError
from telethon.tl.functions.channels import GetFullChannelRequest, GetParticipantRequest
from telethon.tl.functions.contacts import SearchRequest
from telethon.tl.functions.messages import GetCommonChatsRequest, SearchGlobalRequest
from telethon.tl.types import (
    Channel,
    ChannelParticipantsSearch,
    InputMessagesFilterEmpty,
    User,
)

from client import resolve_entity
from modules.watchlist import list_watchlist, upsert_watch_user
from utils import DB_PATH
import i18n
import ui

console = Console()


def _ref_of(ent) -> str:
    uname = getattr(ent, "username", None)
    if uname:
        return f"@{uname}"
    return str(getattr(ent, "id", "?"))


async def _resolve_channel(client: TelegramClient, cand: dict):
    """Resolve soft candidate; prefer numeric id (avoids ResolveUsername FloodWait)."""
    uname = cand.get("username")
    cid = cand.get("id")
    ref = cand.get("ref")
    if cid is not None:
        try:
            return await client.get_entity(int(cid))
        except FloodWaitError:
            raise
        except Exception:
            try:
                return await resolve_entity(client, str(cid))
            except Exception:
                pass
    if uname:
        return await resolve_entity(client, f"@{str(uname).lstrip('@')}")
    if ref is not None:
        return await resolve_entity(client, str(ref))
    raise ValueError("candidate without username/id/ref")


def _soft_score(ent: Channel) -> int:
    """Higher = easier surface for membership / message correlation."""
    score = 0
    if getattr(ent, "megagroup", False):
        score += 8
    if getattr(ent, "username", None):
        score += 4
    if not getattr(ent, "broadcast", False):
        score += 3
    if getattr(ent, "gigagroup", False):
        score += 1
    return score


def _brief_chat(ch) -> dict:
    return {
        "id": getattr(ch, "id", None),
        "title": getattr(ch, "title", None),
        "username": getattr(ch, "username", None),
        "megagroup": bool(getattr(ch, "megagroup", False)),
        "broadcast": bool(getattr(ch, "broadcast", False)),
        "ref": _ref_of(ch),
        "soft_score": _soft_score(ch) if isinstance(ch, Channel) else 0,
    }


async def _common_chats_for_user(client: TelegramClient, uid: int) -> list[dict]:
    try:
        entity = await client.get_entity(uid)
        if not isinstance(entity, User):
            return []
        cc = await client(GetCommonChatsRequest(user_id=entity, max_id=0, limit=100))
        return [_brief_chat(ch) for ch in (cc.chats or [])]
    except Exception as e:
        return [{"error": f"{type(e).__name__}: {e}", "user_id": uid}]


async def _soft_dialogs(client: TelegramClient, *, limit: int = 60) -> list[dict]:
    out: list[dict] = []
    async for d in client.iter_dialogs():
        ent = d.entity
        if not isinstance(ent, Channel):
            continue
        # Prefer megagroups / non-broadcast; skip pure private broadcast noise later
        if not (getattr(ent, "megagroup", False) or getattr(ent, "username", None)):
            continue
        if getattr(ent, "broadcast", False) and not getattr(ent, "megagroup", False):
            # public channel posts only — still useful for sender/forward but lower priority
            if not getattr(ent, "username", None):
                continue
        brief = _brief_chat(ent)
        brief["via"] = "dialog"
        out.append(brief)
        if len(out) >= limit:
            break
    out.sort(key=lambda x: -x.get("soft_score", 0))
    return out


async def _soft_fingerprints(*, limit: int = 40) -> list[dict]:
    import aiosqlite

    rows: list[dict] = []
    try:
        async with aiosqlite.connect(DB_PATH) as db:
            db.row_factory = aiosqlite.Row
            cur = await db.execute(
                """
                SELECT channel_id, username, title, megagroup, broadcast
                FROM channel_fingerprints
                WHERE megagroup=1 OR (username IS NOT NULL AND username != '')
                ORDER BY last_seen DESC
                LIMIT ?
                """,
                (limit,),
            )
            for r in await cur.fetchall():
                uname = r["username"]
                rows.append(
                    {
                        "id": r["channel_id"],
                        "title": r["title"],
                        "username": uname,
                        "megagroup": bool(r["megagroup"]),
                        "broadcast": bool(r["broadcast"]),
                        "ref": f"@{uname}" if uname else str(r["channel_id"]),
                        "soft_score": (8 if r["megagroup"] else 0) + (4 if uname else 0),
                        "via": "fingerprint",
                    }
                )
    except Exception:
        return []
    return rows


async def _probe_participant(client: TelegramClient, entity, uid: int) -> dict:
    try:
        inp = await client.get_input_entity(uid)
        from telethon.tl.types import (
            ChannelParticipantAdmin,
            ChannelParticipantCreator,
        )

        res = await client(GetParticipantRequest(entity, inp))
        u = next((x for x in (res.users or []) if x.id == uid), None)
        p = res.participant
        if isinstance(p, ChannelParticipantCreator):
            role = "creator"
        elif isinstance(p, ChannelParticipantAdmin):
            role = "admin"
        else:
            role = "member"
        return {
            "id": uid,
            "in_channel": True,
            "role": role,
            "username": getattr(u, "username", None) if u else None,
            "first_name": getattr(u, "first_name", None) if u else None,
            "method": "get_participant",
        }
    except UserNotParticipantError:
        return {"id": uid, "in_channel": False, "method": "get_participant"}
    except ChatAdminRequiredError:
        return {
            "id": uid,
            "in_channel": None,
            "error": "ChatAdminRequiredError",
            "method": "get_participant",
        }
    except Exception as e:
        return {
            "id": uid,
            "in_channel": None,
            "error": f"{type(e).__name__}: {e}",
            "method": "get_participant",
        }


async def _search_member_usernames(
    client: TelegramClient,
    entity,
    usernames: list[str],
) -> list[dict]:
    """ChannelParticipantsSearch — works on many public megagroups."""
    from telethon.tl.functions.channels import GetParticipantsRequest

    hits: list[dict] = []
    for uname in usernames:
        q = uname.lstrip("@")[:32]
        if len(q) < 3:
            continue
        try:
            res = await client(
                GetParticipantsRequest(
                    channel=entity,
                    filter=ChannelParticipantsSearch(q),
                    offset=0,
                    limit=20,
                    hash=0,
                )
            )
            for u in res.users or []:
                if not isinstance(u, User):
                    continue
                if (u.username or "").lower() == q.lower() or q.lower() in (
                    (u.username or "").lower()
                ):
                    hits.append(
                        {
                            "id": u.id,
                            "username": u.username,
                            "first_name": u.first_name,
                            "last_name": u.last_name,
                            "in_channel": True,
                            "method": "participants_search",
                            "query": q,
                        }
                    )
        except ChatAdminRequiredError:
            break
        except FloodWaitError as e:
            ui.scan_log(
                f"FloodWait {e.seconds}s su ParticipantsSearch — stop"
            )
            break
        except Exception:
            pass
        await asyncio.sleep(0.25)
    return hits


async def _message_sightings(
    client: TelegramClient,
    entity,
    *,
    watch_ids: set[int],
    watch_usernames: set[str],
    limit: int = 80,
) -> list[dict]:
    hits: list[dict] = []
    seen: set[tuple] = set()
    uname_re = None
    if watch_usernames:
        parts = [re.escape(u) for u in watch_usernames if u]
        if parts:
            uname_re = re.compile(
                r"(?:^|[^A-Za-z0-9_])@(" + "|".join(parts) + r")\b",
                re.I,
            )
    async for msg in client.iter_messages(entity, limit=limit):
        sid = getattr(msg, "sender_id", None)
        if sid and sid in watch_ids:
            key = ("sender", sid, msg.id)
            if key not in seen:
                seen.add(key)
                hits.append(
                    {
                        "id": sid,
                        "in_channel": True,
                        "method": "message_sender",
                        "message_id": msg.id,
                        "date": str(getattr(msg, "date", "")),
                        "snippet": ((msg.message or "")[:100] or None),
                    }
                )
        text = msg.message or ""
        if uname_re and text:
            for m in uname_re.finditer(text):
                uname = m.group(1).lower()
                key = ("mention", uname, msg.id)
                if key in seen:
                    continue
                seen.add(key)
                hits.append(
                    {
                        "username": uname,
                        "in_channel": None,
                        "method": "message_mention",
                        "message_id": msg.id,
                        "date": str(getattr(msg, "date", "")),
                        "snippet": text[:100],
                    }
                )
        # forwarded from watched user
        fwd = getattr(msg, "fwd_from", None)
        if fwd is not None:
            from_id = getattr(fwd, "from_id", None)
            fid = getattr(from_id, "user_id", None) if from_id else None
            if fid and fid in watch_ids:
                key = ("fwd", fid, msg.id)
                if key not in seen:
                    seen.add(key)
                    hits.append(
                        {
                            "id": fid,
                            "in_channel": None,
                            "method": "message_forward",
                            "message_id": msg.id,
                            "date": str(getattr(msg, "date", "")),
                        }
                    )
        await asyncio.sleep(0.02)
    return hits


def _merge_candidates(*lists: list[dict]) -> list[dict]:
    by_id: dict[int, dict] = {}
    for lst in lists:
        for c in lst:
            if c.get("error"):
                continue
            cid = c.get("id")
            if not cid:
                continue
            via = c.get("via") or "unknown"
            prev = by_id.get(cid)
            if prev is None:
                by_id[cid] = {**c, "vias": [via]}
                continue
            vias = set(prev.get("vias") or [])
            if prev.get("via"):
                vias.add(prev["via"])
            vias.add(via)
            vias_l = sorted(v for v in vias if v)
            if c.get("soft_score", 0) > prev.get("soft_score", 0):
                by_id[cid] = {**c, "vias": vias_l}
            else:
                prev["vias"] = vias_l
    out = list(by_id.values())
    out.sort(key=lambda x: (-x.get("soft_score", 0), x.get("title") or ""))
    return out


def _username_in_text(text: str, uname: str) -> str | None:
    """Strict mention check — Telegram SearchGlobal is fuzzy; reject loose hits.

    Accept only:
      - @username (handle)
      - bare username as whole token (word boundary; len>=5 to avoid short FP)
    """
    if not text or not uname:
        return None
    u = uname.lstrip("@").lower()
    t = text.lower()
    if f"@{u}" in t:
        return "at_handle"
    if len(u) >= 5 and re.search(rf"(?<![a-z0-9_]){re.escape(u)}(?![a-z0-9_])", t):
        return "bare_token"
    return None


async def _global_username_hunt(
    client: TelegramClient,
    *,
    usernames: set[str],
    uname_to_id: dict[str, int],
    id_to_watch: dict[int, dict],
    persist: bool,
) -> tuple[list[dict], list[dict]]:
    """SearchGlobal / contacts.Search for @watched — finds channels that mention them.

    Uses ONLY `@username` queries (bare username floods Telegram fuzzy noise).
    Keeps a hit only if the message text contains @handle or whole-token username.
    """
    hits: list[dict] = []
    soft_from_global: list[dict] = []
    chat_index: dict[int, dict] = {}
    rejected = 0
    for uname in sorted(usernames)[:20]:
        uid = uname_to_id.get(uname)
        q = f"@{uname}"
        try:
            res = await client(
                SearchGlobalRequest(
                    q=q[:100],
                    filter=InputMessagesFilterEmpty(),
                    min_date=None,
                    max_date=None,
                    offset_rate=0,
                    offset_peer=await client.get_input_entity("me"),
                    offset_id=0,
                    limit=25,
                )
            )
            for ch in res.chats or []:
                if isinstance(ch, Channel):
                    brief = {**_brief_chat(ch), "via": f"global:@{uname}"}
                    soft_from_global.append(brief)
                    chat_index[ch.id] = brief
            for msg in res.messages or []:
                text = getattr(msg, "message", None) or ""
                match_kind = _username_in_text(text, uname)
                if not match_kind:
                    rejected += 1
                    continue
                peer = getattr(msg, "peer_id", None)
                ch_id = getattr(peer, "channel_id", None) or getattr(
                    peer, "chat_id", None
                )
                brief = chat_index.get(ch_id) if ch_id else None
                ref = (
                    (brief.get("ref") if brief else None)
                    or (f"@{brief['username']}" if brief and brief.get("username") else None)
                    or (str(ch_id) if ch_id else "?")
                )
                # Snippet centered on match (avoid truncating away the @handle)
                low = text.lower()
                needle = f"@{uname.lower()}" if match_kind == "at_handle" else uname.lower()
                pos = low.find(needle)
                if pos < 0:
                    snip = text[:120]
                else:
                    start = max(0, pos - 40)
                    snip = text[start : start + 140]
                hits.append(
                    {
                        "user_id": uid,
                        "username": uname,
                        "channel_id": ch_id,
                        "channel_ref": ref,
                        "channel_title": (brief or {}).get("title"),
                        "method": "search_global_mention",
                        "match": match_kind,
                        "message_id": getattr(msg, "id", None),
                        "snippet": snip,
                        "confidence": "high" if match_kind == "at_handle" else "medium",
                    }
                )
        except FloodWaitError as e:
            ui.scan_log(
                f"FloodWait {getattr(e, 'seconds', '?')}s su search_global — skip"
            )
            break
        except Exception:
            pass
        await asyncio.sleep(0.4)
        try:
            cres = await client(SearchRequest(q=q[:100], limit=15))
            for u in cres.users or []:
                if isinstance(u, User) and (u.username or "").lower() == uname:
                    if persist and uid:
                        w = id_to_watch.get(uid) or {}
                        await upsert_watch_user(
                            {
                                "id": u.id,
                                "username": u.username,
                                "first_name": u.first_name,
                                "last_name": u.last_name,
                                "confidence": w.get("confidence") or "high",
                            },
                            source="watch_hunt_resolve",
                            labels=["operator"],
                            note="contacts.Search confirm username",
                        )
            for ch in cres.chats or []:
                if isinstance(ch, Channel):
                    soft_from_global.append({**_brief_chat(ch), "via": f"contacts:@{uname}"})
        except Exception:
            pass
        await asyncio.sleep(0.25)
    if rejected:
        ui.progress(
            f"[hunt] SearchGlobal: scartati {rejected} hit fuzzy (no @handle/token)"
        )
    return hits, soft_from_global


async def hunt_watchlist(
    client: TelegramClient,
    *,
    extra_targets: list[str] | None = None,
    pack: str | None = None,
    max_soft: int = 25,
    max_dialogs: int = 50,
    message_limit: int = 80,
    use_common_chats: bool = True,
    use_dialogs: bool = True,
    use_fingerprints: bool = True,
    persist: bool = True,
    min_confidence: str = "low",
) -> dict[str, Any]:
    """Hunt watched users across softer Telegram surfaces."""
    report: dict[str, Any] = {
        "scraped_at": datetime.utcnow().isoformat() + "Z",
        "watched_count": 0,
        "watched": [],
        "candidates": [],
        "scanned": [],
        "hits": [],
        "new_sightings": [],
        "misses": [],
        "auto_watched": [],
        "notes": [],
    }

    # -t @user → auto-add to watchlist (common UX mistake: hunt -t expects channels)
    extra_cands: list[dict] = []
    for t in extra_targets or []:
        try:
            ent = await resolve_entity(client, str(t))
            if isinstance(ent, User):
                row = await upsert_watch_user(
                    {
                        "id": ent.id,
                        "username": ent.username,
                        "first_name": ent.first_name,
                        "last_name": ent.last_name,
                        "confidence": "high",
                        "is_bot": bool(ent.bot),
                    },
                    source="hunt_auto_add",
                    labels=["operator"],
                    note=f"auto-add from hunt -t {t}",
                )
                report["auto_watched"].append(
                    {
                        "user_id": ent.id,
                        "username": ent.username,
                        "from": t,
                    }
                )
                report["notes"].append(
                    f"Auto-watch User @{ent.username or ent.id} "
                    f"(passato come -t; usa «watchlist add» per utenti)."
                )
                ui.progress(
                    f"[hunt] auto-watch @{ent.username or ent.id} "
                    f"(era -t user, non canale)"
                )
            elif isinstance(ent, Channel):
                b = _brief_chat(ent)
                b["via"] = "cli_target"
                extra_cands.append(b)
            else:
                report["notes"].append(f"extra target {t}: tipo {type(ent).__name__} ignorato")
        except Exception as e:
            report["notes"].append(f"extra target {t}: {type(e).__name__}: {e}")

    watched = await list_watchlist(min_confidence=min_confidence)
    report["watched_count"] = len(watched)
    report["watched"] = [
        {
            "user_id": w.get("user_id"),
            "username": w.get("username"),
            "confidence": w.get("confidence"),
            "labels": w.get("labels"),
        }
        for w in watched
    ]
    if not watched:
        report["notes"].append(
            "Watchlist vuota — usa: punkgram.py watchlist add -t @user"
        )
        return report

    watch_ids = {int(w["user_id"]) for w in watched if w.get("user_id")}
    watch_usernames = {
        (w.get("username") or "").lstrip("@").lower()
        for w in watched
        if w.get("username")
    }
    watch_usernames.discard("")
    id_to_watch = {int(w["user_id"]): w for w in watched if w.get("user_id")}
    uname_to_id = {
        (w.get("username") or "").lstrip("@").lower(): int(w["user_id"])
        for w in watched
        if w.get("username") and w.get("user_id")
    }

    # Global @username surface (mentions / related chats)
    ui.progress(f"[hunt] SearchGlobal su {len(watch_usernames)} @watched…")
    g_hits, g_soft = await _global_username_hunt(
        client,
        usernames=watch_usernames,
        uname_to_id=uname_to_id,
        id_to_watch=id_to_watch,
        persist=persist,
    )
    for h in g_hits:
        report["hits"].append(h)
        if persist and h.get("user_id"):
            w = id_to_watch.get(h["user_id"]) or {"id": h["user_id"]}
            await upsert_watch_user(
                {
                    "id": h["user_id"],
                    "username": h.get("username") or w.get("username"),
                    "first_name": w.get("first_name"),
                    "last_name": w.get("last_name"),
                    "confidence": w.get("confidence") or "medium",
                },
                channel_ref=h.get("channel_ref"),
                channel_id=h.get("channel_id"),
                source="watch_hunt_global",
                labels=["reappearance"],
                note="SearchGlobal mention",
            )

    common_hits: list[dict] = []
    if use_common_chats:
        ui.progress(f"[hunt] common chats su {len(watch_ids)} watched…")
        for uid in list(watch_ids)[:30]:
            chats = await _common_chats_for_user(client, uid)
            for ch in chats:
                if ch.get("error"):
                    report["notes"].append(f"common_chats {uid}: {ch['error']}")
                    continue
                ch = {**ch, "via": "common_chats", "seed_user_id": uid}
                common_hits.append(ch)
                # Common chat IS already a confirmed co-presence
                if persist and ch.get("id"):
                    w = id_to_watch.get(uid) or {"id": uid}
                    person = {
                        "id": uid,
                        "username": w.get("username"),
                        "first_name": w.get("first_name"),
                        "last_name": w.get("last_name"),
                        "confidence": w.get("confidence") or "high",
                        "role": w.get("role_hint"),
                    }
                    row = await upsert_watch_user(
                        person,
                        channel_ref=ch.get("ref"),
                        channel_id=ch.get("id"),
                        source="watch_hunt_common",
                        labels=["reappearance"],
                        note="GetCommonChats",
                    )
                    hit = {
                        **ch,
                        "user_id": uid,
                        "method": "common_chats",
                        "in_channel": True,
                        "reappeared": row.get("reappeared"),
                    }
                    report["hits"].append(hit)
                    report["new_sightings"].append(hit)
            await asyncio.sleep(0.3)

    dialog_cands: list[dict] = []
    if use_dialogs:
        ui.progress("[hunt] soft dialogs (megagroup / public)…")
        dialog_cands = await _soft_dialogs(client, limit=max_dialogs)

    fp_cands: list[dict] = []
    if use_fingerprints:
        ui.progress("[hunt] soft fingerprints DB…")
        fp_cands = await _soft_fingerprints(limit=40)

    related_cands: list[dict] = []
    seen_related: set[str] = set()
    for w in watched:
        for ref in w.get("related_channels") or []:
            key = str(ref).strip().lower()
            if not key or key in seen_related:
                continue
            seen_related.add(key)
            uname = None
            if str(ref).startswith("@"):
                uname = str(ref).lstrip("@")
            elif re.fullmatch(r"[A-Za-z0-9_]{4,}", str(ref)):
                uname = str(ref)
            related_cands.append(
                {
                    "id": int(ref) if re.fullmatch(r"-?\d{5,}", str(ref)) else None,
                    "ref": ref,
                    "title": str(ref),
                    "username": uname,
                    "soft_score": 5,
                    "via": "watchlist_related",
                }
            )

    pack_cands: list[dict] = []
    if pack:
        try:
            from modules.cybercrime import discover_cybercrime

            ui.progress(f"[hunt] discovery pack={pack} (megagroup soft)…")
            disc = await discover_cybercrime(
                client,
                pack=pack,
                max_queries=6,
                fingerprint=False,
                use_global=True,
                use_posts=False,
                use_web=False,
                deep=False,
            )
            for ch in (disc.get("channels") or [])[:40]:
                cid = ch.get("id")
                uname = ch.get("username")
                mega = bool(ch.get("megagroup"))
                if not mega and not uname:
                    continue
                pack_cands.append(
                    {
                        "id": cid,
                        "title": ch.get("title"),
                        "username": uname,
                        "megagroup": mega,
                        "broadcast": bool(ch.get("broadcast")),
                        "ref": f"@{uname}" if uname else str(cid or "?"),
                        "soft_score": (8 if mega else 0) + (4 if uname else 0) + 2,
                        "via": f"pack:{pack}",
                    }
                )
        except Exception as e:
            report["notes"].append(f"pack discovery: {type(e).__name__}: {e}")

    # Resolve related refs that lack id — prefer dialog/fingerprint match (no API).
    # Abort further ResolveUsername after the first FloodWait (storm guard).
    from client import _extract_invite_hash

    known_by_uname: dict[str, dict] = {}
    for pool in (dialog_cands, fp_cands, extra_cands, g_soft):
        for item in pool or []:
            u = (item.get("username") or "").lstrip("@").lower()
            if u and u not in known_by_uname and item.get("id"):
                known_by_uname[u] = item

    resolved_related: list[dict] = []
    related_flood = False
    related_api_tries = 0
    max_related_api = 6
    skipped_invite = 0
    skipped_flood = 0
    for c in related_cands:
        if c.get("id"):
            resolved_related.append(c)
            continue
        ref = c.get("ref") or c.get("username")
        if not ref:
            continue
        uname = (c.get("username") or "").lstrip("@").lower()
        if uname and uname in known_by_uname:
            b = {**known_by_uname[uname], "via": "watchlist_related"}
            resolved_related.append(b)
            continue
        # Private invites without join just spam CheckChatInvite — skip in hunt
        if _extract_invite_hash(str(ref)):
            skipped_invite += 1
            continue
        if related_flood or related_api_tries >= max_related_api:
            skipped_flood += 1
            continue
        related_api_tries += 1
        try:
            ent = await resolve_entity(client, str(ref))
            if isinstance(ent, Channel):
                b = _brief_chat(ent)
                b["via"] = "watchlist_related"
                resolved_related.append(b)
                u2 = (b.get("username") or "").lower()
                if u2:
                    known_by_uname[u2] = b
        except FloodWaitError as e:
            related_flood = True
            skipped_flood += 1
            report["notes"].append(
                f"related resolve FloodWait {getattr(e, 'seconds', '?')}s — "
                f"skip remaining related @refs"
            )
            ui.scan_log(
                "FloodWait on related resolve — skip remaining related refs"
            )
        except Exception:
            pass
        await asyncio.sleep(0.15)
    if skipped_invite:
        report["notes"].append(
            f"skipped {skipped_invite} private invite related refs (not joined)"
        )
    if skipped_flood:
        report["notes"].append(
            f"skipped {skipped_flood} related refs after FloodWait / API cap"
        )

    candidates = _merge_candidates(
        common_hits,
        dialog_cands,
        fp_cands,
        resolved_related,
        extra_cands,
        pack_cands,
        g_soft,
    )
    # Prefer soft surfaces: megagroup first, then public username
    soft = [c for c in candidates if c.get("megagroup") or c.get("username")]
    if not soft:
        soft = candidates
    soft = soft[:max_soft]
    report["candidates"] = soft

    ui.progress(f"[hunt] probe {len(soft)} soft targets × {len(watch_ids)} ids…")
    for cand in soft:
        ref = cand.get("ref") or (
            f"@{cand['username']}" if cand.get("username") else str(cand.get("id"))
        )
        scan_row: dict[str, Any] = {
            "ref": str(ref),
            "id": cand.get("id"),
            "title": cand.get("title"),
            "soft_score": cand.get("soft_score"),
            "vias": cand.get("vias") or [cand.get("via")],
            "probes": [],
            "errors": [],
        }
        try:
            ent = await _resolve_channel(client, cand)
            if not isinstance(ent, Channel):
                scan_row["errors"].append(f"not a Channel ({type(ent).__name__})")
                report["scanned"].append(scan_row)
                continue
            scan_row["id"] = ent.id
            scan_row["ref"] = _ref_of(ent)
            # participant visibility hint
            try:
                full = await client(GetFullChannelRequest(ent))
                scan_row["can_view_participants"] = getattr(
                    full.full_chat, "can_view_participants", None
                )
                scan_row["participants_count"] = getattr(
                    full.full_chat, "participants_count", None
                )
            except Exception:
                pass

            # 1) GetParticipant for each watched id
            for uid in list(watch_ids)[:40]:
                pr = await _probe_participant(client, ent, uid)
                scan_row["probes"].append(pr)
                if pr.get("in_channel") is True:
                    w = id_to_watch.get(uid) or {"id": uid}
                    person = {
                        "id": uid,
                        "username": pr.get("username") or w.get("username"),
                        "first_name": pr.get("first_name") or w.get("first_name"),
                        "last_name": w.get("last_name"),
                        "confidence": "high",
                        "role": pr.get("role") or w.get("role_hint"),
                    }
                    if persist:
                        row = await upsert_watch_user(
                            person,
                            channel_ref=scan_row["ref"],
                            channel_id=ent.id,
                            source="watch_hunt_participant",
                            labels=["reappearance"],
                            note="GetParticipant confirm",
                        )
                    else:
                        row = {"reappeared": True}
                    hit = {
                        "user_id": uid,
                        "username": person.get("username"),
                        "channel_ref": scan_row["ref"],
                        "channel_id": ent.id,
                        "title": cand.get("title") or getattr(ent, "title", None),
                        "method": "get_participant",
                        "role": pr.get("role"),
                        "reappeared": row.get("reappeared"),
                    }
                    report["hits"].append(hit)
                    report["new_sightings"].append(hit)
                await asyncio.sleep(0.15)

            # 2) ParticipantsSearch by username (soft megagroups)
            if watch_usernames and (
                scan_row.get("can_view_participants") is not False
                or getattr(ent, "megagroup", False)
            ):
                found = await _search_member_usernames(
                    client, ent, sorted(watch_usernames)
                )
                for f in found:
                    uid = f.get("id")
                    if uid not in watch_ids and (f.get("username") or "").lower() not in watch_usernames:
                        continue
                    if uid not in watch_ids:
                        uid = uname_to_id.get((f.get("username") or "").lower()) or uid
                    if not uid:
                        continue
                    w = id_to_watch.get(uid) or {"id": uid}
                    person = {
                        "id": uid,
                        "username": f.get("username") or w.get("username"),
                        "first_name": f.get("first_name") or w.get("first_name"),
                        "last_name": f.get("last_name") or w.get("last_name"),
                        "confidence": "high",
                    }
                    if persist:
                        row = await upsert_watch_user(
                            person,
                            channel_ref=scan_row["ref"],
                            channel_id=ent.id,
                            source="watch_hunt_search",
                            labels=["reappearance"],
                            note="ParticipantsSearch",
                        )
                    else:
                        row = {"reappeared": True}
                    hit = {
                        "user_id": uid,
                        "username": person.get("username"),
                        "channel_ref": scan_row["ref"],
                        "channel_id": ent.id,
                        "method": "participants_search",
                        "reappeared": row.get("reappeared"),
                    }
                    # dedupe vs get_participant
                    if not any(
                        h.get("user_id") == uid
                        and h.get("channel_id") == ent.id
                        and h.get("method") == "get_participant"
                        for h in report["hits"]
                    ):
                        report["hits"].append(hit)
                        report["new_sightings"].append(hit)

            # 3) Recent messages: sender / @mention / forward
            msg_hits = await _message_sightings(
                client,
                ent,
                watch_ids=watch_ids,
                watch_usernames=watch_usernames,
                limit=message_limit,
            )
            scan_row["message_hits"] = len(msg_hits)
            for mh in msg_hits:
                uid = mh.get("id")
                if not uid and mh.get("username"):
                    uid = uname_to_id.get(str(mh["username"]).lower())
                if not uid:
                    # mention-only without resolvable id — still record soft signal
                    report["hits"].append(
                        {
                            "user_id": None,
                            "username": mh.get("username"),
                            "channel_ref": scan_row["ref"],
                            "channel_id": ent.id,
                            "method": mh.get("method"),
                            "message_id": mh.get("message_id"),
                            "snippet": mh.get("snippet"),
                            "soft": True,
                        }
                    )
                    continue
                w = id_to_watch.get(uid) or {"id": uid}
                person = {
                    "id": uid,
                    "username": w.get("username") or mh.get("username"),
                    "first_name": w.get("first_name"),
                    "last_name": w.get("last_name"),
                    "confidence": "medium" if mh.get("method") != "message_sender" else "high",
                }
                if persist and mh.get("method") in (
                    "message_sender",
                    "message_forward",
                    "message_mention",
                ):
                    row = await upsert_watch_user(
                        person,
                        channel_ref=scan_row["ref"],
                        channel_id=ent.id,
                        source=f"watch_hunt_{mh.get('method')}",
                        labels=["reappearance"],
                        note=mh.get("method"),
                    )
                else:
                    row = {"reappeared": False}
                hit = {
                    "user_id": uid,
                    "username": person.get("username"),
                    "channel_ref": scan_row["ref"],
                    "channel_id": ent.id,
                    "method": mh.get("method"),
                    "message_id": mh.get("message_id"),
                    "snippet": mh.get("snippet"),
                    "reappeared": row.get("reappeared"),
                }
                report["hits"].append(hit)
                if mh.get("method") == "message_sender":
                    report["new_sightings"].append(hit)

        except FloodWaitError as e:
            wait = int(getattr(e, "seconds", 0) or 0)
            scan_row["errors"].append(f"FloodWait {wait}s — aborted")
            ui.scan_log(
                f"FloodWait {wait}s su channel scan — skip (no sleep)"
            )
        except Exception as e:
            scan_row["errors"].append(f"{type(e).__name__}: {e}")
        report["scanned"].append(scan_row)
        await asyncio.sleep(0.2)

    # Deduplicate hits for summary
    uniq = []
    seen_k = set()
    for h in report["hits"]:
        k = (h.get("user_id"), h.get("channel_id") or h.get("channel_ref"), h.get("method"))
        if k in seen_k:
            continue
        seen_k.add(k)
        uniq.append(h)
    report["hits"] = uniq
    report["hit_count"] = len(uniq)

    hit_uids = {h.get("user_id") for h in uniq if h.get("user_id")}
    misses = []
    for w in watched:
        uid = w.get("user_id")
        if uid and uid not in hit_uids:
            misses.append(
                {
                    "user_id": uid,
                    "username": w.get("username"),
                    "confidence": w.get("confidence"),
                }
            )
    report["misses"] = misses
    report["notes"].append(
        f"Scansionati {len(report['scanned'])} soft target; "
        f"{len(uniq)} hit; {len(misses)} watched senza hit."
    )
    return report


def display_watch_hunt(report: dict) -> None:
    from modules.report_guide import print_howto


    ui.report_begin(
        i18n.t("rpt_watch_hunt"),
        subtitle=f"watched={report.get('watched_count')} hits={report.get('hit_count', 0)}",
        kind="watch",
    )
    print_howto("watch")
    ui.report_kv(
        i18n.t("tbl_summary"),
        [
            ("candidates", len(report.get("candidates") or [])),
            ("scanned", len(report.get("scanned") or [])),
            ("hits", report.get("hit_count", 0)),
            ("misses", len(report.get("misses") or [])),
        ],
    )
    ui.report_notes(report.get("notes"))

    if report.get("auto_watched"):
        ui.report_notes(
            [
                i18n.t("watch_auto_label")
                + " "
                + ", ".join(
                    f"@{a.get('username') or a.get('user_id')}"
                    for a in report["auto_watched"]
                )
            ]
        )

    wt = ui.report_table(i18n.t("tbl_watched_coverage"))
    wt.add_column("#", style="dim", justify="right", width=4)
    wt.add_column(i18n.t("th_user"), style="cyan")
    wt.add_column(i18n.t("th_status"))
    hit_uids = {h.get("user_id") for h in (report.get("hits") or []) if h.get("user_id")}
    for i, w in enumerate(report.get("watched") or [], 1):
        uid = w.get("user_id")
        label = f"@{w['username']}" if w.get("username") else str(uid)
        status = (
            f"[green]{i18n.t('status_hit')}[/green]"
            if uid in hit_uids
            else f"[yellow]{i18n.t('status_no_hit')}[/yellow]"
        )
        wt.add_row(str(i), f"{label} ({uid})", status)
    if report.get("watched"):
        ui.report_print(wt)

    hits = report.get("hits") or []
    if hits:
        t = ui.report_table(i18n.t("tbl_sightings"))
        t.add_column("#", style="dim", justify="right", width=4)
        t.add_column(i18n.t("th_user"), style="cyan")
        t.add_column(i18n.t("th_channel"), style="green")
        t.add_column(i18n.t("th_method"), style="magenta")
        t.add_column(i18n.t("th_role_note"), style="dim")
        for i, h in enumerate(hits[:60], 1):
            user = (
                f"@{h['username']}"
                if h.get("username")
                else str(h.get("user_id") or "?")
            )
            if h.get("user_id") and h.get("username"):
                user = f"@{h['username']} ({h['user_id']})"
            t.add_row(
                str(i),
                user[:36],
                str(h.get("channel_ref") or h.get("ref") or "-")[:28],
                str(h.get("method") or "-"),
                str(
                    h.get("role")
                    or h.get("snippet")
                    or ("soft" if h.get("soft") else "-")
                )[:32],
            )
        ui.report_print(t)
    else:
        ui.report_notes([i18n.t("watch_no_hits")])

    scanned = report.get("scanned") or []
    if scanned:
        st = ui.report_table(i18n.t("tbl_soft_scanned"))
        st.add_column("#", style="dim", justify="right", width=4)
        st.add_column(i18n.t("th_ref"), style="green")
        st.add_column(i18n.t("th_soft"), justify="right")
        st.add_column(i18n.t("th_view"), style="dim")
        st.add_column(i18n.t("th_msghits"), justify="right")
        st.add_column(i18n.t("th_err"), style="yellow")
        for i, s in enumerate(scanned[:40], 1):
            st.add_row(
                str(i),
                str(s.get("ref") or s.get("id") or "-")[:28],
                str(s.get("soft_score") or "-"),
                str(s.get("can_view_participants")),
                str(s.get("message_hits") or 0),
                ("; ".join(s.get("errors") or [])[:36] or "-"),
            )
        ui.report_print(st)
    ui.report_notes([i18n.t("open_graph_hint")])
    ui.report_end()
