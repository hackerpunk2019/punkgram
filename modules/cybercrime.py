"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Cybercrime channel discovery — authorized threat-intel / lab OSINT.

Uses Telegram search APIs (contacts.Search + SearchGlobal) with curated
keyword packs to surface public channels/groups matching cybercrime themes,
then optionally fingerprints them for long-term tracking (channel_track).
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
from telethon.errors import FloodWaitError
from telethon.tl.functions.contacts import SearchRequest
from telethon.tl.functions.messages import SearchGlobalRequest
from telethon.tl.types import Channel, InputMessagesFilterEmpty

import i18n
import ui

console = Console()

# ---------------------------------------------------------------------------
# Keyword packs by category (public Telegram search terms — threat-intel only)
# Explicitly excluded: CSAM / child-exploitation packs (not supported).
# ---------------------------------------------------------------------------

PACK_CATEGORIES: dict[str, list[str]] = {
    "cyber": [
        "ransomware",
        "stealers",
        "access",
        "carding",
        "ddos",
        "leaks",
        "malware",
        "hacktivism",
    ],
    "crypto": ["crypto"],
    "narcotics": ["drugs"],
    "weapons": ["weapons"],
    "documents": ["documents"],
    "terrorism": ["terrorism"],
    "fraud": ["fraud", "counterfeit"],
}

KEYWORD_PACKS: dict[str, list[str]] = {
    # --- cyber ---
    "ransomware": [
        "ransomware",
        "lockbit",
        "alphv ransomware",
        "cl0p ransomware",
        "play ransomware",
        "data leak blog",
        "ransom blog",
        "conti leak",
        "blackcat ransomware",
    ],
    "stealers": [
        "stealer logs",
        "redline stealer",
        "raccoon stealer",
        "vidar stealer",
        "lumma stealer",
        "risepro stealer",
        "meta stealer",
        "aurora stealer",
        "stealer log market",
        "logs market stealer",
    ],
    "access": [
        "initial access broker",
        "IAB access",
        "rdp shops",
        "cpanel access",
        "shell access sell",
        "vpn access sell",
        "ssh access market",
    ],
    "carding": [
        "carding",
        "cvv shop",
        "fullz shop",
        "dumps shop",
        "bin check carding",
        "credit card shop",
        "cvv market",
        "carding market",
    ],
    "ddos": [
        "stresser",
        "booter",
        "ddos service",
        "ip stresser",
        "layer7 ddos",
    ],
    "leaks": [
        "database leak",
        "breach forum",
        "combolist",
        "ultra leaks",
        "cloud leak",
        "data dump telegram",
    ],
    "malware": [
        "rat telegram",
        "c2 panel",
        "malware market",
        "exploit kit",
        "crypter service",
        "botnet sell",
    ],
    "hacktivism": [
        "NoName057",
        "killnet",
        "ddosia",
        "pro-russian hacktivist",
        "anonymous sud",
        "hacktivist channel",
    ],
    # --- crypto (illicit / dark markets) ---
    "crypto": [
        "mixer crypto",
        "bitcoin mixer",
        "tumbler btc",
        "crypto laundering",
        "darknet market crypto",
        "usdt otc anonymous",
        "crypto drain",
        "seed phrase stealer",
        "wallet drainer",
        "ransomware payment btc",
        "monero mixer",
        "crypto scam panel",
    ],
    # --- narcotics ---
    # NOTE: Telegram heavily suppresses classic drug keywords in public search
    # (cocaine/mdma/weed shop → 0 hits). Prefer terms that still surface + web OSINT.
    "drugs": [
        "psychedelic shop",
        "psychedelics",
        "psychedelic",
        "narco shop",
        "thc shop",
        "dmt shop",
        "magic mushrooms",
        "shroom shop",
        "cannabis community",
        "medical cannabis",
        "cbd thc",
        "xanax shop",
        "pharma shop telegram",
        # CIS slang surface (when not suppressed)
        "закладки магазин",
        "меф магазин",
        "соль магазин",
        "аптека закладки",
    ],
    # --- weapons ---
    "weapons": [
        "gun shop telegram",
        "weapons market",
        "firearm sell",
        "ammo shop",
        "illegal guns",
        "arms dealer telegram",
        "knife shop illegal",
        "weapon vendor",
    ],
    # --- fake / forged documents ---
    "documents": [
        "fake passport",
        "fake id card",
        "forged documents",
        "fake driving license",
        "passport scan sell",
        "id template shop",
        "fake visa",
        "counterfeit papers",
        "document forgery",
        "clone id telegram",
    ],
    # --- terrorism / extremism (OSINT surface) ---
    # Academic phrases ("terrorist propaganda") return 0 on free search.
    # Use terms that still resolve on contacts.Search / SearchGlobal.
    "terrorism": [
        "terror news",
        "terror realm",
        "isis watch",
        "isis",
        "pro isis",
        "pro-isis",
        "islamic state",
        "daesh media",
        "jihad media",
        "extremist media",
        "terror channel",
        "mujahideen",
    ],
    # --- fraud / other illicit ---
    "fraud": [
        # megagroup-first (enumerable members) — prefer these over broadcast-only
        "otp bot group",
        "otp group",
        "phishing kit group",
        "logs market group",
        "fraud chat",
        "carding group",
        "cvv shop chat",
        "phishing kit",
        "scam panel",
        "bank log sell",
        "otp bot",
        "sim swap service",
        "romance scam",
        "fake invoice fraud",
        "payroll fraud",
        "business email compromise",
        "account takeover shop",
    ],
    "counterfeit": [
        "counterfeit money",
        "fake euro notes",
        "fake dollar bills",
        "replica luxury shop",
        "fake luxury telegram",
        "counterfeit goods market",
    ],
}


