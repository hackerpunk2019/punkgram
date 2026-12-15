"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Channel fingerprint tracking (TGStat-style).

Telegram canali cambiano @username / titolo / invite, ma l'ID interno resta stabile.
Questo modulo:
  1) Cattura una FIRMA (fingerprint) multi-segnale
  2) La persiste in SQLite
  3) La ri-risolve nel tempo (id → username history → search → content snippet)

Segnali firma:
  - channel_id + access_hash
  - username / title / about
  - photo_id
  - linked_chat_id
  - post_authors
  - content_hashes (snippet dei primi post)
  - about_hash / title_norm
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import re
from datetime import datetime

import aiosqlite
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich import box
from telethon import TelegramClient
from telethon.tl.functions.channels import GetFullChannelRequest
from telethon.tl.functions.contacts import SearchRequest
from telethon.tl.functions.messages import SearchGlobalRequest
from telethon.tl.types import Channel, InputMessagesFilterEmpty

from client import resolve_entity
from utils import DB_PATH
import i18n
import ui

console = Console()


def _norm(s: str | None) -> str:
    if not s:
        return ""
    s = s.lower().strip()
    s = re.sub(r"\s+", " ", s)
    return s


def _hash_text(s: str) -> str:
    return hashlib.sha256(s.encode("utf-8", errors="ignore")).hexdigest()[:16]


