"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Extra search surfaces to widen PunkGram discovery beyond contacts.Search
and messages.SearchGlobal:

  1) channels.SearchPosts     — public post search (Telegram Premium)
  2) GetFullChannel about     — enrich title/@ with bio for relevance
  3) Hashtag SearchGlobal     — #token queries
  4) Web OSINT site:t.me      — DuckDuckGo HTML → @usernames → resolve

Authorized lab / threat-intel use only.
"""

from __future__ import annotations

import asyncio
import re
from typing import Iterable
from urllib.parse import quote_plus

from rich.console import Console
from telethon import TelegramClient
from telethon.errors import FloodWaitError, PremiumAccountRequiredError
from telethon.tl.functions.channels import (
    CheckSearchPostsFloodRequest,
    GetFullChannelRequest,
    SearchPostsRequest,
)
from telethon.tl.functions.messages import SearchGlobalRequest
from telethon.tl.types import Channel, InputMessagesFilterEmpty

console = Console()

# SearchPosts (channels.SearchPosts) needs Telegram Premium.
# Probe once per process — never spam every cybercrime keyword.
_SEARCH_POSTS_STATE: str | None = None  # None=unknown, "ok", "no_premium", "exhausted"

TME_USER_RE = re.compile(
    r"(?:https?://)?(?:www\.)?(?:t\.me|telegram\.me)/(?:s/)?([A-Za-z][\w_]{3,})",
    re.I,
)


def search_posts_status() -> str | None:
    return _SEARCH_POSTS_STATE


def reset_search_posts_state() -> None:
    global _SEARCH_POSTS_STATE
    _SEARCH_POSTS_STATE = None


async def enrich_about(client: TelegramClient, chat: Channel) -> str:
    """Return channel about/bio text (best effort)."""
    meta = await enrich_channel_meta(client, chat)
    return str(meta.get("about") or "")


async def enrich_channel_meta(client: TelegramClient, chat: Channel) -> dict:
    """GetFullChannel → about + participants_count (best effort)."""
    out = {"about": "", "participants_count": None}
    try:
        full = await client(GetFullChannelRequest(chat))
        fc = getattr(full, "full_chat", None)
        out["about"] = str(getattr(fc, "about", None) or "")
        out["participants_count"] = getattr(fc, "participants_count", None)
    except FloodWaitError as e:
        console.print(
            f"[dim] FloodWait {e.seconds}s on GetFullChannel — skip meta[/dim]"
        )
    except Exception:
        pass
    return out


async def enrich_hits_about(
    client: TelegramClient,
    hits: list[dict],
    *,
    max_enrich: int = 25,
) -> list[dict]:
    """Attach `about` + `participants_count` to hit dicts (mutates list)."""
    n = 0
    for h in hits:
        if n >= max_enrich:
            break
        need_about = h.get("about") is None
        need_count = h.get("participants_count") is None
        if not need_about and not need_count:
            continue
        username = h.get("username")
        cid = h.get("id")
        if not username and not cid:
            if need_about:
                h["about"] = ""
            continue
        try:
            ent = await client.get_entity(username or cid)
            if isinstance(ent, Channel):
                meta = await enrich_channel_meta(client, ent)
                if need_about:
                    h["about"] = meta.get("about") or ""
                if need_count and meta.get("participants_count") is not None:
                    h["participants_count"] = meta["participants_count"]
                # Re-score geo after about is known
                try:
                    from modules.channel_geo import apply_geo_to_channel

                    apply_geo_to_channel(h)
                except Exception:
                    pass
                n += 1
                await asyncio.sleep(0.2)
            elif need_about:
                h["about"] = ""
        except Exception:
            if need_about:
                h["about"] = ""
    return hits


async def search_posts(
    client: TelegramClient,
    query: str,
    *,
    pack: str,
    limit: int = 15,
    hashtag: str | None = None,
    chat_row_fn,
) -> list[dict]:
    """channels.SearchPosts — Premium only. Free accounts: skip after one probe."""
    global _SEARCH_POSTS_STATE

    if _SEARCH_POSTS_STATE in ("no_premium", "exhausted"):
        return []

    try:
        me = await client.get_input_entity("me")
        try:
            flood = await client(CheckSearchPostsFloodRequest(query=query[:100]))
            remains = getattr(flood, "remains", None)
            if remains is not None and remains <= 0:
                if _SEARCH_POSTS_STATE != "exhausted":
                    console.print(
                        "[yellow] SearchPosts: quota giornaliera esaurita "
                        "(Premium). Continuo con API gratis.[/yellow]"
                    )
                _SEARCH_POSTS_STATE = "exhausted"
                return []
        except PremiumAccountRequiredError:
            if _SEARCH_POSTS_STATE != "no_premium":
                console.print(
                    "[yellow] SearchPosts richiede Telegram Premium — "
                    "disabilitato per questa run. "
                    "Le API gratis (contacts.Search + SearchGlobal + hashtag + web) "
                    "restano attive.[/yellow]"
                )
            _SEARCH_POSTS_STATE = "no_premium"
            return []
        except Exception:
            pass

        res = await client(
            SearchPostsRequest(
                offset_rate=0,
                offset_peer=me,
                offset_id=0,
                limit=limit,
                hashtag=hashtag,
                query=query[:100] if query else None,
                allow_paid_stars=None,
            )
        )
        _SEARCH_POSTS_STATE = "ok"
    except PremiumAccountRequiredError:
        if _SEARCH_POSTS_STATE != "no_premium":
            console.print(
                "[yellow] SearchPosts richiede Telegram Premium — "
                "disabilitato per questa run. "
                "Le API gratis (contacts.Search + SearchGlobal + hashtag + web) "
                "restano attive.[/yellow]"
            )
        _SEARCH_POSTS_STATE = "no_premium"
        return []
    except FloodWaitError as e:
        console.print(
            f"[yellow] FloodWait {e.seconds}s on SearchPosts('{query}') — skip[/yellow]"
        )
        return []
    except Exception as e:
        # Some clients raise RPCError with premium wording instead of typed error
        msg = str(e).lower()
        if "premium" in msg:
            if _SEARCH_POSTS_STATE != "no_premium":
                console.print(
                    "[yellow] SearchPosts richiede Telegram Premium — "
                    "disabilitato per questa run. API gratis attive.[/yellow]"
                )
            _SEARCH_POSTS_STATE = "no_premium"
            return []
        console.print(f"[red] SearchPosts error: {type(e).__name__}: {e}[/red]")
        return []

    hits = []
    for c in res.chats or []:
        if isinstance(c, Channel):
            hits.append(chat_row_fn(c, pack=pack, query=query, source="channels.SearchPosts"))
    return hits


async def search_hashtag_global(
    client: TelegramClient,
    tag: str,
    *,
    pack: str,
    limit: int = 15,
    chat_row_fn,
) -> list[dict]:
    """SearchGlobal with #hashtag form."""
    tag = tag.lstrip("#").strip()
    if not tag:
        return []
    q = f"#{tag}"
    try:
        me = await client.get_input_entity("me")
        res = await client(
            SearchGlobalRequest(
                q=q[:100],
                filter=InputMessagesFilterEmpty(),
                min_date=None,
                max_date=None,
                offset_rate=0,
                offset_peer=me,
                offset_id=0,
                limit=limit,
            )
        )
    except FloodWaitError as e:
        console.print(
            f"[yellow] FloodWait {e.seconds}s on hashtag '{q}' — skip[/yellow]"
        )
        return []
    except Exception as e:
        console.print(f"[red] hashtag search error: {type(e).__name__}: {e}[/red]")
        return []

    hits = []
    for c in res.chats or []:
        if isinstance(c, Channel):
            hits.append(
                chat_row_fn(c, pack=pack, query=q, source="messages.SearchGlobal#hashtag")
            )
    return hits