def list_packs() -> dict[str, list[str]]:
    return {k: list(v) for k, v in KEYWORD_PACKS.items()}


def pack_names() -> list[str]:
    return list(KEYWORD_PACKS.keys())


def category_for_pack(pack: str) -> str:
    for cat, packs in PACK_CATEGORIES.items():
        if pack in packs:
            return cat
    return "other"


def list_packs_by_category() -> dict[str, dict[str, list[str]]]:
    """{category: {pack: keywords}} preserving PACK_CATEGORIES order."""
    out: dict[str, dict[str, list[str]]] = {}
    for cat, packs in PACK_CATEGORIES.items():
        block: dict[str, list[str]] = {}
        for p in packs:
            if p in KEYWORD_PACKS:
                block[p] = list(KEYWORD_PACKS[p])
        if block:
            out[cat] = block
    # any pack not listed in categories
    known = {p for ps in PACK_CATEGORIES.values() for p in ps}
    orphan = {p: list(KEYWORD_PACKS[p]) for p in KEYWORD_PACKS if p not in known}
    if orphan:
        out["other"] = orphan
    return out


def print_packs_catalog() -> None:
    """Pretty-print packs grouped by category (menu / CLI help)."""

    table = Table(title=i18n.t("tbl_cyber_packs"), box=box.ROUNDED, expand=True)
    table.add_column(i18n.t("th_category"), style="bold magenta", no_wrap=True)
    table.add_column(i18n.t("th_pack"), style="bold cyan", no_wrap=True)
    table.add_column("#", justify="right", style="dim", width=4)
    table.add_column(i18n.t("th_sample_kw"), style="white")
    for cat, packs in list_packs_by_category().items():
        first = True
        for name, kws in packs.items():
            sample = ", ".join(kws[:4])
            if len(kws) > 4:
                sample += f" … (+{len(kws) - 4})"
            table.add_row(
                cat if first else "",
                name,
                str(len(kws)),
                sample,
            )
            first = False
        table.add_row("", "", "", "")
    console.print(table)
    console.print(
        "[dim]Use --pack NAME | all | custom. "
        "CSAM / child-exploitation packs are not available.[/dim]"
    )


def resolve_queries(
    pack: str | None = None,
    extra: list[str] | None = None,
) -> list[tuple[str, str]]:
    """Return list of (pack_name, query)."""
    out: list[tuple[str, str]] = []
    if pack and pack != "all":
        if pack not in KEYWORD_PACKS:
            raise ValueError(
                f"Pack sconosciuto: {pack}. "
                f"Categorie/pack: {', '.join(pack_names())}, all, custom"
            )
        for q in KEYWORD_PACKS[pack]:
            out.append((pack, q))
    elif pack == "all" or pack is None:
        for name, qs in KEYWORD_PACKS.items():
            for q in qs:
                out.append((name, q))
    for q in extra or []:
        q = q.strip()
        if q:
            out.append(("custom", q))
    # dedupe by query lower
    seen = set()
    uniq = []
    for p, q in out:
        key = q.lower()
        if key in seen:
            continue
        seen.add(key)
        uniq.append((p, q))
    return uniq


def _chat_row(chat, *, pack: str, query: str, source: str) -> dict:
    from modules.channel_geo import apply_geo_to_channel

    mega = bool(getattr(chat, "megagroup", False))
    mono = bool(getattr(chat, "monoforum", False))
    row = {
        "id": getattr(chat, "id", None),
        "title": getattr(chat, "title", None),
        "username": getattr(chat, "username", None),
        "broadcast": bool(getattr(chat, "broadcast", False)),
        "megagroup": mega,
        # Telegram "Messages" / comments monoforum: flagged megagroup but
        # GetParticipants → CHANNEL_MONOFORUM_UNSUPPORTED (not enumerable).
        "monoforum": mono,
        "forum": bool(getattr(chat, "forum", False)),
        "linked_monoforum_id": getattr(chat, "linked_monoforum_id", None),
        "enumerable": bool(mega and not mono),
        "participants_count": getattr(chat, "participants_count", None),
        "pack": pack,
        "query": query,
        "source": source,
        "scam": bool(getattr(chat, "scam", False)),
        "fake": bool(getattr(chat, "fake", False)),
        "verified": bool(getattr(chat, "verified", False)),
    }
    return apply_geo_to_channel(row)