async def ensure_track_tables():
    async with aiosqlite.connect(DB_PATH) as db:
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS channel_fingerprints (
                channel_id INTEGER PRIMARY KEY,
                access_hash INTEGER,
                username TEXT,
                title TEXT,
                about TEXT,
                about_hash TEXT,
                title_norm TEXT,
                photo_id INTEGER,
                linked_chat_id INTEGER,
                broadcast INTEGER,
                megagroup INTEGER,
                participants_count INTEGER,
                post_authors TEXT,
                content_hashes TEXT,
                labels TEXT,
                first_seen TEXT,
                last_seen TEXT,
                raw_json TEXT
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS channel_sightings (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                channel_id INTEGER,
                seen_at TEXT,
                username TEXT,
                title TEXT,
                source TEXT,
                note TEXT
            )
            """
        )
        await db.execute(
            """
            CREATE TABLE IF NOT EXISTS channel_username_history (
                channel_id INTEGER,
                username TEXT,
                first_seen TEXT,
                last_seen TEXT,
                PRIMARY KEY (channel_id, username)
            )
            """
        )
        await db.commit()


async def build_fingerprint(
    client: TelegramClient,
    target: str | None = None,
    *,
    entity=None,
    join_invite: bool = False,
    message_sample: int = 30,
    labels: list[str] | None = None,
) -> dict:
    """Build a rich fingerprint for a channel/group."""
    if entity is None:
        if not target:
            raise ValueError("serve target o entity")
        entity = await resolve_entity(client, target, join_invite=join_invite)
    scraped_at = datetime.utcnow().isoformat() + "Z"
    if target is None:
        target = (
            f"@{entity.username}"
            if getattr(entity, "username", None)
            else str(entity.id)
        )

    fp: dict = {
        "queried_target": target,
        "scraped_at": scraped_at,
        "channel_id": getattr(entity, "id", None),
        "access_hash": getattr(entity, "access_hash", None),
        "username": getattr(entity, "username", None),
        "title": getattr(entity, "title", None) or getattr(entity, "first_name", None),
        "about": None,
        "about_hash": None,
        "title_norm": _norm(getattr(entity, "title", None)),
        "photo_id": None,
        "linked_chat_id": None,
        "broadcast": bool(getattr(entity, "broadcast", False)),
        "megagroup": bool(getattr(entity, "megagroup", False)),
        "participants_count": None,
        "post_authors": [],
        "content_hashes": [],
        "content_snippets": [],
        "labels": labels or [],
        "entity_type": type(entity).__name__,
        "first_seen": scraped_at,
        "last_seen": scraped_at,
    }

    if isinstance(entity, Channel):
        full = await client(GetFullChannelRequest(entity))
        fc = full.full_chat
        about = getattr(fc, "about", None) or ""
        fp["about"] = about
        fp["about_hash"] = _hash_text(_norm(about)) if about else None
        fp["linked_chat_id"] = getattr(fc, "linked_chat_id", None)
        fp["participants_count"] = getattr(fc, "participants_count", None)
        photo = getattr(fc, "chat_photo", None) or getattr(entity, "photo", None)
        fp["photo_id"] = getattr(photo, "photo_id", None) or getattr(photo, "id", None)

    try:
        from modules.channel_geo import apply_geo_to_channel

        apply_geo_to_channel(fp)
    except Exception:
        pass

    authors: dict[str, int] = {}
    hashes: list[str] = []
    snippets: list[str] = []
    count = 0
    async for msg in client.iter_messages(entity, limit=message_sample):
        count += 1
        if getattr(msg, "post_author", None):
            authors[msg.post_author] = authors.get(msg.post_author, 0) + 1
        text = (msg.message or "").strip()
        if len(text) >= 40:
            h = _hash_text(_norm(text)[:500])
            hashes.append(h)
            if len(snippets) < 5:
                snippets.append(text[:120])
        await asyncio.sleep(0.03)

    fp["messages_sampled"] = count
    fp["post_authors"] = sorted(authors.keys())
    fp["content_hashes"] = hashes[:20]
    fp["content_snippets"] = snippets
    return fp


async def save_fingerprint(fp: dict, *, source: str = "track") -> None:
    """Persist fingerprint + sighting + username history."""
    await ensure_track_tables()
    now = fp.get("scraped_at") or datetime.utcnow().isoformat() + "Z"
    cid = fp.get("channel_id")
    if not cid:
        raise ValueError("fingerprint senza channel_id")

    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            "SELECT first_seen FROM channel_fingerprints WHERE channel_id=?",
            (cid,),
        )
        row = await cur.fetchone()
        first_seen = row[0] if row else now

        await db.execute(
            """
            INSERT OR REPLACE INTO channel_fingerprints (
                channel_id, access_hash, username, title, about, about_hash,
                title_norm, photo_id, linked_chat_id, broadcast, megagroup,
                participants_count, post_authors, content_hashes, labels,
                first_seen, last_seen, raw_json
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cid,
                fp.get("access_hash"),
                fp.get("username"),
                fp.get("title"),
                fp.get("about"),
                fp.get("about_hash"),
                fp.get("title_norm"),
                fp.get("photo_id"),
                fp.get("linked_chat_id"),
                int(bool(fp.get("broadcast"))),
                int(bool(fp.get("megagroup"))),
                fp.get("participants_count"),
                json.dumps(fp.get("post_authors") or [], ensure_ascii=False),
                json.dumps(fp.get("content_hashes") or [], ensure_ascii=False),
                json.dumps(fp.get("labels") or [], ensure_ascii=False),
                first_seen,
                now,
                json.dumps(fp, ensure_ascii=False, default=str),
            ),
        )
        await db.execute(
            """
            INSERT INTO channel_sightings (channel_id, seen_at, username, title, source, note)
            VALUES (?, ?, ?, ?, ?, ?)
            """,
            (
                cid,
                now,
                fp.get("username"),
                fp.get("title"),
                source,
                fp.get("queried_target"),
            ),
        )
        uname = (fp.get("username") or "").strip()
        if uname:
            await db.execute(
                """
                INSERT INTO channel_username_history (channel_id, username, first_seen, last_seen)
                VALUES (?, ?, ?, ?)
                ON CONFLICT(channel_id, username) DO UPDATE SET last_seen=excluded.last_seen
                """,
                (cid, uname.lstrip("@"), now, now),
            )
        await db.commit()