def _ddg_html_usernames(html: str) -> list[str]:
    found = []
    seen = set()
    skip = {
        "share", "joinchat", "addstickers", "socks", "proxy", "iv", "setlanguage",
        "premium", "privacy", "faq", "apps", "login",
    }
    for m in TME_USER_RE.finditer(html or ""):
        u = m.group(1)
        if u.lower() in skip or u.lower() in seen:
            continue
        seen.add(u.lower())
        found.append(u)
    return found


_WEB_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36"
)


def expand_query_variants(query: str, *, max_variants: int = 8) -> list[str]:
    """Generate Telegram-friendly query variants for deep / empty-hit recovery."""
    q = (query or "").strip()
    if not q:
        return []
    out: list[str] = []
    seen: set[str] = set()

    def add(x: str):
        x = re.sub(r"\s+", " ", (x or "").strip())
        if not x or len(x) < 3:
            return
        k = x.lower()
        if k in seen:
            return
        seen.add(k)
        out.append(x)

    add(q)
    # joined / underscored forms (contacts.Search likes compact stems)
    compact = re.sub(r"[^A-Za-z0-9_\u0400-\u04FF]+", "", q)
    add(compact)
    add(re.sub(r"\s+", "_", q.lower()))
    add(re.sub(r"\s+", "", q.lower()))

    stop = {
        "telegram", "shop", "market", "sell", "vendor", "service", "channel",
        "the", "and", "for", "with", "from", "news", "media", "watch",
    }
    toks = [
        t for t in re.split(r"[\s\-_/]+", q.lower())
        if len(t) >= 4 and t not in stop
    ]
    for t in toks[:5]:
        add(t)
    # pairwise bigrams from distinctive tokens
    for i in range(len(toks) - 1):
        add(f"{toks[i]} {toks[i+1]}")
        if len(out) >= max_variants:
            break

    return out[:max_variants]