# Tokens that SHOULD appear in title/username for a hit to count (per pack).
# Telegram Search is fuzzy — without this, packs return unrelated popular channels.
PACK_RELEVANCE: dict[str, list[str]] = {
    # --- cyber ---
    "ransomware": [
        "ransomware", "ransom", "lockbit", "alphv", "cl0p", "clop", "clopdata",
        "conti", "play ransom", "ransomhub", "leak blog", "data leak", "extortion",
        "akira", "royal ransom", "black basta", "blackbasta", "bianlian",
        "blackcat", "alphv", "medusa", "qilin", "rhysida", "8base", "cactus",
        "ransom leak", "victim blog", "data leak site", "ransom note",
        "lock bit", "lockbit3", "lockbit 3",
    ],
    "stealers": [
        "stealer", "stealers", "redline", "raccoon", "vidar", "lumma", "risepro",
        "aurora stealer", "meta stealer", "log market", "logs shop", "stealer log",
        "raccoon stealer", "redline stealer", "mars stealer", "rhadamanthys",
        "stealc", "age stealer", "cryptbot", "logs market", "log shop",
        "cookie stealer", "telegram stealer", "infostealer", "info stealer",
        "steal logs", "logs sell", "logs dump",
    ],
    "access": [
        "initial access", "access broker", "iab", "rdp shop", "rdp access",
        "cpanel", "shell access", "ssh access", "vpn access", "vps access",
        "rdp sell", "access market", "compromised access", "rdp shops",
    ],
    "carding": [
        "carding", "carder", "cvv", "fullz", "dumps", "bin check", "bins ",
        "credit card", "cc shop", "cvv shop", "dump shop", "card shop",
        "ccv", "cvv2", "fullz shop", "bins shop", "checker bin", "cc dump",
        "card market", "bank cc", "debit dump", "track1", "track2",
    ],
    "ddos": [
        "ddos", "stresser", "booter", "ip stresser", "layer7", "layer 7",
        "dos service", "ddos service", "boot service",
    ],
    "leaks": [
        "leak", "leaks", "breach", "combolist", "combo list", "data dump",
        "database leak", "cloud leak", "ultra leak", "breach forum", "dump db",
    ],
    "malware": [
        "malware", "rat ", "remote access", "c2 panel", "c&c", "crypter",
        "exploit kit", "botnet", "payload", "trojan", "backdoor", "loader",
        "asyncrat", "njrat", "quasar",
    ],
    "hacktivism": [
        "hacktivist", "hacktivism", "noname", "noname057", "killnet", "ddosia",
        "anonymous", "pro-russian", "prorussian", "it army", "cyber army",
        "opisrael", "oprussia", "ddosiar",
    ],
    # --- illicit / other ---
    "crypto": [
        "mixer", "tumbler", "launder", "drainer", "drain", "seed phrase",
        "monero", "xmr", "btc mixer", "usdt otc", "crypto scam", "wallet steal",
        "crypto launder", "tornado", "coin join", "coinjoin",
    ],
    "drugs": [
        "drug", "drugs", "cocaine", "coke", "mdma", "ecstasy", "cannabis", "weed",
        "marijuana", "ganja", "heroin", "ketamine", "keta", "lsd", "narcotic",
        "narcotics", "opioid", "fentanyl", "meth", "amphetamine", "hashish",
        "psychedelic", "psychedelics", "shroom", "mushroom", "xanax", "oxycontin",
        "street pharma", "thc", "dmt", "narco", "narcos", "cartel", "закладк",
        "мефедрон", "меф", "кокаин", "наркот", "гашиш", "амфетамин", "соль ",
        "blotter", "edibles", "kush", "skunk",
    ],
    "weapons": [
        "gun shop", "guns shop", "weapon", "weapons", "firearm", "ammunition",
        "ammo shop", "ammoshop", "rifle", "pistol", "arms dealer", "glock",
        "ak47", "ak-47", "armory", "firearms", "shotgun", "carbine",
        "illegal gun", "gun market",
    ],
    "documents": [
        "passport", "fake id", "forged", "driving license", "fake visa",
        "document forgery", "id card", "counterfeit paper", "clone id",
        "fake dl", "id template", "passport scan", "fake papers",
        "fake passport", "forged id", "fake documents", "docs shop",
        "id forge", "scan passport", "dl template", "visa fake",
        "eu passport", "us passport", "identity document", "psd passport",
        "fake id card", "novelty id", "high quality id",
    ],
    "terrorism": [
        "terror", "terrorist", "jihad", "jihadist", "extremist", "extremism",
        "isis", "daesh", "bomb", "martyr", "radical", "mujahid", "mujahideen",
        "caliphate", "islamic state", "шахид", "pro-isis", "pro isis",
    ],
    "fraud": [
        "phishing", "scam", "otp bot", "sim swap", "bec", "fullz", "log sell",
        "account takeover", "bank log", "romance scam", "invoice fraud",
        "payroll fraud", "otpbot", "smishing",
    ],
    "counterfeit": [
        "counterfeit", "fake euro", "fake dollar", "replica", "fake note",
        "fake bill", "fake money", "fake luxury", "superfake", "rep shop",
    ],
}