async def list_fingerprints(*, label: str | None = None) -> list[dict]:
    await ensure_track_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        rows = await db.execute_fetchall(
            "SELECT * FROM channel_fingerprints ORDER BY last_seen DESC"
        )
    out = []
    for r in rows:
        d = dict(r)
        d["post_authors"] = json.loads(d.get("post_authors") or "[]")
        d["content_hashes"] = json.loads(d.get("content_hashes") or "[]")
        d["labels"] = json.loads(d.get("labels") or "[]")
        if label and label.lower() not in [x.lower() for x in d["labels"]]:
            continue
        out.append(d)
    return out


async def get_fingerprint(channel_id: int) -> dict | None:
    await ensure_track_tables()
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        cur = await db.execute(
            "SELECT * FROM channel_fingerprints WHERE channel_id=?", (channel_id,)
        )
        row = await cur.fetchone()
    if not row:
        return None
    d = dict(row)
    d["post_authors"] = json.loads(d.get("post_authors") or "[]")
    d["content_hashes"] = json.loads(d.get("content_hashes") or "[]")
    d["labels"] = json.loads(d.get("labels") or "[]")
    if d.get("raw_json"):
        try:
            d["raw"] = json.loads(d["raw_json"])
        except Exception:
            pass
    return d


async def resolve_tracked(
    client: TelegramClient,
    channel_id: int,
) -> dict:
    """
    Re-find a previously fingerprinted channel.
    Order: entity by id → username history → contacts.Search(title) →
    SearchGlobal(content snippet) → about/title fuzzy among hits.
    """
    fp = await get_fingerprint(channel_id)
    if not fp:
        return {"channel_id": channel_id, "status": "unknown", "error": "not in DB"}

    result = {
        "channel_id": channel_id,
        "status": "not_found",
        "method": None,
        "entity": None,
        "attempts": [],
        "fingerprint": {
            "title": fp.get("title"),
            "username": fp.get("username"),
            "labels": fp.get("labels"),
            "last_seen": fp.get("last_seen"),
        },
    }

    # 1) Direct ID resolve (works if dialog known / access_hash cached by Telethon)
    try:
        ent = await client.get_entity(channel_id)
        result["status"] = "found"
        result["method"] = "entity_id"
        result["entity"] = _entity_brief(ent)
        result["attempts"].append({"method": "entity_id", "ok": True})
        await _refresh_from_entity(client, ent, fp.get("labels") or [], source="reresolve_id")
        return result
    except Exception as e:
        result["attempts"].append(
            {"method": "entity_id", "ok": False, "error": f"{type(e).__name__}: {e}"}
        )

    # 2) Username history
    async with aiosqlite.connect(DB_PATH) as db:
        cur = await db.execute(
            """
            SELECT username FROM channel_username_history
            WHERE channel_id=? ORDER BY last_seen DESC
            """,
            (channel_id,),
        )
        unames = [r[0] for r in await cur.fetchall()]
    if fp.get("username") and fp["username"] not in unames:
        unames.insert(0, fp["username"])

    for uname in unames:
        try:
            ent = await client.get_entity(uname)
            brief = _entity_brief(ent)
            if getattr(ent, "id", None) == channel_id:
                result["status"] = "found"
                result["method"] = f"username:{uname}"
                result["entity"] = brief
                result["attempts"].append({"method": f"username:{uname}", "ok": True})
                await _refresh_from_entity(
                    client, ent, fp.get("labels") or [], source="reresolve_username"
                )
                return result
            # id mismatch → candidate only if title overlaps
            score = _score_candidate(ent, fp) if isinstance(ent, Channel) else 0
            result["attempts"].append(
                {
                    "method": f"username:{uname}",
                    "ok": False,
                    "error": f"id mismatch got={getattr(ent,'id',None)} score={score}",
                    "candidate": {**brief, "score": score},
                }
            )
            if score >= 8 and isinstance(ent, Channel):
                candidates_early = result.setdefault("candidates", [])
                candidates_early.append(
                    {**brief, "score": score, "via": f"username:{uname}"}
                )
        except Exception as e:
            result["attempts"].append(
                {
                    "method": f"username:{uname}",
                    "ok": False,
                    "error": f"{type(e).__name__}: {e}",
                }
            )
        await asyncio.sleep(0.2)

    # 3) contacts.Search — prefer full title, then distinctive tokens (len>=5)
    # NEVER accept a hit unless id matches or score is a hard title/username match.
    title = fp.get("title") or ""
    tokens: list[str] = []
    if title.strip():
        tokens.append(title.strip()[:80])
    tokens.extend(re.findall(r"[A-Za-z0-9_]{5,}", title))
    # de-dupe preserve order
    seen_tok: set[str] = set()
    uniq_toks = []
    for t in tokens:
        k = t.lower()
        if k in seen_tok:
            continue
        seen_tok.add(k)
        uniq_toks.append(t)
    tokens = uniq_toks[:5]

    candidates: list[dict] = list(result.get("candidates") or [])

    def _consider(c: Channel, via: str) -> bool:
        """Return True if this is a hard match (found). Soft hits go to candidates only."""
        score = _score_candidate(c, fp)
        brief = {**_entity_brief(c), "score": score, "via": via}
        if score <= 0:
            return False
        candidates.append(brief)
        # Hard accept: exact id OR exact username OR exact title_norm
        if getattr(c, "id", None) == channel_id:
            return True
        if score >= 18:  # username exact (10) + title exact (8) or id
            return True
        return False

    for tok in tokens:
        try:
            res = await client(SearchRequest(q=tok[:100], limit=20))
            for c in res.chats or []:
                if not isinstance(c, Channel):
                    continue
                if _consider(c, f"search:{tok}"):
                    result["status"] = "found"
                    result["method"] = f"contacts_search:{tok}"
                    result["entity"] = _entity_brief(c)
                    result["attempts"].append(
                        {
                            "method": f"contacts_search:{tok}",
                            "ok": True,
                            "score": _score_candidate(c, fp),
                        }
                    )
                    await _refresh_from_entity(
                        client, c, fp.get("labels") or [], source="reresolve_search"
                    )
                    return result
        except Exception as e:
            result["attempts"].append(
                {
                    "method": f"contacts_search:{tok}",
                    "ok": False,
                    "error": f"{type(e).__name__}: {e}",
                }
            )
        await asyncio.sleep(0.35)

    # 4) SearchGlobal on distinctive content snippets (skip generic/short noise)
    raw = fp.get("raw") or {}
    snippets = raw.get("content_snippets") or []
    title_keys = set(re.findall(r"[A-Za-z0-9_]{5,}", (fp.get("title") or "").lower()))
    for snip in snippets[:3]:
        q = re.sub(r"\s+", " ", snip).strip()[:80]
        if len(q) < 28:
            continue
        # skip snippets that don't share a distinctive token with the title
        snip_keys = set(re.findall(r"[A-Za-z0-9_]{5,}", q.lower()))
        if title_keys and not (title_keys & snip_keys):
            # still allow if snippet is long and unique-ish
            if len(q) < 50:
                continue
        try:
            res = await client(
                SearchGlobalRequest(
                    q=q,
                    filter=InputMessagesFilterEmpty(),
                    min_date=None,
                    max_date=None,
                    offset_rate=0,
                    offset_peer=await client.get_input_entity("me"),
                    offset_id=0,
                    limit=20,
                )
            )
            for c in res.chats or []:
                if not isinstance(c, Channel):
                    continue
                if _consider(c, "search_global"):
                    result["status"] = "found"
                    result["method"] = "search_global_snippet"
                    result["entity"] = _entity_brief(c)
                    result["attempts"].append(
                        {
                            "method": "search_global_snippet",
                            "ok": True,
                            "score": _score_candidate(c, fp),
                        }
                    )
                    await _refresh_from_entity(
                        client, c, fp.get("labels") or [], source="reresolve_global"
                    )
                    return result
        except Exception as e:
            result["attempts"].append(
                {
                    "method": "search_global_snippet",
                    "ok": False,
                    "error": f"{type(e).__name__}: {e}",
                }
            )
        await asyncio.sleep(0.5)

    # Soft candidates only — never promote unrelated Search noise to "probable"
    # unless title shares a distinctive token with the fingerprint title.
    candidates.sort(key=lambda x: -x.get("score", 0))
    filtered = []
    for c in candidates:
        ct = _norm(c.get("title"))
        tnorm = fp.get("title_norm") or _norm(fp.get("title"))
        if not ct or not tnorm:
            continue
        a, b = set(ct.split()), set(tnorm.split())
        # require overlapping meaningful tokens (len>=4)
        a = {x for x in a if len(x) >= 4}
        b = {x for x in b if len(x) >= 4}
        if a & b and c.get("score", 0) >= 8:
            filtered.append(c)
    result["candidates"] = filtered[:10]
    if filtered and filtered[0].get("score", 0) >= 12:
        result["status"] = "probable"
        result["method"] = "best_score"
        result["entity"] = filtered[0]
    elif not filtered:
        result["notes"] = [
            "Nessun candidato affidabile. Telegram Search è fuzzy: "
            "i risultati rumorosi (cybersec/unrelated) sono stati scartati. "
            "Se stai cercando NoName, usa l'ID salvato o un @username ancora valido."
        ]
    return result


