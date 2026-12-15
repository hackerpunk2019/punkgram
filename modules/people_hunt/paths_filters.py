"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Extra participant filters + channel message keyword search (flood-safe).
"""

from __future__ import annotations

import asyncio
from typing import Any

from telethon import TelegramClient
from telethon.errors import ChatAdminRequiredError, FloodWaitError
from telethon.tl.functions.channels import GetParticipantsRequest
from telethon.tl.functions.messages import SearchRequest as MessagesSearchRequest
from telethon.tl.types import (
    ChannelParticipantsContacts,
    ChannelParticipantsMentions,
    ChannelParticipantsRecent,
    InputMessagesFilterEmpty,
    User,
)

from modules.people_hunt.engine import _merge_person, _safe_participants, _user_row


async def hunt_extra_participant_filters(
    client: TelegramClient,
    entity,
    *,
    max_count: int = 100,
) -> dict[str, Any]:
    """Try Mentions / Recent / Contacts filters — often differ from Search('')."""
    out: dict[str, Any] = {
        "mentions_filter": [],
        "recent_filter": [],
        "contacts_filter": [],
        "errors": {},
        "people": [],
    }
    store: dict[int, dict] = {}

    filters = (
        ("mentions_filter", ChannelParticipantsMentions(q="")),
        ("recent_filter", ChannelParticipantsRecent()),
        ("contacts_filter", ChannelParticipantsContacts(q="")),
    )

    for key, filt in filters:
        pairs, err = await _safe_participants(
            client, entity, filt, label=key, max_count=max_count
        )
        if err:
            out["errors"][key] = err
            # FloodWait / admin — stop further filters to avoid storms
            if "FloodWait" in err or "ChatAdminRequired" in err:
                for rest_key, _ in filters:
                    if rest_key not in out["errors"] and not out[rest_key]:
                        out["errors"].setdefault(rest_key, "skipped_after_block")
                break
            continue
        rows = []
        for u, p in pairs:
            row = _user_row(u, source=key, participant=p)
            rows.append(row)
            _merge_person(store, row)
        out[key] = rows

    out["people"] = list(store.values())
    return out


async def hunt_channel_message_search(
    client: TelegramClient,
    entity,
    queries: list[str],
    *,
    limit_per_query: int = 30,
) -> dict[str, Any]:
    """messages.Search on the channel for admin/signature keywords — flood-skip."""
    out: dict[str, Any] = {
        "queries": [],
        "people": [],
        "errors": [],
    }
    store: dict[int, dict] = {}
    seen_q: set[str] = set()

    for raw in queries:
        q = (raw or "").strip()
        if len(q) < 3 or q.lower() in seen_q:
            continue
        seen_q.add(q.lower())
        entry: dict[str, Any] = {"query": q, "hits": 0, "users": 0, "error": None}
        try:
            res = await client(
                MessagesSearchRequest(
                    peer=entity,
                    q=q,
                    filter=InputMessagesFilterEmpty(),
                    min_date=None,
                    max_date=None,
                    offset_id=0,
                    add_offset=0,
                    limit=limit_per_query,
                    max_id=0,
                    min_id=0,
                    hash=0,
                )
            )
        except FloodWaitError as e:
            entry["error"] = f"FloodWaitError({e.seconds}s)"
            out["errors"].append(entry["error"])
            out["queries"].append(entry)
            break
        except ChatAdminRequiredError:
            entry["error"] = "ChatAdminRequiredError"
            out["errors"].append(entry["error"])
            out["queries"].append(entry)
            break
        except Exception as e:
            entry["error"] = f"{type(e).__name__}: {e}"
            out["errors"].append(entry["error"])
            out["queries"].append(entry)
            continue

        users = [u for u in (res.users or []) if isinstance(u, User)]
        entry["hits"] = len(res.messages or [])
        entry["users"] = len(users)
        for u in users:
            _merge_person(store, _user_row(u, source=f"msg_search:{q}"))
        out["queries"].append(entry)
        await asyncio.sleep(0.25)

    out["people"] = list(store.values())
    return out


def default_search_keywords(title: str | None, about: str | None) -> list[str]:
    """Small high-signal keyword set for channel-local Search."""
    base = ["admin", "admins", "contact", "contatto", "owner", "creator"]
    tokens = []
    blob = f"{title or ''} {about or ''}"
    import re

    for t in re.findall(r"[A-Za-z][A-Za-z0-9_]{4,}", blob):
        low = t.lower()
        if low.endswith("bot") or "_" in t or any(c.isdigit() for c in t):
            tokens.append(t)
    # keep unique order
    out, seen = [], set()
    for q in base + tokens[:6]:
        k = q.lower()
        if k not in seen:
            seen.add(k)
            out.append(q)
    return out[:10]