# Pack-specific noise (substring match on title/@) — applied in addition to relevance.
PACK_NOISE: dict[str, list[str]] = {
    "drugs": [
        "cybersec", "cybersecurity", "infosec", "bug bounty", "tryhackme",
        "hackthebox", "oscp", "ethical hack", "dfir", "corso cyber",
        "security news", "malware analysis",
        # brand collisions on short tokens (dmt/thc)
        "table tennis", "pedal shop", "guitar", "tuning shop", "одежды",
        "psytrance", "trance music",
    ],
    "weapons": [
        "csgo", "cs2", "counter-strike", "valorant", "warzone", "cod ",
        "airsoft", "paintball", "bf6", "battlefield", "game gun", "skin gun",
        "cybersec", "infosec", "tryhackme",
        "ammonia", "chemical",
    ],
    "documents": [
        "travel tip", "visa guide", "immigration news", "embassy",
        "cybersec", "infosec", "passport photo tip",
    ],
    "terrorism": [
        "counter terror", "counterterrorism", "anti-terror", "news agency",
        "cybersec", "infosec", "documentary",
        "vip signal", "gold vip", "trading signal", "magarotto",
    ],
    "crypto": [
        "price alert", "trading signal", "binance official", "coinbase learn",
        "nft art", "cybersec course", "infosec",
    ],
    "fraud": [
        "scam alert", "scam warning", "anti-scam", "how to avoid scam",
        "cybersec", "infosec", "tryhackme",
    ],
    "counterfeit": [
        "authenticity check", "legit check", "cybersec", "infosec",
    ],
    "ransomware": [
        "ransomware protection", "backup tip", "how to prevent ransomware",
        "antivirus", "tryhackme", "hackthebox", "corso ",
        "blackcatcard", "crypto signal", "meme", "free crypto",
    ],
    "stealers": [
        " stealer detection", "how to remove stealer", "tryhackme", "hackthebox",
        "corso ", "antivirus",
    ],
    "access": [
        "free rdp trial", "aws access key tutorial", "tryhackme", "hackthebox",
        "corso ",
    ],
    "carding": [
        "stop carding", "carding is illegal warning", "tryhackme", "cybersec course",
    ],
    "ddos": [
        "ddos protection", "cloudflare", "mitigation", "tryhackme", "hackthebox",
        "corso ",
    ],
    "leaks": [
        "have i been pwned", "password tip", "tryhackme", "hackthebox", "corso ",
    ],
    "malware": [
        "malware analysis course", "tryhackme", "hackthebox", "corso malware",
        "sandbox tutorial", "dfir training",
    ],
    "hacktivism": [
        "hacktivism documentary", "tryhackme", "hackthebox", "corso ",
    ],
}

# Global noise for packs that are NOT classic cyber-crime tooling
_GLOBAL_NOISE_NON_CYBER = [
    "cybersec", "cybersecurity", "cyber security", "infosec", "info sec",
    "bug bounty", "ethical hack", "ethical hacking", "tryhackme", "hackthebox",
    "oscp", "comptia", "certificazione", "corso cyber", "dfir training",
    "cybersecurity news", "cyber security news", "security news", "privacy news",
]

# Always-drop titles for ALL packs (public TG returns these on stealer/ransomware queries)
_GLOBAL_NOISE_ALWAYS = [
    "cybersecurity news everyday",
    "cyber security news chat",
    "cyber security news",
    "cybersecurity & privacy",
    "cibsecurity",
    "cybernotif",
]

_CYBER_PACKS = set(PACK_CATEGORIES.get("cyber", []))

# Packs that over-filter on TG fuzzy hits — also accept long query tokens in title/@
_RELAXED_QUERY_MATCH = frozenset(
    {"ransomware", "stealers", "carding", "documents", "access", "malware"}
)


def _blob(ch: dict) -> str:
    return (
        f"{ch.get('title') or ''} {ch.get('username') or ''} {ch.get('about') or ''}"
    ).lower()


# 3-letter tokens that are distinctive for packs (normally filtered as too short)
_SHORT_KEEP = {
    "thc", "dmt", "lsd", "cvv", "iab", "otp", "bec", "xmr", "btc",
    "isis", "меф",
}

# stopwords / generic marketplace words
_TOKEN_STOP = {
    "telegram", "shop", "market", "sell", "vendor", "service", "channel",
    "the", "and", "for", "with", "ammo", "guns", "fake", "free", "news",
    "from", "this", "that", "into", "watch", "media", "pro",
}


def _query_tokens(query: str | None) -> list[str]:
    if not query:
        return []
    out = []
    for t in query.lower().replace("-", " ").replace("_", " ").split():
        t = re.sub(r"[^\w]+", "", t, flags=re.UNICODE).lower()
        if not t or t in _TOKEN_STOP:
            continue
        if len(t) < 3:
            continue
        if len(t) == 3 and t not in _SHORT_KEEP:
            continue
        out.append(t)
    return out


def _token_in_text(tok: str, text: str) -> bool:
    """Substring match; short tokens must start an alnum run (thcshop, isis_x)."""
    if not tok:
        return False
    if len(tok) >= 4:
        return tok in text
    # (?<!\w)thc matches "thc shop" and "thcshop", not "xxxthc"
    return bool(re.search(rf"(?<!\w){re.escape(tok)}", text))


def is_relevant_hit(ch: dict, pack: str, query: str | None = None) -> bool:
    """Keep hit only if title/@ matches pack/query tokens and fails noise lists."""
    if pack == "custom":
        return True

    text = _blob(ch)
    if not text.strip():
        return False

    # Always-drop cybersec-news FPs (TG search returns these on stealer/ransom queries)
    for n in _GLOBAL_NOISE_ALWAYS:
        if n in text:
            return False

    # Pack-specific noise
    for n in PACK_NOISE.get(pack, []):
        if n in text:
            return False

    # Extra cybersec-course noise on non-cyber packs
    if pack not in _CYBER_PACKS:
        for n in _GLOBAL_NOISE_NON_CYBER:
            if n in text:
                return False

    # Also drop pure "security news" / privacy news channels on cyber packs
    if pack in _CYBER_PACKS:
        for n in ("security news", "privacy news", "cybersecurity news", "cyber security news"):
            if n in text and not any(
                brand in text
                for brand in ("lockbit", "stealer", "ransomware", "killnet", "noname", "redline", "vidar")
            ):
                return False

    pack_must = list(PACK_RELEVANCE.get(pack) or [])
    q_toks = _query_tokens(query)
    pack_flat = {x.replace(" ", "") for x in pack_must}

    # Pack with relevance lexicon: require at least one pack token.
    # Query tokens alone must NOT keep hits (avoids deep-pivot FPs like "Power"/"Игра"),
    # except for packs that historically over-filter (relaxed long-query match).
    if pack_must:
        if any(_token_in_text(tok, text) for tok in pack_must):
            return True
        # Allow exact pack-brand queries even if listed only via query (e.g. custom overlap)
        brand = [t for t in q_toks if len(t) >= 6 and t in pack_flat]
        if any(_token_in_text(tok, text) for tok in brand):
            return True
        # Relaxed: long query tokens (≥5) for packs that returned 0 after noise filter
        if pack in _RELAXED_QUERY_MATCH:
            long_q = [t for t in q_toks if len(t) >= 5]
            if any(_token_in_text(tok, text) for tok in long_q):
                return True
        return False

    # custom / unknown pack → query tokens or accept
    if q_toks:
        return any(_token_in_text(tok, text) for tok in q_toks)
    return True