def _entity_brief(ent) -> dict:
    return {
        "id": getattr(ent, "id", None),
        "title": getattr(ent, "title", None),
        "username": getattr(ent, "username", None),
        "broadcast": getattr(ent, "broadcast", None),
        "megagroup": getattr(ent, "megagroup", None),
        "type": type(ent).__name__,
    }


def _score_candidate(channel: Channel, fp: dict) -> int:
    """Strict scoring — broadcast-flag alone must NOT promote unrelated channels."""
    score = 0
    if getattr(channel, "id", None) == fp.get("channel_id"):
        return 100
    if fp.get("username") and getattr(channel, "username", None):
        if channel.username.lower() == fp["username"].lower():
            score += 10
    title = _norm(getattr(channel, "title", None))
    tnorm = fp.get("title_norm") or _norm(fp.get("title"))
    if title and tnorm:
        if title == tnorm:
            score += 8
        elif tnorm in title or title in tnorm:
            score += 4
        a = {x for x in title.split() if len(x) >= 4}
        b = {x for x in tnorm.split() if len(x) >= 4}
        overlap = a & b
        if len(overlap) >= 2:
            score += 5
        elif len(overlap) == 1:
            score += 2
    # tiny bonus only — never enough alone to pass thresholds
    if bool(getattr(channel, "broadcast", False)) == bool(fp.get("broadcast")):
        score += 1
    return score