async def search_web_tme(
    query: str,
    *,
    limit: int = 12,
) -> list[str]:
    """Multi-engine `site:t.me QUERY` → candidate @usernames (best-effort)."""
    import urllib.request

    q = f"site:t.me {query}"
    urls = [
        f"https://html.duckduckgo.com/html/?q={quote_plus(q)}",
        f"https://lite.duckduckgo.com/lite/?q={quote_plus(q)}",
        f"https://www.bing.com/search?q={quote_plus(q)}",
    ]

    def _fetch(url: str) -> str:
        req = urllib.request.Request(url, headers={"User-Agent": _WEB_UA})
        with urllib.request.urlopen(req, timeout=12) as resp:
            return resp.read().decode("utf-8", errors="ignore")

    found: list[str] = []
    seen: set[str] = set()
    for url in urls:
        try:
            html = await asyncio.to_thread(_fetch, url)
        except Exception:
            continue
        for u in _ddg_html_usernames(html):
            k = u.lower()
            if k in seen:
                continue
            seen.add(k)
            found.append(u)
            if len(found) >= limit:
                return found
        # Bing sometimes encodes links — decode percent paths
        for m in re.finditer(r"t\.me(?:%2f|/)([A-Za-z][\w_]{3,})", html or "", re.I):
            u = m.group(1)
            k = u.lower()
            if k in seen:
                continue
            seen.add(k)
            found.append(u)
            if len(found) >= limit:
                return found
    return found[:limit]


async def probe_username_stems(
    client: TelegramClient,
    stems: Iterable[str],
    *,
    pack: str,
    query: str,
    chat_row_fn,
    limit: int = 12,
) -> list[dict]:
    """Try resolve @stem / @stem_bot / compact forms — catches renamed public channels."""
    cands: list[str] = []
    seen: set[str] = set()
    for raw in stems:
        s = re.sub(r"[^A-Za-z0-9_]", "", (raw or "").strip())
        if len(s) < 4:
            continue
        for form in (s, s.lower(), f"{s.lower()}_channel", f"{s.lower()}_bot"):
            if form.lower() in seen or len(form) < 4:
                continue
            seen.add(form.lower())
            cands.append(form)
    hits = []
    for u in cands[:limit]:
        try:
            ent = await client.get_entity(u)
            if isinstance(ent, Channel):
                hits.append(
                    chat_row_fn(ent, pack=pack, query=query, source="username.probe")
                )
            await asyncio.sleep(0.15)
        except FloodWaitError as e:
            console.print(
                f"[yellow] FloodWait {e.seconds}s on username.probe — abort[/yellow]"
            )
            break
        except Exception:
            continue
    return hits