async def search_contacts(
    client: TelegramClient,
    query: str,
    *,
    pack: str,
    limit: int = 20,
) -> list[dict]:
    try:
        res = await client(SearchRequest(q=query[:100], limit=limit))
    except FloodWaitError as e:
        ui.scan_log(
            f"FloodWait {e.seconds}s on contacts.Search('{query}') — skip"
        )
        return []
    except Exception as e:
        ui.err(f"contacts.Search error: {type(e).__name__}: {e}")
        return []

    hits = []
    for c in res.chats or []:
        if isinstance(c, Channel):
            hits.append(_chat_row(c, pack=pack, query=query, source="contacts.Search"))
    return hits


async def search_global(
    client: TelegramClient,
    query: str,
    *,
    pack: str,
    limit: int = 20,
) -> list[dict]:
    try:
        me = await client.get_input_entity("me")
        res = await client(
            SearchGlobalRequest(
                q=query[:100],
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
        ui.scan_log(
            f"FloodWait {e.seconds}s on SearchGlobal('{query}') — skip"
        )
        return []
    except Exception as e:
        ui.err(f"SearchGlobal error: {type(e).__name__}: {e}")
        return []

    hits = []
    for c in res.chats or []:
        if isinstance(c, Channel):
            hits.append(_chat_row(c, pack=pack, query=query, source="messages.SearchGlobal"))
    return hits


async def discover_cybercrime(
    client: TelegramClient,
    *,
    pack: str = "all",
    extra_queries: list[str] | None = None,
    use_global: bool = True,
    use_posts: bool = True,
    use_hashtag: bool = True,
    use_web: bool = True,
    use_about: bool = True,
    deep: bool = False,
    limit_per_query: int = 15,
    max_queries: int | None = None,
    fingerprint: bool = True,
    fingerprint_sample: int = 12,
) -> dict:
    """
    Run keyword packs across multiple search APIs → filter → optional fingerprint.

    Surfaces:
      contacts.Search · messages.SearchGlobal · #hashtag · SearchPosts (Premium)
      · web site:t.me · GetFullChannel about enrichment
      · deep: query variants · username probe · dialog scan · pivot seeds
    """
    from modules.channel_track import build_fingerprint, save_fingerprint
    from modules import search_expand as sx

    queries = resolve_queries(pack if pack != "custom" else None, extra_queries)
    if pack == "custom" and extra_queries:
        queries = [("custom", q) for q in extra_queries]
    if max_queries:
        queries = queries[:max_queries]

    scraped_at = datetime.utcnow().isoformat() + "Z"
    report = {
        "scraped_at": scraped_at,
        "pack": pack,
        "deep": deep,
        "queries_run": [],
        "channels": [],
        "fingerprinted": [],
        "apis": {
            "contacts.Search": True,
            "messages.SearchGlobal": use_global,
            "channels.SearchPosts": use_posts,
            "hashtag": use_hashtag,
            "web.site:t.me": use_web,
            "GetFullChannel.about": use_about,
            "deep.variants": deep,
            "deep.username_probe": deep,
            "deep.dialogs_scan": deep,
            "deep.pivot": deep,
        },
        "notes": [
            "Authorized threat-intel / lab OSINT only.",
            "Public search surface — non enumera membri di broadcast chiusi.",
            "Multi-API: contacts + SearchGlobal + hashtag + SearchPosts(Premium) + web t.me.",
            "Hit senza token pack in title/@/about vengono scartati.",
        ],
        "filtered_noise": 0,
    }
    if deep:
        report["notes"].append(
            "DEEP mode: varianti query su miss, username probe, scan dialog, pivot dai hit."
        )

    by_id: dict[int, dict] = {}
    noise = 0
    raw_total = 0
    free_sources_hit = 0
    ran_keys: set[str] = set()

    # Free path is always on. SearchPosts is optional Premium — probe at most once.
    sx.reset_search_posts_state()
    ui.scan_log(
        "API gratis: contacts.Search + SearchGlobal"
        + (" + hashtag" if use_hashtag else "")
        + (" + web site:t.me" if use_web else "")
        + (" · SearchPosts=auto" if use_posts else "")
        + (" · DEEP=on" if deep else "")
    )

    def _ingest(hits: list[dict], pname: str, q: str) -> tuple[int, int]:
        nonlocal noise
        kept = 0
        local_noise = 0
        for h in hits:
            cid = h.get("id")
            if not cid:
                continue
            if not is_relevant_hit(h, pname, query=q):
                noise += 1
                local_noise += 1
                continue
            kept += 1
            if cid not in by_id:
                h["matched_queries"] = [q]
                h["matched_packs"] = [pname]
                h["sources"] = [h.get("source")]
                by_id[cid] = h
            else:
                if q not in by_id[cid]["matched_queries"]:
                    by_id[cid]["matched_queries"].append(q)
                if pname not in by_id[cid]["matched_packs"]:
                    by_id[cid]["matched_packs"].append(pname)
                src = h.get("source")
                if src and src not in (by_id[cid].get("sources") or []):
                    by_id[cid].setdefault("sources", []).append(src)
        return kept, local_noise

    async def _run_one(pname: str, q: str, *, tag: str = "Search") -> dict:
        nonlocal raw_total, free_sources_hit
        key = f"{pname}|{q.lower()}"
        if key in ran_keys:
            return {"skipped": True, "hits_kept": 0}
        ran_keys.add(key)

        ui.progress(f"[{tag}] pack={pname}  q='{q}'")
        # Deep secondary passes: contacts(+global) only — avoid FloodWait storms
        secondary = str(tag).startswith("deep-")
        hits = await search_contacts(client, q, pack=pname, limit=limit_per_query)
        n_contacts = len(hits)
        n_global = n_hash = n_posts = n_web = n_probe = 0

        if use_global:
            g = await search_global(client, q, pack=pname, limit=limit_per_query)
            n_global = len(g)
            hits.extend(g)
        if use_hashtag and not secondary:
            toks = _query_tokens(q) or [t for t in q.split() if len(t) >= 4][:1]
            if toks:
                hhits = await sx.search_hashtag_global(
                    client,
                    toks[0],
                    pack=pname,
                    limit=max(8, limit_per_query // 2),
                    chat_row_fn=_chat_row,
                )
                n_hash = len(hhits)
                hits.extend(hhits)
        if (
            use_posts
            and not secondary
            and sx.search_posts_status() not in ("no_premium", "exhausted")
        ):
            phits = await sx.search_posts(
                client,
                q,
                pack=pname,
                limit=limit_per_query,
                chat_row_fn=_chat_row,
            )
            n_posts = len(phits)
            hits.extend(phits)
        if use_web and not secondary:
            web_users = await sx.search_web_tme(q, limit=8)
            if web_users:
                ui.scan_log(
                    f"web t.me: {', '.join('@'+u for u in web_users[:6])}"
                )
                whits = await sx.resolve_web_usernames(
                    client,
                    web_users,
                    pack=pname,
                    query=q,
                    chat_row_fn=_chat_row,
                )
                n_web = len(whits)
                hits.extend(whits)

        # Username probe only on primary thin results (not on pivots)
        if deep and not secondary and (n_contacts + n_global) < 3:
            stems = _query_tokens(q) or sx.expand_query_variants(q, max_variants=4)
            ph = await sx.probe_username_stems(
                client,
                stems,
                pack=pname,
                query=q,
                chat_row_fn=_chat_row,
                limit=6,
            )
            n_probe = len(ph)
            hits.extend(ph)

        if use_about and hits:
            await sx.enrich_hits_about(client, hits, max_enrich=min(12, len(hits)))

        kept, local_noise = _ingest(hits, pname, q)
        raw_total += len(hits)
        free_sources_hit += n_contacts + n_global + n_hash + n_web + n_probe
        ui.scan_log(
            f"raw={len(hits)} (c={n_contacts} g={n_global} h={n_hash} "
            f"p={n_posts} w={n_web} pr={n_probe}) kept={kept} noise={local_noise}"
        )
        entry = {
            "pack": pname,
            "query": q,
            "hits_raw": len(hits),
            "hits_kept": kept,
            "hits_noise": local_noise,
            "by_api": {
                "contacts": n_contacts,
                "global": n_global,
                "hashtag": n_hash,
                "posts": n_posts,
                "web": n_web,
                "username_probe": n_probe,
            },
            "tag": tag,
        }
        report["queries_run"].append(entry)
        await asyncio.sleep(0.4)
        return entry

    # --- Pass 1: pack queries ---
    for i, (pname, q) in enumerate(queries, 1):
        entry = await _run_one(pname, q, tag=f"{i}/{len(queries)}")
        # Deep recovery: if primary miss, try variants
        if deep and entry.get("hits_kept", 0) == 0 and not entry.get("skipped"):
            variants = [
                v for v in sx.expand_query_variants(q, max_variants=4) if v.lower() != q.lower()
            ]
            for v in variants[:2]:
                await _run_one(pname, v, tag="deep-variant")

    # --- Pass 2 (deep): dialog scan ---
    if deep:
        scan_pack = pack if pack not in ("all", "custom") else (
            queries[0][0] if queries else "hacktivism"
        )
        ui.progress(f"[deep] dialogs.scan pack={scan_pack}")
        try:
            dhits = await sx.scan_dialogs_for_relevance(
                client,
                pack=scan_pack,
                relevance_fn=is_relevant_hit,
                chat_row_fn=_chat_row,
                limit=120,
            )
            kept, local_noise = _ingest(dhits, scan_pack, f"dialog:{scan_pack}")
            raw_total += len(dhits)
            free_sources_hit += len(dhits)
            ui.scan_log(
                f"dialogs raw={len(dhits)} kept={kept} noise={local_noise}"
            )
            report["queries_run"].append(
                {
                    "pack": scan_pack,
                    "query": f"dialog:{scan_pack}",
                    "hits_raw": len(dhits),
                    "hits_kept": kept,
                    "hits_noise": local_noise,
                    "by_api": {"dialogs_scan": len(dhits)},
                    "tag": "deep-dialogs",
                }
            )
        except Exception as e:
            ui.scan_log(f"dialogs.scan skip: {type(e).__name__}: {e}")

    # --- Pass 3 (deep): pivot seeds from kept hits ---
    if deep and by_id:
        pivot_pack = pack if pack not in ("all", "custom") else (
            next(iter(by_id.values())).get("matched_packs") or ["custom"]
        )
        if isinstance(pivot_pack, list):
            pivot_pack = pivot_pack[0] if pivot_pack else "custom"
        seeds = sx.pivot_queries_from_hits(
            list(by_id.values()),
            max_new=3,
            pack_tokens=list(PACK_RELEVANCE.get(str(pivot_pack)) or []),
        )
        ui.scan_log(
            f"[deep] pivot seeds={seeds[:6]}{'…' if len(seeds) > 6 else ''}"
        )
        for seed in seeds:
            await _run_one(str(pivot_pack), seed, tag="deep-pivot")

    def _hit_rank(x: dict) -> tuple:
        """Prefer real megagroups; demote monoforum (not enumerable)."""
        mono = 1 if x.get("monoforum") else 0
        enum = 1 if x.get("enumerable") or (x.get("megagroup") and not mono) else 0
        nouser = 1 if not x.get("username") else 0
        not_bc = 0 if x.get("broadcast") else 1
        hits = len(x.get("matched_queries") or [])
        # monoforum last among otherwise equal hits
        return (mono, -enum, -nouser, -not_bc, -hits, (x.get("title") or ""))

    channels = sorted(by_id.values(), key=_hit_rank)
    for ch in channels:
        ch["osint_score"] = {
            "megagroup": bool(ch.get("megagroup")),
            "monoforum": bool(ch.get("monoforum")),
            "enumerable": bool(
                ch.get("enumerable")
                if "enumerable" in ch
                else (ch.get("megagroup") and not ch.get("monoforum"))
            ),
            "no_username": not bool(ch.get("username")),
            "broadcast": bool(ch.get("broadcast")),
            "matched_queries": len(ch.get("matched_queries") or []),
        }
    report["channels"] = channels
    # Search hits often omit participants_count — fill for report table
    missing_n = [c for c in channels if c.get("participants_count") is None]
    if missing_n:
        ui.scan_log(
            f"Enrich iscritti≈ for {min(len(missing_n), 40)}/{len(missing_n)} channels…"
        )
        await sx.enrich_hits_about(client, missing_n[:40], max_enrich=40)
    report["notes"].append(
        "Ranking: enumerable megagroup > no_username > non-broadcast > hit count "
        "(monoforum / Messages demoted — GetParticipants unsupported)."
    )
    report["filtered_noise"] = noise
    if not by_id and not deep:
        report["notes"].append(
            "0 canali dopo filtro — prova deep=True (menu 2 / --deep) per varianti + web + username probe."
        )
    report["raw_hits_total"] = raw_total
    report["free_api_hits"] = free_sources_hit
    posts_st = sx.search_posts_status()
    if posts_st == "no_premium":
        report["apis"]["channels.SearchPosts"] = "skipped_no_premium"
        report["notes"].append(
            "SearchPosts saltato (serve Telegram Premium). "
            "I risultati gratis arrivano da contacts.Search + SearchGlobal."
        )
    elif posts_st == "exhausted":
        report["apis"]["channels.SearchPosts"] = "quota_exhausted"
    report["notes"].append(
        f"Hit grezzi API={raw_total} (di cui gratis≈{free_sources_hit}) · "
        f"unique kept={len(channels)} · noise filtered={noise}"
        + (f" · deep_queries={sum(1 for x in report['queries_run'] if str(x.get('tag','')).startswith('deep'))}" if deep else "")
    )
    if not channels and pack in ("drugs", "terrorism", "narcotics"):
        report["notes"].append(
            "Telegram sopprime molte query pubbliche su narcotici/terrorismo "
            "(contacts.Search torna 0 su cocaine/mdma/jihadist…). "
            "Il pack usa termini che ancora surfaceano (psychedelic/narco/thc, "
            "terror news/isis). Se ancora vuoto: prova --deep / --pack custom -q '…' "
            "o abilita Premium SearchPosts."
        )
    if pack == "drugs" and channels:
        report["notes"].append(
            "N.B. narcotics: Telegram blocca le keyword classiche; "
            "risultati tipici = psychedelic/thc/dmt/narco surface pubblica."
        )

    if fingerprint and channels:
        ui.progress(
            f"Fingerprinting {min(len(channels), 40)} channels for long-term track…"
        )
        for ch in channels[:40]:
            target = f"@{ch['username']}" if ch.get("username") else str(ch["id"])
            labels = ["cybercrime"] + (ch.get("matched_packs") or [])
            try:
                # Prefer username resolve; id alone may fail if never seen
                if not ch.get("username"):
                    report["fingerprinted"].append(
                        {
                            "id": ch["id"],
                            "skipped": "no public username — join/dialog needed",
                        }
                    )
                    continue
                fp = await build_fingerprint(
                    client,
                    target,
                    message_sample=fingerprint_sample,
                    labels=labels,
                )
                await save_fingerprint(fp, source="cybercrime")
                # Prefer authoritative full-channel count on the report row
                if fp.get("participants_count") is not None:
                    ch["participants_count"] = fp.get("participants_count")
                report["fingerprinted"].append(
                    {
                        "id": fp.get("channel_id"),
                        "username": fp.get("username"),
                        "title": fp.get("title"),
                        "ok": True,
                        "participants_count": fp.get("participants_count"),
                    }
                )
            except Exception as e:
                report["fingerprinted"].append(
                    {
                        "id": ch.get("id"),
                        "username": ch.get("username"),
                        "ok": False,
                        "error": f"{type(e).__name__}: {e}",
                    }
                )
            await asyncio.sleep(0.35)

    return report


def display_cybercrime(report: dict):
    ui.report_begin(i18n.t("rpt_cybercrime"), subtitle=str(report.get("pack") or ""), kind="cybercrime")
    fps_ok = sum(1 for x in (report.get("fingerprinted") or []) if x.get("ok"))
    ui.report_kv(
        i18n.t("tbl_summary"),
        [
            ("pack", report.get("pack")),
            ("queries", len(report.get("queries_run") or [])),
            ("channels", len(report.get("channels") or [])),
            ("noise_filtered", report.get("filtered_noise", 0)),
            ("fingerprinted", fps_ok),
        ],
    )
    ui.report_notes(report.get("notes"))

    t = ui.report_table(i18n.t("tbl_cyber_channels"))
    t.expand = True
    t.add_column("#", style="dim", width=3, justify="right", no_wrap=True)
    t.add_column(i18n.t("th_geo"), style="bold bright_green", width=4, justify="center", no_wrap=True)
    t.add_column(i18n.t("th_members"), justify="right", style="bright_green", width=7, no_wrap=True)
    t.add_column(i18n.t("th_username"), style="green", width=16, no_wrap=True, overflow="ellipsis")
    t.add_column(i18n.t("th_title"), ratio=2, min_width=12, overflow="ellipsis", no_wrap=True)
    t.add_column(i18n.t("th_type"), style="magenta", width=9, no_wrap=True)
    t.add_column(i18n.t("th_mega"), justify="center", style="bold", width=4, no_wrap=True)
    t.add_column(i18n.t("th_packs"), style="dim", width=10, no_wrap=True, overflow="ellipsis")
    t.add_column(i18n.t("th_id"), style="dim cyan", width=12, no_wrap=True)

    channels = sorted(
        report.get("channels") or [],
        key=lambda c: (
            0 if c.get("enumerable") or (c.get("megagroup") and not c.get("monoforum")) else 1,
            1 if c.get("monoforum") else 0,
            -len(c.get("matched_queries") or []),
            (c.get("title") or ""),
        ),
    )
    for i, ch in enumerate(channels[:60], 1):
        if ch.get("monoforum"):
            kind = "monoforum"
        elif ch.get("broadcast"):
            kind = "broadcast"
        elif ch.get("megagroup"):
            kind = "megagroup"
        else:
            kind = "channel"
        mega_mark = (
            "✗"
            if ch.get("monoforum")
            else (
                "★"
                if ch.get("enumerable") or (ch.get("megagroup") and not ch.get("monoforum"))
                else ("·" if not ch.get("username") else "")
            )
        )
        uname = ch.get("username")
        if uname:
            href = f"https://t.me/{uname}"
            uname_cell = f"[link={href}][underline]@{uname}[/underline][/link]"
        else:
            uname_cell = "[yellow]-[/yellow]"
        from modules.channel_geo import apply_geo_to_channel, format_geo_cell

        if not ch.get("geo"):
            apply_geo_to_channel(ch)
        n_mem = ch.get("participants_count")
        mem_cell = f"[bright_green]{n_mem}[/bright_green]" if n_mem is not None else "[dim]?[/dim]"
        t.add_row(
            str(i),
            format_geo_cell(ch, compact=True),
            mem_cell,
            uname_cell,
            (ch.get("title") or "-")[:40],
            kind[:9],
            mega_mark,
            ",".join(ch.get("matched_packs") or [])[:10],
            str(ch.get("id") or "-"),
        )
    if channels:
        ui.report_print(t)
        # Expand CC → full nationality for top hits (readable even if table is narrow)
        from modules.channel_geo import apply_geo_to_channel, format_geo_label

        geo_rows: list[tuple[str, object]] = []
        for ch in channels[:15]:
            if not ch.get("geo"):
                apply_geo_to_channel(ch)
            if ch.get("geo") in (None, "UNK"):
                continue
            tag = f"@{ch['username']}" if ch.get("username") else str(ch.get("id") or "?")
            geo_rows.append((tag, format_geo_label(ch)))
        if geo_rows:
            ui.report_kv(i18n.t("th_geo_full"), geo_rows)
    else:
        ui.report_notes([i18n.t("cyber_no_channels")])
    apis = report.get("apis") or {}
    if apis:
        ui.report_kv(
            "APIs",
            [(str(k), "on" if v else "off") for k, v in apis.items()],
        )

    fps = [x for x in (report.get("fingerprinted") or []) if x.get("ok")]
    if fps:
        ui.report_notes(
            [
                f"Fingerprint salvati: {len(fps)} "
                "(ri-trova con menu TRACK / python punkgram.py track resolve -i ID)"
            ]
        )
    ui.report_end()