# Titles/about that are clearly NOT illicit pack hits (polluted cybercrime fingerprints)
_NOISE_FP_MARKERS = (
    "cyber security news",
    "cybersecurity news",
    "cybersecurity & privacy",
    "cybersecurity | privacy",
    "infosec news",
    "bug bounty",
    "tryhackme",
    "hackthebox",
    "be cyber aware",
    "privacy - news",
)

# Never purge operator / intentionally tracked brand channels
_PURGE_KEEP_MARKERS = (
    "hackerpunk",
    "punkgram",
    "team1914",
    "noname057",
)


async def purge_polluted_fingerprints() -> dict:
    """Remove cybercrime-labeled fingerprints that are clearly cybersec-news noise.

    Early cybercrime runs (pre-relevance filter) saved Cyber Security News channels
    with labels like drugs/weapons — they then appear in TRACK list next to NoName.
    """
    await ensure_track_tables()
    removed = []
    kept = 0
    async with aiosqlite.connect(DB_PATH) as db:
        db.row_factory = aiosqlite.Row
        rows = await db.execute_fetchall("SELECT * FROM channel_fingerprints")
        for r in rows:
            labels = json.loads(r["labels"] or "[]")
            blob = f"{r['title'] or ''} {r['about'] or ''} {r['username'] or ''}".lower()
            if any(k in blob for k in _PURGE_KEEP_MARKERS):
                kept += 1
                continue
            is_pack_label = any(
                str(x).lower() in {
                    "cybercrime", "drugs", "weapons", "documents", "terrorism",
                    "ransomware", "stealers", "carding", "ddos", "leaks", "malware",
                    "hacktivism", "crypto", "fraud", "counterfeit", "access",
                }
                for x in labels
            )
            looks_news = any(m in blob for m in _NOISE_FP_MARKERS)
            # also: title literally "Cyber Security News" / variants
            title_l = (r["title"] or "").lower()
            if "cyber security news" in title_l or "cybersecurity news" in title_l:
                looks_news = True
            if is_pack_label and looks_news:
                cid = r["channel_id"]
                await db.execute(
                    "DELETE FROM channel_fingerprints WHERE channel_id=?", (cid,)
                )
                await db.execute(
                    "DELETE FROM channel_sightings WHERE channel_id=?", (cid,)
                )
                await db.execute(
                    "DELETE FROM channel_username_history WHERE channel_id=?", (cid,)
                )
                removed.append(
                    {
                        "channel_id": cid,
                        "title": r["title"],
                        "username": r["username"],
                        "labels": labels,
                    }
                )
            else:
                kept += 1
        await db.commit()
    return {"removed": removed, "kept": kept}


