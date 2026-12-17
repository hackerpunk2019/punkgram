"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

People-hunt — alternate Telegram API paths to recover admin / user / bot
identities when classic GetParticipants fails (broadcast channels like
NoName057(16), hidden members, private invites).

Techniques (v0.2):
  1) Invite peek          — CheckChatInviteRequest → sample participants
  2) Admins filter        — ChannelParticipantsAdmins (status + rights)
  3) Bots filter          — ChannelParticipantsBots
  4) Alphabet search      — ChannelParticipantsSearch(a-z0-9_) probe
  5) Contacts search      — contacts.Search on title / about tokens
  6) Mention harvest      — @mentions + mention_id from about + posts
  7) GetFullUser enrich   — bio / common chats for resolved users
  8) GetParticipant probe — verify known user_ids against the channel
"""

from __future__ import annotations

import asyncio
import re
from datetime import datetime

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich import box
from telethon import TelegramClient
from telethon.errors import (
    ChatAdminRequiredError,
    FloodWaitError,
    InviteHashExpiredError,
    InviteHashInvalidError,
    UserNotParticipantError,
)
from telethon.tl.functions.channels import GetFullChannelRequest, GetParticipantRequest, GetParticipantsRequest
from telethon.tl.functions.contacts import SearchRequest
from telethon.tl.functions.messages import (
    CheckChatInviteRequest,
    GetMessageReactionsListRequest,
    GetRepliesRequest,
)
from telethon.tl.functions.users import GetFullUserRequest
from telethon.tl.types import (
    Channel,
    ChannelParticipantAdmin,
    ChannelParticipantCreator,
    ChannelParticipantsAdmins,
    ChannelParticipantsBots,
    ChannelParticipantsSearch,
    ChatInvite,
    ChatInviteAlready,
    ChatInvitePeek,
    MessageEntityMention,
    MessageEntityMentionName,
    MessageEntityTextUrl,
    MessageEntityUrl,
    PeerChannel,
    PeerChat,
    PeerUser,
    User,
)

from client import _extract_invite_hash, resolve_entity
from modules.channel_intel import AT_RE, extract_pivots_from_text
from modules.members import _admin_meta, _role_of

import i18n
import ui

console = Console()

INVITE_PEEK_WARNING = (
    "INVITE PEEK (sample members): serve un account Telegram NON ancora "
    "membro del canale — oppure esci dal canale PRIMA, poi rilancia con "
    "il link t.me/+HASH. Se sei già dentro, CheckChatInvite non espone "
    "più lo sample participants. Usa --peek-session ALTRO_SESSION_NAME "
    "con una seconda sessione Telethon non joinata."
)

# Short alphabet probe — keep small to avoid GetParticipants FloodWait storms
SEARCH_CHARS = list("aeioubcdmn012_")


def _user_row(user: User, *, source: str, role: str | None = None, participant=None) -> dict:
    meta = _admin_meta(participant) if participant is not None else {
        "admin_title": None,
        "admin_rights": None,
    }
    if role is None and participant is not None:
        role = _role_of(participant)
    return {
        "id": user.id,
        "username": user.username,
        "first_name": user.first_name or "",
        "last_name": user.last_name or "",
        "is_bot": bool(getattr(user, "bot", False)),
        "verified": bool(getattr(user, "verified", False)),
        "scam": bool(getattr(user, "scam", False)),
        "fake": bool(getattr(user, "fake", False)),
        "role": role or ("bot" if getattr(user, "bot", False) else "user"),
        "admin_title": meta.get("admin_title"),
        "admin_rights": meta.get("admin_rights"),
        "source": source,
    }


def _merge_person(store: dict[int, dict], row: dict) -> None:
    """Merge by user id — keep richer role / rights / sources."""
    uid = row["id"]
    if uid not in store:
        store[uid] = {**row, "sources": [row["source"]]}
        return
    cur = store[uid]
    sources = set(cur.get("sources") or [])
    sources.add(row["source"])
    cur["sources"] = sorted(sources)
    # Prefer creator > admin > bot > user
    rank = {"creator": 0, "admin": 1, "bot": 2, "user": 3, "member": 3}
    if rank.get(row.get("role"), 9) < rank.get(cur.get("role"), 9):
        cur["role"] = row["role"]
    for k in ("username", "first_name", "last_name", "admin_title", "admin_rights"):
        if row.get(k) and not cur.get(k):
            cur[k] = row[k]
    for k in ("is_bot", "verified", "scam", "fake"):
        cur[k] = bool(cur.get(k) or row.get(k))
    if row.get("membership") and (
        not cur.get("membership")
        or row.get("membership") == "confirmed"
    ):
        cur["membership"] = row["membership"]


async def _safe_participants(
    client: TelegramClient,
    entity,
    filt,
    *,
    label: str,
    max_count: int = 200,
) -> tuple[list, str | None]:
    """Run GetParticipants; return (users_with_participant_pairs, error)."""
    found = []
    offset = 0
    batch = 200
    try:
        while len(found) < max_count:
            result = await client(
                GetParticipantsRequest(
                    channel=entity,
                    filter=filt,
                    offset=offset,
                    limit=batch,
                    hash=0,
                )
            )
            if not result.users:
                break
            by_id = {p.user_id: p for p in result.participants}
            for u in result.users:
                found.append((u, by_id.get(u.id)))
                if len(found) >= max_count:
                    break
            offset += len(result.users)
            if len(result.users) < batch:
                break
            await asyncio.sleep(0.3)
        return found, None
    except ChatAdminRequiredError:
        return [], "ChatAdminRequiredError — lista non esposta"
    except FloodWaitError as e:
        return [], f"FloodWaitError({e.seconds}s) — aborted"
    except Exception as e:
        return [], f"{type(e).__name__}: {e}"


# Normalized invite health labels (no traceback surface)
INVITE_HEALTH_LABELS = {
    "valid": "valid",
    "preview": "valid",
    "peek": "valid",
    "already_member": "already_member",
    "expired": "expired",
    "invalid": "invalid",
    "no_invite_hash": "no_invite_hash",
    "error": "error",
}


def normalize_invite_health(status: str | None) -> str:
    if not status:
        return "unknown"
    return INVITE_HEALTH_LABELS.get(status, status)


async def hunt_invite_peek(client: TelegramClient, target: str) -> dict:
    """Peek private invite without requiring membership — sample participants."""
    out = {
        "invite_hash": None,
        "status": None,
        "health": None,
        "title": None,
        "about": None,
        "participants_count": None,
        "already_member": False,
        "people": [],
        "error": None,
    }
    invite_hash = _extract_invite_hash(target)
    if not invite_hash:
        out["status"] = "no_invite_hash"
        out["health"] = "no_invite_hash"
        out["error"] = "Target non è un link invite t.me/+..."
        return out

    out["invite_hash"] = invite_hash
    try:
        invite = await client(CheckChatInviteRequest(invite_hash))
    except InviteHashExpiredError as e:
        out["status"] = "expired"
        out["health"] = "expired"
        out["error"] = str(e)
        return out
    except InviteHashInvalidError as e:
        out["status"] = "invalid"
        out["health"] = "invalid"
        out["error"] = str(e)
        return out
    except Exception as e:
        out["status"] = "error"
        out["health"] = "error"
        out["error"] = f"{type(e).__name__}: {e}"
        return out

    if isinstance(invite, ChatInviteAlready):
        out["status"] = "already_member"
        out["health"] = "already_member"
        out["already_member"] = True
        chat = invite.chat
        out["title"] = getattr(chat, "title", None)
        out["participants_count"] = getattr(chat, "participants_count", None)
        return out

    if isinstance(invite, ChatInvitePeek):
        out["status"] = "peek"
        out["health"] = "valid"
        out["title"] = getattr(invite.chat, "title", None)
        return out

    if isinstance(invite, ChatInvite):
        out["status"] = "preview"
        out["health"] = "valid"
        out["title"] = invite.title
        out["about"] = getattr(invite, "about", None)
        out["participants_count"] = invite.participants_count
        for u in invite.participants or []:
            if isinstance(u, User):
                out["people"].append(_user_row(u, source="invite_peek"))
        return out

    out["status"] = type(invite).__name__
    out["health"] = normalize_invite_health(out["status"])
    return out


def display_invite_health(peek: dict, *, target: str | None = None) -> None:
    """Report-phase table for invite link health (no stack traces)."""
    health = peek.get("health") or normalize_invite_health(peek.get("status"))
    style = {
        "valid": "green",
        "already_member": "cyan",
        "expired": "red",
        "invalid": "red",
        "no_invite_hash": "yellow",
        "error": "red",
        "unknown": "dim",
    }.get(health, "white")
    ui.report_begin(
        i18n.t("rpt_invite_health"),
        subtitle=str(target or peek.get("invite_hash") or ""),
        kind="invite",
    )
    ui.report_kv(
        i18n.t("tbl_invite_health"),
        [
            ("health", f"[{style}]{health}[/{style}]"),
            ("status", peek.get("status")),
            ("hash", peek.get("invite_hash")),
            ("title", peek.get("title")),
            ("participants≈", peek.get("participants_count")),
            ("sample", len(peek.get("people") or [])),
            ("error", peek.get("error")),
        ],
    )
    ui.report_end()


async def hunt_admins_bots(client: TelegramClient, entity) -> dict:
    """Try Admins + Bots participant filters."""
    result = {"admins": [], "bots": [], "errors": {}}

    admin_pairs, err = await _safe_participants(
        client, entity, ChannelParticipantsAdmins(), label="admins", max_count=200
    )
    if err:
        result["errors"]["admins"] = err
    for u, p in admin_pairs:
        result["admins"].append(_user_row(u, source="admins_filter", participant=p))

    bot_pairs, err = await _safe_participants(
        client, entity, ChannelParticipantsBots(), label="bots", max_count=200
    )
    if err:
        result["errors"]["bots"] = err
    for u, p in bot_pairs:
        result["bots"].append(_user_row(u, source="bots_filter", role="bot", participant=p))

    return result


async def hunt_alphabet_search(
    client: TelegramClient,
    entity,
    *,
    max_per_char: int = 50,
    chars: list[str] | None = None,
) -> dict:
    """Probe ChannelParticipantsSearch with single characters (classic enum bypass)."""
    chars = chars or SEARCH_CHARS
    out = {"people": [], "chars_hit": [], "chars_empty": [], "error": None, "stopped": False}
    store: dict[int, dict] = {}

    for ch in chars:
        try:
            result = await client(
                GetParticipantsRequest(
                    channel=entity,
                    filter=ChannelParticipantsSearch(ch),
                    offset=0,
                    limit=max_per_char,
                    hash=0,
                )
            )
        except ChatAdminRequiredError:
            out["error"] = "ChatAdminRequiredError — alphabet search bloccata"
            out["stopped"] = True
            break
        except FloodWaitError as e:
            ui.scan_log(
                f"FloodWait {e.seconds}s su alphabet '{ch}' — stop alphabet"
            )
            out["error"] = f"FloodWaitError({e.seconds}s) — alphabet aborted"
            out["stopped"] = True
            break
        except Exception as e:
            out["error"] = f"{type(e).__name__}: {e}"
            out["stopped"] = True
            break

        if not result.users:
            out["chars_empty"].append(ch)
        else:
            out["chars_hit"].append(ch)
            by_id = {p.user_id: p for p in result.participants}
            for u in result.users:
                _merge_person(
                    store,
                    _user_row(u, source=f"search:{ch}", participant=by_id.get(u.id)),
                )
        await asyncio.sleep(0.25)

    out["people"] = list(store.values())
    return out


async def hunt_contacts_search(client: TelegramClient, query: str, *, limit: int = 20) -> dict:
    """Global contacts.Search — finds public users/channels matching a token."""
    out = {"query": query, "users": [], "chats": [], "error": None}
    if not query or len(query.strip()) < 3:
        out["error"] = "query troppo corta"
        return out
    try:
        res = await client(SearchRequest(q=query.strip()[:100], limit=limit))
    except FloodWaitError as e:
        ui.scan_log(
            f"FloodWait {e.seconds}s on contacts.Search('{query}') — skip"
        )
        out["error"] = f"FloodWaitError({e.seconds}s) — aborted"
        return out
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"
        return out

    for u in res.users or []:
        if isinstance(u, User):
            out["users"].append(_user_row(u, source=f"contacts_search:{query}"))
    for c in res.chats or []:
        out["chats"].append(
            {
                "id": c.id,
                "title": getattr(c, "title", None),
                "username": getattr(c, "username", None),
                "megagroup": getattr(c, "megagroup", None),
                "broadcast": getattr(c, "broadcast", None),
                "source": f"contacts_search:{query}",
            }
        )
    return out


async def _resolve_username_resilient(
    client: TelegramClient,
    uname: str,
    *,
    source: str = "mention:@",
) -> dict | None:
    """Resolve @username via get_entity, fallback contacts.Search on FloodWait/fail.

    ResolveUsername floods easily; contacts.Search often still works and returns
    the same User (e.g. @marik_crow).
    """
    uname = (uname or "").lstrip("@").strip()
    if len(uname) < 4:
        return None

    try:
        ent = await client.get_entity(uname)
        if isinstance(ent, User):
            return _user_row(ent, source=source)
        return {
            "id": ent.id,
            "username": getattr(ent, "username", None),
            "title": getattr(ent, "title", None),
            "type": type(ent).__name__,
            "source": source,
            "role": "channel/chat",
        }
    except FloodWaitError as e:
        ui.scan_log(
            f"ResolveUsername @{uname} FloodWait {e.seconds}s → contacts.Search"
        )
    except Exception:
        pass

    # Fallback: contacts.Search exact username match (does not use ResolveUsername)
    try:
        res = await client(SearchRequest(q=uname[:100], limit=15))
        exact = None
        for u in res.users or []:
            if not isinstance(u, User):
                continue
            uu = (getattr(u, "username", None) or "").lower()
            if uu == uname.lower():
                exact = u
                break
        if exact is None:
            # prefix match (TG sometimes returns close handles)
            for u in res.users or []:
                if not isinstance(u, User):
                    continue
                uu = (getattr(u, "username", None) or "").lower()
                if uu.startswith(uname.lower()) or uname.lower().startswith(uu):
                    exact = u
                    break
        if exact is not None:
            row = _user_row(exact, source=f"{source}+contacts_fallback")
            return row
    except FloodWaitError as e:
        ui.scan_log(f"contacts.Search @{uname} FloodWait {e.seconds}s — skip")
    except Exception:
        pass
    return None


_TME_USER = re.compile(
    r"(?:https?://)?(?:t\.me|telegram\.me)/([A-Za-z][\w_]{3,})",
    re.I,
)


async def hunt_mentions_from_channel(
    client: TelegramClient,
    entity,
    about: str,
    *,
    message_limit: int = 150,
) -> dict:
    """Extract @mentions / mention_id from about + recent posts, resolve entities."""
    out = {"raw": [], "resolved": [], "errors": []}
    mention_ids: set[int] = set()
    usernames: set[str] = set()

    for p in extract_pivots_from_text(about or ""):
        if p.get("username"):
            usernames.add(p["username"].lstrip("@"))
        if p.get("user_id"):
            mention_ids.add(int(p["user_id"]))

    count = 0
    async for msg in client.iter_messages(entity, limit=message_limit):
        count += 1
        text = msg.message or ""
        for m in AT_RE.finditer(text):
            tok = m.group(1)
            # only clean latin handles (drop UTF-16 slice garbage / cyrillic tails)
            if re.fullmatch(r"[A-Za-z][\w]{3,31}", tok or ""):
                usernames.add(tok)
        for m in _TME_USER.finditer(text):
            usernames.add(m.group(1))
        # Prefer Telethon helper — MessageEntity offsets are UTF-16, not Python index
        try:
            for ent, txt in msg.get_entities_text():
                if isinstance(ent, MessageEntityMention):
                    token = (txt or "").lstrip("@").strip()
                    if re.fullmatch(r"[A-Za-z][\w]{3,31}", token or ""):
                        usernames.add(token)
                elif isinstance(ent, MessageEntityMentionName):
                    mention_ids.add(ent.user_id)
                elif isinstance(ent, MessageEntityTextUrl):
                    url = getattr(ent, "url", None) or ""
                    m = _TME_USER.search(url)
                    if m:
                        usernames.add(m.group(1))
                elif isinstance(ent, MessageEntityUrl):
                    m = _TME_USER.search(txt or "")
                    if m:
                        usernames.add(m.group(1))
        except Exception:
            # fallback naive slice (may be wrong on emoji-heavy posts)
            if msg.entities:
                for ent in msg.entities:
                    if isinstance(ent, MessageEntityMentionName):
                        mention_ids.add(ent.user_id)
        if getattr(msg, "via_bot_id", None):
            mention_ids.add(msg.via_bot_id)
        await asyncio.sleep(0.02)

    out["raw"] = {
        "messages_scanned": count,
        "usernames": sorted(usernames),
        "mention_ids": sorted(mention_ids),
    }

    for uname in sorted(usernames)[:50]:
        row = await _resolve_username_resilient(client, uname, source="mention:@")
        if row:
            out["resolved"].append(row)
        else:
            out["errors"].append(
                {"username": uname, "error": "unresolved (FloodWait/ResolveUsername)"}
            )
        await asyncio.sleep(0.12)

    for uid in sorted(mention_ids)[:40]:
        try:
            ent = await client.get_entity(uid)
            if isinstance(ent, User):
                out["resolved"].append(_user_row(ent, source="mention_id"))
        except FloodWaitError as e:
            out["errors"].append(
                {"user_id": uid, "error": f"FloodWaitError({e.seconds}s) — aborted"}
            )
            break
        except Exception as e:
            out["errors"].append({"user_id": uid, "error": f"{type(e).__name__}: {e}"})
        await asyncio.sleep(0.12)

    return out


async def enrich_full_users(client: TelegramClient, people: list[dict], *, max_users: int = 25) -> list[dict]:
    """Attach GetFullUser details (about, common_chats_count) to discovered users."""
    enriched = []
    for row in people[:max_users]:
        entry = dict(row)
        try:
            inp = await client.get_input_entity(row["id"])
            full = await client(GetFullUserRequest(inp))
            fu = full.full_user
            entry["full"] = {
                "about": getattr(fu, "about", None),
                "common_chats_count": getattr(fu, "common_chats_count", None),
                "bot_info": bool(getattr(fu, "bot_info", None)),
            }
        except Exception as e:
            entry["full_error"] = f"{type(e).__name__}: {e}"
        enriched.append(entry)
        await asyncio.sleep(0.2)
    # keep the rest without full
    if len(people) > max_users:
        enriched.extend(people[max_users:])
    return enriched


async def probe_get_participant(
    client: TelegramClient,
    entity,
    user_ids: list[int],
) -> list[dict]:
    """channels.GetParticipant — confirm whether a known user is in the channel."""
    hits = []
    for uid in user_ids[:50]:
        try:
            inp = await client.get_input_entity(uid)
            res = await client(GetParticipantRequest(entity, inp))
            p = res.participant
            u = next((x for x in (res.users or []) if x.id == uid), None)
            role = _role_of(p)
            row = {
                "id": uid,
                "role": role,
                "source": "get_participant",
                "in_channel": True,
            }
            if u:
                row.update(_user_row(u, source="get_participant", participant=p))
            else:
                meta = _admin_meta(p)
                row["admin_title"] = meta.get("admin_title")
                row["admin_rights"] = meta.get("admin_rights")
            hits.append(row)
        except UserNotParticipantError:
            hits.append({"id": uid, "in_channel": False, "source": "get_participant"})
        except ChatAdminRequiredError:
            hits.append(
                {
                    "id": uid,
                    "in_channel": None,
                    "error": "ChatAdminRequiredError",
                    "source": "get_participant",
                }
            )
            break
        except Exception as e:
            hits.append(
                {
                    "id": uid,
                    "in_channel": None,
                    "error": f"{type(e).__name__}: {e}",
                    "source": "get_participant",
                }
            )
        await asyncio.sleep(0.2)
    return hits


_STOP_TOKENS = {
    "http", "https", "telegram", "contact", "contatto", "channel", "group",
    "gruppo", "canale", "start", "startbot", "info", "test", "official",
    "ufficiale", "here", "link", "join", "chat", "news", "italia", "italy",
    "restiamo", "restiamobot",
}


def _title_tokens(title: str, about: str) -> list[str]:
    """Build high-signal search tokens — prefer @usernames / bot handles over words."""
    scored: list[tuple[int, str]] = []
    seen: set[str] = set()

    def add(tok: str, bonus: int = 0):
        tok = tok.strip().lstrip("@")
        if not tok or len(tok) < 4:
            return
        low = tok.lower()
        if low in seen or low in _STOP_TOKENS:
            return
        seen.add(low)
        score = bonus
        if tok.lower().endswith("bot") or "_bot" in low:
            score += 5
        if any(c.isdigit() for c in tok):
            score += 3
        if "_" in tok:
            score += 2
        if len(tok) >= 8:
            score += 1
        # penalize plain dictionary-ish words (no digit, no underscore)
        if "_" not in tok and not any(c.isdigit() for c in tok) and not low.endswith("bot"):
            score -= 2
        if score >= 2:
            scored.append((score, tok))

    # Explicit @mentions / t.me usernames from about first
    for p in extract_pivots_from_text(about or ""):
        if p.get("username"):
            add(p["username"], bonus=6)
    for m in AT_RE.finditer(about or ""):
        add(m.group(1), bonus=6)

    # Title chunks (e.g. NoName057)
    for t in re.findall(r"[A-Za-z][A-Za-z0-9_]{3,}", title or ""):
        add(t, bonus=4)

    # Compact brand: NoName057(16)🇷🇺 → NoName05716 (critical for contacts.Search)
    compact = re.sub(r"[^A-Za-z0-9_]", "", title or "")
    if compact:
        add(compact, bonus=7)
        # lowercase variant sometimes ranks differently in TG search
        if compact != compact.lower():
            add(compact.lower(), bonus=6)

    # Merge letter-run + paren digits: NoName057 + (16) → already in compact;
    # also keep letter+digit prefix alone (NoName057) via findall above.

    # Remaining about tokens only if distinctive
    for t in re.findall(r"[A-Za-z][A-Za-z0-9_]{4,}", about or ""):
        add(t, bonus=0)

    scored.sort(key=lambda x: (-x[0], -len(x[1])))
    return [t for _, t in scored[:10]]


async def hunt_reactions(
    client: TelegramClient,
    entity,
    *,
    message_limit: int = 40,
    reactors_per_msg: int = 40,
) -> dict:
    """Harvest users who reacted to recent posts (public reactors)."""
    out = {
        "messages_checked": 0,
        "messages_with_reactions": 0,
        "people": [],
        "errors": [],
    }
    store: dict[int, dict] = {}
    peer = await client.get_input_entity(entity)
    async for msg in client.iter_messages(entity, limit=message_limit):
        out["messages_checked"] += 1
        reactions = getattr(msg, "reactions", None)
        if not reactions or not getattr(reactions, "results", None):
            continue
        out["messages_with_reactions"] += 1
        offset = None
        try:
            while True:
                res = await client(
                    GetMessageReactionsListRequest(
                        peer=peer,
                        id=msg.id,
                        limit=reactors_per_msg,
                        reaction=None,
                        offset=offset,
                    )
                )
                for u in res.users or []:
                    if isinstance(u, User):
                        _merge_person(
                            store, _user_row(u, source=f"reaction:msg{msg.id}")
                        )
                offset = getattr(res, "next_offset", None)
                if not offset:
                    break
                await asyncio.sleep(0.2)
        except FloodWaitError as e:
            out["errors"].append(f"msg={msg.id} FloodWait {e.seconds}s — aborted")
            break
        except Exception as e:
            out["errors"].append(f"msg={msg.id} {type(e).__name__}: {e}")
        await asyncio.sleep(0.15)
    out["people"] = list(store.values())
    return out


async def hunt_forwards(
    client: TelegramClient,
    entity,
    *,
    message_limit: int = 80,
) -> dict:
    """Harvest forward sources (users/channels that appear in fwd_from)."""
    out = {
        "messages_checked": 0,
        "forwards_found": 0,
        "people": [],
        "channels": [],
        "errors": [],
    }
    store: dict[int, dict] = {}
    chans: dict[int, dict] = {}

    async for msg in client.iter_messages(entity, limit=message_limit):
        out["messages_checked"] += 1
        fwd = getattr(msg, "fwd_from", None)
        if not fwd:
            continue
        out["forwards_found"] += 1
        from_id = getattr(fwd, "from_id", None)
        from_name = getattr(fwd, "from_name", None)
        try:
            if isinstance(from_id, PeerUser):
                ent = await client.get_entity(from_id.user_id)
                if isinstance(ent, User):
                    row = _user_row(ent, source=f"forward:msg{msg.id}")
                    if from_name and not row.get("first_name"):
                        row["first_name"] = from_name
                    _merge_person(store, row)
            elif isinstance(from_id, (PeerChannel, PeerChat)):
                cid = getattr(from_id, "channel_id", None) or getattr(
                    from_id, "chat_id", None
                )
                try:
                    ent = await client.get_entity(from_id)
                    key = cid or ent.id
                    prev = chans.get(key) or {
                        "id": getattr(ent, "id", cid),
                        "title": getattr(ent, "title", None) or from_name,
                        "username": getattr(ent, "username", None),
                        "source": f"forward:msg{msg.id}",
                        "role": "channel/chat",
                        "forward_count": 0,
                    }
                    prev["forward_count"] = int(prev.get("forward_count") or 0) + 1
                    prev["title"] = prev.get("title") or getattr(ent, "title", None) or from_name
                    prev["username"] = prev.get("username") or getattr(ent, "username", None)
                    chans[key] = prev
                except Exception:
                    if cid:
                        prev = chans.get(cid) or {
                            "id": cid,
                            "title": from_name,
                            "username": None,
                            "source": f"forward:msg{msg.id}",
                            "role": "channel/chat",
                            "forward_count": 0,
                        }
                        prev["forward_count"] = int(prev.get("forward_count") or 0) + 1
                        chans[cid] = prev
            elif from_name:
                # Hidden forward — keep as note stub (no id)
                out["errors"].append(
                    f"msg={msg.id} hidden forward name={from_name!r}"
                )
        except FloodWaitError as e:
            out["errors"].append(f"msg={msg.id} FloodWait {e.seconds}s — aborted")
            break
        except Exception as e:
            out["errors"].append(f"msg={msg.id} {type(e).__name__}: {e}")
        await asyncio.sleep(0.05)

    out["people"] = list(store.values())
    out["channels"] = list(chans.values())
    return out


async def hunt_poll_votes(
    client: TelegramClient,
    entity,
    *,
    message_limit: int = 60,
    voters_per_poll: int = 60,
) -> dict:
    """messages.GetPollVotes — users who voted in public polls posted in the channel."""
    from telethon.tl.functions.messages import GetPollVotesRequest
    from telethon.tl.types import MessageMediaPoll

    out = {"polls_found": 0, "people": [], "errors": []}
    store: dict[int, dict] = {}
    peer = await client.get_input_entity(entity)
    async for msg in client.iter_messages(entity, limit=message_limit):
        media = getattr(msg, "media", None)
        if not isinstance(media, MessageMediaPoll):
            continue
        out["polls_found"] += 1
        offset = ""
        try:
            while True:
                res = await client(
                    GetPollVotesRequest(
                        peer=peer,
                        id=msg.id,
                        limit=voters_per_poll,
                        option=None,
                        offset=offset or None,
                    )
                )
                for u in res.users or []:
                    if isinstance(u, User):
                        _merge_person(store, _user_row(u, source=f"poll_vote:msg{msg.id}"))
                offset = getattr(res, "next_offset", None)
                if not offset:
                    break
                await asyncio.sleep(0.2)
        except FloodWaitError as e:
            out["errors"].append(f"poll msg={msg.id} FloodWait {e.seconds}s — aborted")
            break
        except Exception as e:
            out["errors"].append(f"poll msg={msg.id} {type(e).__name__}: {e}")
        await asyncio.sleep(0.15)
    out["people"] = list(store.values())
    return out


async def hunt_read_participants(
    client: TelegramClient,
    entity,
    *,
    message_limit: int = 20,
) -> dict:
    """messages.GetMessageReadParticipants — who read posts (small groups only)."""
    from telethon.tl.functions.messages import GetMessageReadParticipantsRequest

    out = {"messages_checked": 0, "reader_ids": [], "people": [], "errors": []}
    store: dict[int, dict] = {}
    seen_ids: set[int] = set()
    peer = await client.get_input_entity(entity)
    async for msg in client.iter_messages(entity, limit=message_limit):
        out["messages_checked"] += 1
        try:
            res = await client(
                GetMessageReadParticipantsRequest(peer=peer, msg_id=msg.id)
            )
            for pr in res or []:
                uid = getattr(pr, "user_id", None) or getattr(pr, "peer_id", None)
                if uid is not None:
                    seen_ids.add(int(uid))
        except FloodWaitError as e:
            out["errors"].append(f"read msg={msg.id} FloodWait {e.seconds}s — aborted")
            break
        except Exception as e:
            # ChatParticipantsRequired / not supported on broadcast — stop early
            out["errors"].append(f"read msg={msg.id} {type(e).__name__}: {e}")
            break
        await asyncio.sleep(0.15)
    out["reader_ids"] = sorted(seen_ids)
    for uid in out["reader_ids"][:40]:
        try:
            ent = await client.get_entity(uid)
            if isinstance(ent, User):
                _merge_person(store, _user_row(ent, source="read_participant"))
        except Exception:
            pass
        await asyncio.sleep(0.1)
    out["people"] = list(store.values())
    return out


def build_forwards_edgelist(report: dict) -> list[dict]:
    """Gephi-ready source→target edges from forward provenance.

    source = target channel (the one investigated), target = forward origin.
    """
    ch = report.get("channel") or {}
    src = ch.get("username") and f"@{ch['username']}" or (ch.get("title") or str(ch.get("id") or "target"))
    fwd = report.get("forwards") or {}
    edges: list[dict] = []
    for c in fwd.get("channels") or []:
        tgt = (
            f"@{c['username']}" if c.get("username")
            else (c.get("title") or str(c.get("id") or "?"))
        )
        edges.append(
            {
                "Source": str(src),
                "Target": str(tgt),
                "Weight": int(c.get("forward_count") or 1),
                "Type": "Directed",
                "kind": "forward",
            }
        )
    return edges


def export_forwards_edgelist_csv(report: dict, path) -> str | None:
    """Write Gephi CSV (Source,Target,Weight,Type) of the forward graph."""
    import csv as _csv
    from pathlib import Path as _Path

    edges = build_forwards_edgelist(report)
    if not edges:
        return None
    p = _Path(path)
    p.parent.mkdir(parents=True, exist_ok=True)
    with p.open("w", encoding="utf-8", newline="") as f:
        w = _csv.DictWriter(f, fieldnames=["Source", "Target", "Weight", "Type"])
        w.writeheader()
        for e in edges:
            w.writerow({k: e[k] for k in ("Source", "Target", "Weight", "Type")})
    return str(p)


async def hunt_invite_peek_with_session(
    invite_target: str,
    *,
    peek_session: str | None = None,
) -> dict:
    """Invite peek using optional second Telethon session (not joined).

    WARNING: the main account already inside the channel cannot see the sample.
    Needs a NEW account not joined, OR leave the channel first on this account.
    """
    import config
    from telethon import TelegramClient as TGClient

    out = {
        "status": None,
        "warning": INVITE_PEEK_WARNING,
        "peek_session": peek_session,
        "people": [],
        "error": None,
        "invite_peek": None,
    }

    ui.warn(INVITE_PEEK_WARNING)

    invite_hash = _extract_invite_hash(invite_target)
    if not invite_hash:
        out["status"] = "no_invite_hash"
        out["error"] = (
            "Serve un link invite t.me/+HASH per lo peek. "
            "Con solo titolo/id non si può CheckChatInvite."
        )
        return out

    if not peek_session:
        out["status"] = "needs_fresh_account"
        out["error"] = (
            "Nessuna --peek-session. Opzioni: "
            "(1) crea seconda sessione Telethon non joinata e passa "
            "--peek-session NOME_SESSIONE  "
            "(2) esci dal canale su QUESTO account, poi rilancia "
            "people-hunt -t 'https://t.me/+HASH' (senza essere membro)."
        )
        return out

    config.require_config()
    # Direct session file — do not clone the main run session
    session_path = peek_session
    client2 = TGClient(
        session_path,
        config.API_ID,
        config.API_HASH,
        connection_retries=3,
        retry_delay=2,
    )
    try:
        await client2.connect()
        if not await client2.is_user_authorized():
            out["status"] = "peek_session_unauthorized"
            out["error"] = (
                f"Sessione «{peek_session}» non autorizzata. "
                f"Fai prima login: SESSION_NAME={peek_session} python punkgram.py "
                f"(menu TEST) con un account NON joinato al canale."
            )
            return out
        peek = await hunt_invite_peek(client2, invite_target)
        out["invite_peek"] = peek
        out["status"] = peek.get("status")
        out["people"] = peek.get("people") or []
        if peek.get("status") == "already_member":
            out["error"] = (
                f"Anche «{peek_session}» risulta già membro. "
                f"Usa un account diverso oppure fai leave dal canale su quella sessione."
            )
        elif out["people"]:
            ui.scan_log(
                f"Peek OK via «{peek_session}» → {len(out['people'])} utenti sample"
            )
    except Exception as e:
        out["status"] = "error"
        out["error"] = f"{type(e).__name__}: {e}"
    finally:
        try:
            await client2.disconnect()
        except Exception:
            pass
    return out


async def hunt_homonym_and_replies(
    client: TelegramClient,
    entity,
    *,
    title: str,
    message_limit: int = 40,
    replies_per_msg: int = 30,
) -> dict:
    """Find same-name megagroups via contacts.Search + harvest GetReplies authors."""
    out = {
        "homonym_groups": [],
        "replies_people": [],
        "messages_with_replies": 0,
        "errors": [],
    }
    store: dict[int, dict] = {}

    # Homonym search: compact title tokens
    seeds = []
    compact = re.sub(r"[^A-Za-z0-9_]", "", title or "")
    if compact and len(compact) >= 5:
        seeds.append(compact)
    for t in re.findall(r"[A-Za-z][A-Za-z0-9_]{4,}", title or ""):
        if t.lower() not in {s.lower() for s in seeds}:
            seeds.append(t)
    seeds = seeds[:3]

    seen_ch: set[int] = set()
    if isinstance(entity, Channel):
        seen_ch.add(entity.id)

    for q in seeds:
        try:
            res = await client(SearchRequest(q=q[:100], limit=15))
            for ch in res.chats or []:
                if not isinstance(ch, Channel):
                    continue
                if ch.id in seen_ch:
                    continue
                # Keep megagroups (enumerable) and sibling broadcasts (graph)
                if not (ch.megagroup or ch.broadcast):
                    continue
                seen_ch.add(ch.id)
                out["homonym_groups"].append(
                    {
                        "id": ch.id,
                        "title": ch.title,
                        "username": ch.username,
                        "megagroup": bool(ch.megagroup),
                        "broadcast": bool(ch.broadcast),
                        "query": q,
                        "source": "homonym_search",
                    }
                )
        except FloodWaitError as e:
            out["errors"].append(f"homonym q={q}: FloodWait {e.seconds}s — aborted")
            break
        except Exception as e:
            out["errors"].append(f"homonym q={q}: {type(e).__name__}: {e}")
        await asyncio.sleep(0.3)

    # GetReplies on posts that advertise a discussion / replies flag
    peer = await client.get_input_entity(entity)
    async for msg in client.iter_messages(entity, limit=message_limit):
        replies_meta = getattr(msg, "replies", None)
        replies_count = getattr(replies_meta, "replies", None) if replies_meta else None
        if not replies_count:
            continue
        out["messages_with_replies"] += 1
        try:
            res = await client(
                GetRepliesRequest(
                    peer=peer,
                    msg_id=msg.id,
                    offset_id=0,
                    offset_date=None,
                    add_offset=0,
                    limit=replies_per_msg,
                    max_id=0,
                    min_id=0,
                    hash=0,
                )
            )
            for u in res.users or []:
                if isinstance(u, User):
                    _merge_person(
                        store, _user_row(u, source=f"replies:msg{msg.id}")
                    )
        except FloodWaitError as e:
            out["errors"].append(f"replies msg={msg.id} FloodWait {e.seconds}s — aborted")
            break
        except Exception as e:
            out["errors"].append(f"replies msg={msg.id} {type(e).__name__}: {e}")
        await asyncio.sleep(0.2)

    # Also try GetReplies / member scrape on top homonym megagroups (max 2)
    for hg in out["homonym_groups"][:2]:
        if not hg.get("megagroup"):
            continue
        try:
            hg_ent = await client.get_entity(hg["id"])
            ab = await hunt_admins_bots(client, hg_ent)
            for row in (ab.get("admins") or []) + (ab.get("bots") or []):
                row = dict(row)
                src = row.get("source") or "homonym"
                row["source"] = f"homonym:{hg.get('username') or hg['id']}:{src}"
                _merge_person(store, row)
            # recent messages authors
            async for msg in client.iter_messages(hg_ent, limit=25):
                if msg.sender_id and isinstance(msg.sender, User):
                    _merge_person(
                        store,
                        _user_row(
                            msg.sender,
                            source=f"homonym_msg:{hg.get('username') or hg['id']}",
                        ),
                    )
        except Exception as e:
            out["errors"].append(
                f"homonym scrape {hg.get('id')}: {type(e).__name__}: {e}"
            )
        await asyncio.sleep(0.3)

    out["replies_people"] = list(store.values())
    return out


async def gather_people_hunt(
    client: TelegramClient,
    target: str,
    *,
    join_invite: bool = False,
    message_limit: int = 150,
    alphabet: bool = True,
    enrich: bool = True,
    advanced: bool = True,
    peek_session: str | None = None,
    invite_link: str | None = None,
) -> dict:
    """Run the full people-hunt suite against a channel/group target."""
    scraped_at = datetime.utcnow().isoformat() + "Z"
    report = {
        "queried_target": target,
        "scraped_at": scraped_at,
        "channel": {},
        "invite_peek": {},
        "invite_peek_advanced": {},
        "admins_bots": {},
        "extra_filters": {},
        "message_search": {},
        "alphabet_search": {},
        "linked_discussion": {},
        "contacts_searches": [],
        "mentions": {},
        "reactions": {},
        "forwards": {},
        "homonym_replies": {},
        "participant_probes": [],
        "people": [],
        "notes": [],
        "api_status": {},
    }

    # 1) Invite peek (works even before join)
    ui.progress("[1/10] Invite peek (CheckChatInvite)…")
    report["invite_peek"] = await hunt_invite_peek(client, target)
    peek_people = report["invite_peek"].get("people") or []
    if peek_people:
        report["notes"].append(
            f"Invite peek ha esposto {len(peek_people)} user sample senza essere admin."
        )
    elif report["invite_peek"].get("status") == "already_member":
        report["notes"].append(INVITE_PEEK_WARNING)
        ui.warn(INVITE_PEEK_WARNING)
    elif report["invite_peek"].get("status") == "no_invite_hash":
        report["notes"].append(
            "Nessun invite hash nel target. Per peek: passa -t 'https://t.me/+HASH' "
            "oppure --invite-link 'https://t.me/+HASH'."
        )
    report["api_status"]["invite_peek"] = report["invite_peek"].get("status")

    # 1b) Advanced invite peek via second session / fresh account
    peek_target = invite_link or target
    need_fresh = (
        report["invite_peek"].get("status") in ("already_member", "no_invite_hash")
        or not peek_people
    )
    if advanced and need_fresh:
        ui.progress("[1b/10] Invite peek avanzato (2ª sessione / leave)…")
        if not _extract_invite_hash(peek_target):
            adv_peek = {
                "status": "no_invite_hash",
                "warning": INVITE_PEEK_WARNING,
                "peek_session": peek_session,
                "people": [],
                "error": (
                    "Per il peek serve --invite-link 'https://t.me/+HASH' "
                    "(e account non joinato via --peek-session, oppure leave dal canale)."
                ),
            }
            ui.warn(INVITE_PEEK_WARNING)
        else:
            adv_peek = await hunt_invite_peek_with_session(
                peek_target, peek_session=peek_session
            )
        report["invite_peek_advanced"] = adv_peek
        report["api_status"]["invite_peek_advanced"] = adv_peek.get("status")
        if adv_peek.get("warning"):
            report["notes"].append(adv_peek["warning"])
        if adv_peek.get("error"):
            report["notes"].append(adv_peek["error"])
        for row in adv_peek.get("people") or []:
            peek_people.append(row)

    # 2) Resolve entity (join if needed)
    ui.progress("[2/10] Resolve channel entity…")
    try:
        entity = await resolve_entity(client, target, join_invite=join_invite)
    except Exception as e:
        report["notes"].append(f"Resolve fallito: {type(e).__name__}: {e}")
        # Still return invite-peek people
        store: dict[int, dict] = {}
        for row in peek_people:
            _merge_person(store, row)
        report["people"] = list(store.values())
        return report

    about = ""
    if isinstance(entity, Channel):
        full = await client(GetFullChannelRequest(entity))
        fc = full.full_chat
        about = getattr(fc, "about", None) or ""
        report["channel"] = {
            "id": entity.id,
            "title": entity.title,
            "username": entity.username,
            "broadcast": bool(entity.broadcast),
            "megagroup": bool(entity.megagroup),
            "participants_count": getattr(fc, "participants_count", None),
            "can_view_participants": bool(getattr(fc, "can_view_participants", False)),
            "about": about,
            "linked_chat_id": getattr(fc, "linked_chat_id", None),
        }
        if entity.broadcast and not report["channel"]["can_view_participants"]:
            report["notes"].append(
                "Broadcast + members nascosti: enum classica impossibile — "
                "people-hunt usa path alternativi."
            )
    else:
        report["channel"] = {
            "id": getattr(entity, "id", None),
            "title": getattr(entity, "title", None) or getattr(entity, "first_name", None),
            "type": type(entity).__name__,
        }

    store: dict[int, dict] = {}
    for row in peek_people:
        _merge_person(store, row)

    # 2b) Linked discussion → merge members/staff into people (broadcast gold path)
    linked_id = report["channel"].get("linked_chat_id") if isinstance(report.get("channel"), dict) else None
    if linked_id and isinstance(entity, Channel):
        ui.progress("[2b/10] Linked discussion → merge identities…")
        try:
            from modules.channel_intel import _try_linked_members

            linked_ent = await client.get_entity(linked_id)
            linked_rep = await _try_linked_members(client, linked_ent, max_members=80)
            report["linked_discussion"] = linked_rep
            n_linked = 0
            for m in linked_rep.get("members") or []:
                if not m.get("id"):
                    continue
                role = m.get("role") or "member"
                row = {
                    "id": m["id"],
                    "username": m.get("username"),
                    "first_name": m.get("first_name") or "",
                    "last_name": m.get("last_name") or "",
                    "is_bot": bool(m.get("is_bot")),
                    "role": role if role in ("creator", "admin", "bot", "user", "member") else "user",
                    "source": "linked_discussion",
                    "membership": "confirmed"
                    if role in ("creator", "admin", "member")
                    else None,
                }
                if row["is_bot"]:
                    row["role"] = "bot"
                _merge_person(store, row)
                n_linked += 1
            report["api_status"]["linked_discussion"] = f"ok:{n_linked}"
            if n_linked:
                report["notes"].append(
                    f"Linked discussion → {n_linked} identità merge in people "
                    f"({linked_rep.get('title') or linked_id})."
                )
        except FloodWaitError as e:
            report["api_status"]["linked_discussion"] = f"FloodWait {e.seconds}s — aborted"
            report["notes"].append(
                f"Linked discussion skip: FloodWait {e.seconds}s (no sleep-loop)."
            )
            ui.scan_log(
                f"FloodWait {e.seconds}s su linked discussion — skip"
            )
        except Exception as e:
            report["api_status"]["linked_discussion"] = f"{type(e).__name__}: {e}"
            report["notes"].append(f"Linked discussion fallita: {type(e).__name__}: {e}")
    else:
        report["api_status"]["linked_discussion"] = "none"

    # 3) Admins + bots filters
    ui.progress("[3/10] Admins + Bots filters…")
    if isinstance(entity, Channel):
        ab = await hunt_admins_bots(client, entity)
        report["admins_bots"] = {
            "admins_count": len(ab["admins"]),
            "bots_count": len(ab["bots"]),
            "errors": ab["errors"],
            "admins": ab["admins"],
            "bots": ab["bots"],
        }
        report["api_status"]["admins_filter"] = (
            "ok" if ab["admins"] else ab["errors"].get("admins", "empty")
        )
        report["api_status"]["bots_filter"] = (
            "ok" if ab["bots"] else ab["errors"].get("bots", "empty")
        )
        for row in ab["admins"] + ab["bots"]:
            _merge_person(store, row)
        if ab["admins"]:
            report["notes"].append(f"Admins filter OK → {len(ab['admins'])} staff.")
        if ab["bots"]:
            report["notes"].append(f"Bots filter OK → {len(ab['bots'])} bot.")

        # 3b) Mentions / Recent / Contacts participant filters
        ui.progress("[3b/10] Mentions / Recent / Contacts filters…")
        from modules.people_hunt.paths_filters import (
            default_search_keywords,
            hunt_channel_message_search,
            hunt_extra_participant_filters,
        )

        extra = await hunt_extra_participant_filters(client, entity, max_count=80)
        report["extra_filters"] = {
            "mentions_count": len(extra.get("mentions_filter") or []),
            "recent_count": len(extra.get("recent_filter") or []),
            "contacts_count": len(extra.get("contacts_filter") or []),
            "errors": extra.get("errors") or {},
        }
        for key in ("mentions_filter", "recent_filter", "contacts_filter"):
            rows = extra.get(key) or []
            report["api_status"][key] = (
                f"ok:{len(rows)}" if rows else (extra.get("errors") or {}).get(key, "empty")
            )
            for row in rows:
                _merge_person(store, row)
        if extra.get("people"):
            report["notes"].append(
                f"Extra filters → {len(extra['people'])} identità "
                f"(mentions/recent/contacts)."
            )

        # 3c) Channel-local keyword Search (admin/contact tokens)
        ui.progress("[3c/10] Channel message Search (keywords)…")
        kw = default_search_keywords(
            report["channel"].get("title"), report["channel"].get("about")
        )
        msg_search = await hunt_channel_message_search(client, entity, kw)
        report["message_search"] = {
            "queries": msg_search.get("queries") or [],
            "people_count": len(msg_search.get("people") or []),
            "errors": msg_search.get("errors") or [],
        }
        report["api_status"]["message_search"] = (
            f"ok:{len(msg_search.get('people') or [])}"
            if msg_search.get("people")
            else ("errors" if msg_search.get("errors") else "empty")
        )
        for row in msg_search.get("people") or []:
            _merge_person(store, row)
        if msg_search.get("people"):
            report["notes"].append(
                f"Message Search → {len(msg_search['people'])} user da keyword canale."
            )
    else:
        report["api_status"]["admins_filter"] = "skipped_not_channel"
        report["api_status"]["bots_filter"] = "skipped_not_channel"
        report["api_status"]["mentions_filter"] = "skipped_not_channel"
        report["api_status"]["recent_filter"] = "skipped_not_channel"
        report["api_status"]["contacts_filter"] = "skipped_not_channel"
        report["api_status"]["message_search"] = "skipped_not_channel"

    # 4) Alphabet search probe
    ui.progress("[4/10] Alphabet search probe…")
    if alphabet and isinstance(entity, Channel):
        alpha = await hunt_alphabet_search(client, entity)
        report["alphabet_search"] = {
            "chars_hit": alpha["chars_hit"],
            "chars_empty_sample": alpha["chars_empty"][:10],
            "people_count": len(alpha["people"]),
            "error": alpha["error"],
            "people": alpha["people"],
        }
        report["api_status"]["alphabet_search"] = (
            "ok" if alpha["people"] else (alpha["error"] or "empty")
        )
        for row in alpha["people"]:
            _merge_person(store, row)
        if alpha["people"]:
            report["notes"].append(
                f"Alphabet search ha trovato {len(alpha['people'])} identità "
                f"(chars hit: {''.join(alpha['chars_hit'][:20])})."
            )
    else:
        report["api_status"]["alphabet_search"] = "skipped"

    # 5) contacts.Search on title tokens
    ui.progress("[5/10] contacts.Search su token titolo/about…")
    title = report["channel"].get("title") or ""
    tokens = _title_tokens(title, about)
    # Target string extras: chunks + compact (NoName057(16)🇷🇺 → NoName05716)
    for extra in re.findall(r"[A-Za-z][A-Za-z0-9_]{3,}", target):
        low = extra.lower()
        if low in _STOP_TOKENS or low in {t.lower() for t in tokens}:
            continue
        if any(c.isdigit() for c in extra) or "_" in extra or low.endswith("bot"):
            tokens.append(extra)
    compact_target = re.sub(r"[^A-Za-z0-9_]", "", target or "")
    if compact_target and len(compact_target) >= 5:
        if compact_target.lower() not in {t.lower() for t in tokens}:
            tokens.insert(0, compact_target)
    # Prefer brand-compact queries first (find impersonator / satellite accounts)
    def _tok_rank(t: str) -> tuple:
        low = t.lower()
        brand = 0
        if any(c.isdigit() for c in t) and re.search(r"[A-Za-z]", t):
            brand += 2
        if low.endswith("bot"):
            brand += 1
        return (-brand, -len(t), low)

    tokens = sorted(dict.fromkeys(tokens), key=_tok_rank)[:8]
    ui.progress(f"tokens → {', '.join(tokens)}")
    for tok in tokens:
        cs = await hunt_contacts_search(client, tok, limit=15)
        report["contacts_searches"].append(cs)
        for row in cs.get("users") or []:
            _merge_person(store, row)
        await asyncio.sleep(0.35)
    report["api_status"]["contacts_search"] = f"{len(tokens)} queries"

    # 6) Mentions from about + posts
    ui.progress("[6/10] Mention harvest + resolve…")
    if isinstance(entity, Channel):
        mentions = await hunt_mentions_from_channel(
            client, entity, about, message_limit=message_limit
        )
        report["mentions"] = mentions
        for row in mentions.get("resolved") or []:
            if "is_bot" in row or row.get("role") in ("user", "bot", "admin", "creator"):
                _merge_person(store, row)
        report["api_status"]["mentions"] = (
            f"{len(mentions.get('resolved') or [])} resolved"
        )

    # 7) Reactions harvest
    if advanced and isinstance(entity, Channel):
        ui.progress("[7/10] Reactions harvest (GetMessageReactionsList)…")
        react = await hunt_reactions(
            client, entity, message_limit=min(40, message_limit)
        )
        report["reactions"] = {
            "messages_checked": react.get("messages_checked"),
            "messages_with_reactions": react.get("messages_with_reactions"),
            "people_count": len(react.get("people") or []),
            "errors": (react.get("errors") or [])[:8],
            "people": react.get("people") or [],
        }
        for row in react.get("people") or []:
            _merge_person(store, row)
        report["api_status"]["reactions"] = (
            f"{len(react.get('people') or [])} reactors"
            if react.get("people")
            else ("empty" if not react.get("errors") else "error/partial")
        )
        if react.get("people"):
            report["notes"].append(
                f"Reactions → {len(react['people'])} utenti che hanno reagito ai post."
            )
    else:
        report["api_status"]["reactions"] = "skipped"

    # 8) Forward graph
    if advanced and isinstance(entity, Channel):
        ui.progress("[8/10] Forward harvest (fwd_from)…")
        fwd = await hunt_forwards(
            client, entity, message_limit=min(80, max(message_limit, 40))
        )
        report["forwards"] = {
            "messages_checked": fwd.get("messages_checked"),
            "forwards_found": fwd.get("forwards_found"),
            "people_count": len(fwd.get("people") or []),
            "channels": fwd.get("channels") or [],
            "errors": (fwd.get("errors") or [])[:8],
            "people": fwd.get("people") or [],
        }
        for row in fwd.get("people") or []:
            _merge_person(store, row)
        report["api_status"]["forwards"] = (
            f"{len(fwd.get('people') or [])} users / "
            f"{len(fwd.get('channels') or [])} channels"
        )
        if fwd.get("people") or fwd.get("channels"):
            report["notes"].append(
                f"Forwards → {len(fwd.get('people') or [])} user + "
                f"{len(fwd.get('channels') or [])} canali sorgente."
            )
    else:
        report["api_status"]["forwards"] = "skipped"

    # 8b) Poll voters + read participants (extra identity leaks)
    if advanced and isinstance(entity, Channel):
        ui.progress("[8b/10] Poll voters + read participants…")
        try:
            pv = await hunt_poll_votes(client, entity, message_limit=min(60, max(message_limit, 40)))
            report["poll_votes"] = {
                "polls_found": pv.get("polls_found"),
                "people_count": len(pv.get("people") or []),
                "errors": (pv.get("errors") or [])[:5],
                "people": pv.get("people") or [],
            }
            for row in pv.get("people") or []:
                _merge_person(store, row)
            report["api_status"]["poll_votes"] = (
                f"{len(pv.get('people') or [])} voters / {pv.get('polls_found') or 0} polls"
            )
            if pv.get("people"):
                report["notes"].append(
                    f"Poll votes → {len(pv['people'])} votanti pubblici."
                )
        except Exception as e:
            report["api_status"]["poll_votes"] = f"{type(e).__name__}: {e}"

        # Read participants only meaningful on small (mega)groups, not broadcast
        if report["channel"].get("megagroup"):
            try:
                rp = await hunt_read_participants(client, entity, message_limit=15)
                report["read_participants"] = {
                    "messages_checked": rp.get("messages_checked"),
                    "readers": len(rp.get("reader_ids") or []),
                    "people_count": len(rp.get("people") or []),
                    "errors": (rp.get("errors") or [])[:5],
                    "people": rp.get("people") or [],
                }
                for row in rp.get("people") or []:
                    _merge_person(store, row)
                report["api_status"]["read_participants"] = (
                    f"{len(rp.get('people') or [])} readers"
                    if rp.get("people")
                    else "empty/unsupported"
                )
            except Exception as e:
                report["api_status"]["read_participants"] = f"{type(e).__name__}: {e}"
        else:
            report["api_status"]["read_participants"] = "skipped_broadcast"
    else:
        report["api_status"]["poll_votes"] = "skipped"

    # 9) Homonym megagroups + GetReplies
    if advanced and isinstance(entity, Channel):
        ui.progress("[9/10] Homonym megagroups + GetReplies…")
        hr = await hunt_homonym_and_replies(
            client,
            entity,
            title=report["channel"].get("title") or target,
            message_limit=min(40, message_limit),
        )
        report["homonym_replies"] = {
            "homonym_groups": hr.get("homonym_groups") or [],
            "messages_with_replies": hr.get("messages_with_replies"),
            "people_count": len(hr.get("replies_people") or []),
            "errors": (hr.get("errors") or [])[:8],
            "people": hr.get("replies_people") or [],
        }
        for row in hr.get("replies_people") or []:
            _merge_person(store, row)
        report["api_status"]["homonym_replies"] = (
            f"{len(hr.get('homonym_groups') or [])} groups / "
            f"{len(hr.get('replies_people') or [])} people"
        )
        if hr.get("homonym_groups"):
            report["notes"].append(
                f"Homonym → {len(hr['homonym_groups'])} gruppi/canali omonimi trovati."
            )
        if hr.get("replies_people"):
            report["notes"].append(
                f"Replies/homonym → {len(hr['replies_people'])} identità."
            )
    else:
        report["api_status"]["homonym_replies"] = "skipped"

    # 10) GetParticipant probe on discovered IDs + anti-noise filter
    # Soft sources (contacts/homonym) often return unrelated users with similar names.
    TRUSTED_SOURCES = {
        "invite_peek",
        "admins_filter",
        "bots_filter",
        "alphabet_search",
        "mention",
        "mention_id",
        "reactions",
        "forwards",
        "get_participant",
        "replies",
        "homonym_replies",
        "poll_vote",
        "read_participant",
    }
    discovered_ids = list(store.keys())
    confirmed_ids: set[int] = set()
    probe_possible = False
    if discovered_ids and isinstance(entity, Channel):
        ui.progress(
            f"[10/10] Probe GetParticipant su "
            f"{min(len(discovered_ids), 50)} id noti…"
        )
        probes = await probe_get_participant(client, entity, discovered_ids)
        report["participant_probes"] = probes
        for p in probes:
            if p.get("in_channel") is True and p.get("id"):
                confirmed_ids.add(int(p["id"]))
                probe_possible = True
                _merge_person(
                    store,
                    {
                        "id": p["id"],
                        "username": p.get("username"),
                        "first_name": p.get("first_name") or "",
                        "last_name": p.get("last_name") or "",
                        "is_bot": p.get("is_bot", False),
                        "verified": p.get("verified", False),
                        "scam": p.get("scam", False),
                        "fake": p.get("fake", False),
                        "role": p.get("role") or "user",
                        "admin_title": p.get("admin_title"),
                        "admin_rights": p.get("admin_rights"),
                        "source": "get_participant",
                        "membership": "confirmed",
                    },
                )
            elif p.get("in_channel") is False and p.get("id"):
                probe_possible = True
            elif p.get("in_channel") is None and p.get("error"):
                # ChatAdminRequired / other — cannot filter by membership
                pass
        if confirmed_ids:
            report["notes"].append(
                f"GetParticipant ha confermato {len(confirmed_ids)} utenti presenti nel canale."
            )

    # Drop soft-source noise when probe proves they are NOT in the channel
    dropped = 0
    if probe_possible:
        keep: dict[int, dict] = {}
        for uid, row in store.items():
            sources = set(row.get("sources") or ([row.get("source")] if row.get("source") else []))
            trusted = bool(sources & TRUSTED_SOURCES) or row.get("role") in (
                "creator",
                "admin",
            )
            if uid in confirmed_ids:
                row["membership"] = "confirmed"
                keep[uid] = row
            elif any(
                (p.get("id") == uid and p.get("in_channel") is False)
                for p in (report.get("participant_probes") or [])
            ):
                # Explicitly not a member — drop unless trusted admin filter already had them
                if trusted and row.get("role") in ("creator", "admin"):
                    row["membership"] = "confirmed"
                    keep[uid] = row
                else:
                    dropped += 1
            else:
                # Probe inconclusive for this id — keep but mark
                row["membership"] = "unconfirmed"
                keep[uid] = row
        store = keep
        if dropped:
            report["notes"].append(
                f"Anti-noise: rimossi {dropped} user da contacts/homonym "
                f"NON presenti nel canale (GetParticipant=false)."
            )
            report["api_status"]["anti_noise_dropped"] = dropped

    people = list(store.values())
    if enrich and people:
        ui.progress("Enrich GetFullUser su max 25 profili…")
        people = await enrich_full_users(client, people, max_users=25)

    rank = {"creator": 0, "admin": 1, "bot": 2, "user": 3, "member": 3, "channel/chat": 4}
    people.sort(
        key=lambda m: (
            0 if m.get("membership") == "confirmed" else 1,
            rank.get(m.get("role"), 9),
            (m.get("username") or "").lower(),
        )
    )
    report["people"] = people
    if not people:
        report["notes"].append(
            "Nessuna identità recuperata. Su broadcast chiusi restano: "
            "OSINT esterno (TGStat/Telemetr), discussion group se compare, "
            "o privilege escalation admin."
        )
    return report


def display_people_hunt(report: dict):
    """Rich report for people-hunt results."""
    from modules.report_guide import (
        confidence_label,
        confidence_of,
        print_howto,
        print_legend_people,
        print_people_summary,
        source_label,
    )

    ch = report.get("channel") or {}

    ui.report_begin(
        i18n.t("rpt_people"),
        subtitle=str(ch.get("title") or report.get("queried_target") or ""),
        kind="people",
    )
    print_howto("people")
    try:
        from modules.channel_geo import apply_geo_to_channel, format_geo_label

        if ch and not ch.get("geo"):
            apply_geo_to_channel(ch)
        geo_txt = format_geo_label(ch) if ch else "?"
    except Exception:
        geo_txt = "?"
    ui.report_kv(
        i18n.t("tbl_summary"),
        [
            ("Title", ch.get("title") or report.get("queried_target")),
            ("ID", ch.get("id")),
            (i18n.t("th_geo_full"), geo_txt),
            ("people_found", len(report.get("people") or [])),
        ],
    )

    print_legend_people()
    print_people_summary(report.get("people") or [])

    st = ui.report_table(i18n.t("tbl_api_status"))
    st.add_column("#", style="dim", justify="right", width=4)
    st.add_column(i18n.t("th_path"), style="cyan")
    st.add_column(i18n.t("th_result"))
    for i, (k, v) in enumerate((report.get("api_status") or {}).items(), 1):
        st.add_row(str(i), k, str(v))
    if st.row_count:
        ui.report_print(st)

    ui.report_notes(report.get("notes"))

    peek = report.get("invite_peek") or {}
    if peek.get("status"):
        ui.report_kv(
            "Invite peek",
            [
                ("health", peek.get("health") or normalize_invite_health(peek.get("status"))),
                ("status", peek.get("status")),
                ("title", peek.get("title")),
                ("participants≈", peek.get("participants_count")),
                ("sample", len(peek.get("people") or [])),
                ("error", peek.get("error")),
            ],
        )
    adv = report.get("invite_peek_advanced") or {}
    if adv:
        ui.report_kv(
            "Invite peek advanced",
            [
                ("status", adv.get("status")),
                ("session", adv.get("peek_session") or "-"),
                ("sample", len(adv.get("people") or [])),
                ("warning", adv.get("warning")),
            ],
        )

    react = report.get("reactions") or {}
    if react.get("people_count"):
        ui.report_kv(
            "Reactions",
            [
                ("messages_checked", react.get("messages_checked")),
                ("with_reactions", react.get("messages_with_reactions")),
                ("people", react.get("people_count")),
            ],
        )
    fwd = report.get("forwards") or {}
    if fwd.get("forwards_found"):
        ui.report_kv(
            "Forwards",
            [
                ("found", fwd.get("forwards_found")),
                ("users", fwd.get("people_count")),
                ("channels", len(fwd.get("channels") or [])),
            ],
        )
    pv = report.get("poll_votes") or {}
    if pv.get("polls_found"):
        ui.report_kv(
            "Poll votes",
            [
                ("polls", pv.get("polls_found")),
                ("voters", pv.get("people_count")),
            ],
        )
    rp = report.get("read_participants") or {}
    if rp.get("readers"):
        ui.report_kv(
            "Read participants",
            [
                ("messages_checked", rp.get("messages_checked")),
                ("readers", rp.get("readers")),
                ("resolved", rp.get("people_count")),
            ],
        )
    hr = report.get("homonym_replies") or {}
    if hr.get("homonym_groups") or hr.get("people_count"):
        ui.report_kv(
            "Homonym / replies",
            [
                ("groups", len(hr.get("homonym_groups") or [])),
                ("people", hr.get("people_count")),
                ("msgs_with_replies", hr.get("messages_with_replies")),
            ],
        )
        groups = hr.get("homonym_groups") or []
        if groups:
            gt = ui.report_table("Homonym groups")
            gt.add_column("#", style="dim", justify="right", width=4)
            gt.add_column(i18n.t("th_title"))
            gt.add_column(i18n.t("th_username"), style="green")
            gt.add_column("mega")
            for i, g in enumerate(groups[:6], 1):
                gt.add_row(
                    str(i),
                    str(g.get("title") or "-")[:40],
                    f"@{g['username']}" if g.get("username") else "-",
                    str(g.get("megagroup")),
                )
            ui.report_print(gt)

    people = report.get("people") or []
    if not people:
        ui.report_notes(["Nessuna identità aggregata."])
        ui.report_end()
        return

    # Sort: high confidence / confirmed first
    ranked = sorted(
        people,
        key=lambda m: (
            {"high": 0, "medium": 1, "low": 2}.get(confidence_of(m), 9),
            0 if m.get("membership") == "confirmed" else 1,
            0 if m.get("role") in ("creator", "admin") else 1,
        ),
    )

    table = ui.report_table(i18n.t("tbl_people", n=len(people)))
    table.add_column("#", style="dim", width=4, justify="right")
    table.add_column(i18n.t("th_confidence"), style="bold", width=8)
    table.add_column(i18n.t("th_role"), style="magenta", width=10)
    table.add_column(i18n.t("th_in"), style="green", width=5)
    table.add_column(i18n.t("th_id"), style="cyan")
    table.add_column(i18n.t("th_username"), style="green")
    table.add_column(i18n.t("th_name"))
    table.add_column(i18n.t("th_sources"), style="dim")
    table.add_column(i18n.t("th_about"), style="white")

    for i, m in enumerate(ranked[:60], 1):
        uname = f"@{m['username']}" if m.get("username") else "-"
        name = f"{m.get('first_name', '')} {m.get('last_name', '')}".strip() or (
            m.get("title") or "-"
        )
        about = ""
        if isinstance(m.get("full"), dict):
            about = (m["full"].get("about") or "")[:40]
        memb = m.get("membership") or "-"
        memb_s = {"confirmed": "✔", "unconfirmed": "?", "false": "✖"}.get(memb, memb[:1])
        conf = confidence_of(m)
        conf_s = {
            "high": f"[green]{confidence_label(conf)}[/green]",
            "medium": f"[yellow]{confidence_label(conf)}[/yellow]",
            "low": f"[dim]{confidence_label(conf)}[/dim]",
        }.get(conf, conf)
        raw_sources = m.get("sources") or ([m.get("source")] if m.get("source") else ["?"])
        src_txt = ",".join(source_label(str(s))[:18] for s in raw_sources[:2])
        table.add_row(
            str(i),
            conf_s,
            str(m.get("role") or "?"),
            memb_s,
            str(m.get("id")),
            uname,
            name[:28],
            src_txt,
            about or "-",
        )
    ui.report_print(table)
    if len(people) > 60:
        ui.report_notes([f"… altri {len(people) - 60} in JSON."])
    ui.report_end()