async def scan_dialogs_for_relevance(
    client: TelegramClient,
    *,
    pack: str,
    relevance_fn,
    chat_row_fn,
    limit: int = 80,
) -> list[dict]:
    """Score already-joined dialogs against pack relevance (local deep pivot)."""
    hits = []
    n = 0
    async for dialog in client.iter_dialogs():
        ent = dialog.entity
        if not isinstance(ent, Channel):
            continue
        row = chat_row_fn(
            ent, pack=pack, query=f"dialog:{pack}", source="dialogs.scan"
        )
        if relevance_fn(row, pack, query=None):
            hits.append(row)
        n += 1
        if n >= limit:
            break
    return hits


def pivot_queries_from_hits(
    hits: list[dict],
    *,
    max_new: int = 10,
    pack_tokens: list[str] | None = None,
) -> list[str]:
    """Extract secondary search seeds — prefer @usernames, then pack-relevant title tokens."""
    out: list[str] = []
    seen: set[str] = set()
    pack_l = {t.lower() for t in (pack_tokens or []) if t}

    def add(x: str):
        x = (x or "").strip()
        if len(x) < 4:
            return
        k = x.lower()
        if k in seen:
            return
        if k in {
            "https", "telegram", "group", "channel", "official", "chat",
            "news", "shop", "market", "power", "game", "игра", "состояний",
        }:
            return
        seen.add(k)
        out.append(x)

    def packish(blob: str) -> bool:
        if not pack_l:
            return True
        b = (blob or "").lower()
        return any(p in b for p in pack_l if len(p) >= 4)

    def looks_random(u: str) -> bool:
        # skip invite-like / keyboard-mash usernames
        if len(u) >= 14 and re.fullmatch(r"[a-z0-9_]+", u.lower() or ""):
            vowels = sum(1 for c in u.lower() if c in "aeiou")
            if vowels / max(len(u), 1) < 0.25:
                return True
        return False

    # 1) @usernames that themselves contain a pack token (high precision)
    for h in hits:
        u = (h.get("username") or "").strip()
        if not u or looks_random(u):
            continue
        if pack_l and not packish(u):
            continue
        add(u)
        if len(out) >= max_new:
            return out[:max_new]

    # 2) title tokens that overlap pack lexicon (stresser, killnet, …)
    for h in hits:
        title = h.get("title") or ""
        for tok in re.findall(r"[A-Za-z][A-Za-z0-9_]{4,}|[\u0400-\u04FF]{4,}", title):
            kl = tok.lower()
            if pack_l and not any(p in kl or kl in p for p in pack_l):
                continue
            add(tok)
            if len(out) >= max_new:
                return out[:max_new]
    return out[:max_new]


async def resolve_web_usernames(
    client: TelegramClient,
    usernames: Iterable[str],
    *,
    pack: str,
    query: str,
    chat_row_fn,
) -> list[dict]:
    """Resolve web-found @users to Channel rows."""
    hits = []
    for u in usernames:
        try:
            ent = await client.get_entity(u)
            if isinstance(ent, Channel):
                row = chat_row_fn(
                    ent, pack=pack, query=query, source="web.site:t.me"
                )
                hits.append(row)
            await asyncio.sleep(0.25)
        except FloodWaitError as e:
            console.print(
                f"[yellow] FloodWait {e.seconds}s on web resolve — abort[/yellow]"
            )
            break
        except Exception:
            continue
    return hits