async def _refresh_from_entity(client, ent, labels, *, source: str):
    try:
        fp = await build_fingerprint(
            client,
            entity=ent,
            message_sample=15,
            labels=labels,
        )
        fp["channel_id"] = ent.id
        fp["access_hash"] = getattr(ent, "access_hash", None)
        await save_fingerprint(fp, source=source)
    except Exception as e:
        console.print(
            f"[yellow] refresh fingerprint skipped: {type(e).__name__}: {e}[/yellow]"
        )


def display_fingerprint(fp: dict):
    ui.report_begin(
        i18n.t("rpt_track_fp"),
        subtitle=str(fp.get("title") or fp.get("channel_id") or ""),
        kind="track",
    )
    ui.report_kv(
        i18n.t("tbl_summary"),
        [
            ("channel_id", fp.get("channel_id")),
            ("title", fp.get("title")),
            ("username", f"@{fp['username']}" if fp.get("username") else "-"),
            ("participants≈", fp.get("participants_count")),
            (
                i18n.t("th_geo_full"),
                (
                    f"{fp.get('geo')} · {fp.get('geo_label')} ({fp.get('geo_confidence')})"
                    if fp.get("geo") and fp.get("geo") != "UNK"
                    else "?"
                ),
            ),
            ("broadcast", fp.get("broadcast")),
            ("about_hash", fp.get("about_hash")),
            ("photo_id", fp.get("photo_id")),
            ("linked", fp.get("linked_chat_id")),
            ("labels", fp.get("labels") or []),
            ("authors", fp.get("post_authors") or []),
            ("content_hashes", len(fp.get("content_hashes") or [])),
            ("first_seen", fp.get("first_seen")),
            ("last_seen", fp.get("last_seen")),
            ("about", (fp.get("about") or "-")[:500]),
        ],
    )
    ui.report_end()


def display_track_list(rows: list[dict]):
    ui.report_begin(i18n.t("rpt_track_list"), kind="track")
    ui.report_kv(i18n.t("tbl_summary"), [("fingerprints", len(rows))])
    t = ui.report_table(i18n.t("tbl_fingerprints", n=len(rows)))
    t.add_column("#", style="dim", justify="right", width=3, no_wrap=True)
    t.add_column(i18n.t("th_geo"), style="bold bright_green", width=4, justify="center", no_wrap=True)
    t.add_column(i18n.t("th_members"), justify="right", style="bright_green", width=8, no_wrap=True)
    t.add_column(i18n.t("th_username"), style="green", no_wrap=True, max_width=18)
    t.add_column(i18n.t("th_title"), overflow="ellipsis", max_width=28)
    t.add_column(i18n.t("th_labels"), style="magenta", max_width=16, overflow="ellipsis")
    t.add_column(i18n.t("th_last"), style="dim", width=19, no_wrap=True)
    t.add_column(i18n.t("th_id"), style="dim cyan", width=10, no_wrap=True)
    ordered = sorted(rows, key=lambda r: str(r.get("last_seen") or ""), reverse=True)
    for i, r in enumerate(ordered[:80], 1):
        from modules.channel_geo import apply_geo_to_channel, format_geo_cell

        if not r.get("geo"):
            apply_geo_to_channel(r)
        n_mem = r.get("participants_count")
        t.add_row(
            str(i),
            format_geo_cell(r, compact=True),
            str(n_mem) if n_mem is not None else "?",
            f"@{r['username']}" if r.get("username") else "-",
            (r.get("title") or "-")[:28],
            ",".join(r.get("labels") or [])[:16] or "-",
            str(r.get("last_seen") or "-")[:19],
            str(r.get("channel_id") or "-"),
        )
    ui.report_print(t)
    ui.report_end()


def display_resolve(result: dict):
    st = result.get("status")
    ui.report_begin(i18n.t("rpt_track_resolve"), subtitle=str(st or ""), kind="track")
    ui.report_kv(
        i18n.t("tbl_summary"),
        [
            ("status", st),
            ("method", result.get("method")),
            ("channel_id", result.get("channel_id")),
            ("fingerprint", result.get("fingerprint")),
            ("entity", result.get("entity")),
        ],
    )
    ui.report_notes(result.get("notes"))

    attempts = result.get("attempts") or []
    if attempts:
        at = ui.report_table("Attempts")
        at.add_column("#", style="dim", justify="right", width=4)
        at.add_column("OK", justify="center")
        at.add_column("method", style="cyan")
        at.add_column("error", style="yellow")
        for i, a in enumerate(attempts, 1):
            at.add_row(
                str(i),
                "✔" if a.get("ok") else "✖",
                str(a.get("method") or "-"),
                str(a.get("error") or "-")[:60],
            )
        ui.report_print(at)

    cands = result.get("candidates") or []
    if cands:
        ct = ui.report_table(i18n.t("tbl_candidates"))
        ct.add_column("#", style="dim", justify="right", width=4)
        ct.add_column(i18n.t("th_score"), justify="right")
        ct.add_column(i18n.t("th_id"), style="cyan")
        ct.add_column(i18n.t("th_username"), style="green")
        ct.add_column(i18n.t("th_title"))
        ct.add_column(i18n.t("th_via"), style="dim")
        ordered = sorted(cands, key=lambda c: -int(c.get("score") or 0))
        for i, c in enumerate(ordered[:15], 1):
            ct.add_row(
                str(i),
                str(c.get("score")),
                str(c.get("id")),
                f"@{c['username']}" if c.get("username") else "-",
                (c.get("title") or "-")[:36],
                str(c.get("via") or "-"),
            )
        ui.report_print(ct)
    elif st in ("not_found", "unknown"):
        ui.report_notes(
            [
                "Nessun candidato con overlap sul titolo del fingerprint. "
                "Falsi positivi cybercrime: usa track list dopo purge."
            ]
        )
    ui.report_end()
