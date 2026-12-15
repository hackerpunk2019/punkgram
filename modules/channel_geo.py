"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Heuristic channel/group geo / nationality inference from title, @username, about.
Telegram does not expose an official country field — this is best-effort OSINT.
"""
from __future__ import annotations

import re
from typing import Any

# Flag emoji → ISO-ish region
_FLAG_RE = re.compile(
    "[\U0001F1E6-\U0001F1FF]{2}"
)

def _flag_cc(flag: str) -> str | None:
    if len(flag) != 2:
        return None
    try:
        return "".join(chr(ord("A") + (ord(ch) - 0x1F1E6)) for ch in flag)
    except Exception:
        return None


# Explicit country / language keywords (lowercase match on blob)
_GEO_KEYWORDS: list[tuple[str, str, str]] = [
    # (token, code, label)
    ("italia", "IT", "Italia"),
    ("italiano", "IT", "Italia"),
    ("italian", "IT", "Italia"),
    ("italy", "IT", "Italia"),
    ("rome", "IT", "Italia"),
    ("milano", "IT", "Italia"),
    ("russia", "RU", "Russia"),
    ("russian", "RU", "Russia"),
    ("русский", "RU", "Russia"),
    ("россия", "RU", "Russia"),
    ("москва", "RU", "Russia"),
    ("ukraine", "UA", "Ucraina"),
    ("україн", "UA", "Ucraina"),
    ("kyiv", "UA", "Ucraina"),
    ("киев", "UA", "Ucraina"),
    ("беларус", "BY", "Bielorussia"),
    ("belarus", "BY", "Bielorussia"),
    ("china", "CN", "Cina"),
    ("chinese", "CN", "Cina"),
    ("中国", "CN", "Cina"),
    ("中文", "CN", "Cina"),
    ("iran", "IR", "Iran"),
    ("persian", "IR", "Iran"),
    ("farsi", "IR", "Iran"),
    ("ایران", "IR", "Iran"),
    ("arab", "AR", "Arabo"),
    ("arabic", "AR", "Arabo"),
    ("saudi", "SA", "Arabia Saudita"),
    ("egypt", "EG", "Egitto"),
    ("turkey", "TR", "Turchia"),
    ("türk", "TR", "Turchia"),
    ("turkce", "TR", "Turchia"),
    ("turkish", "TR", "Turchia"),
    ("germany", "DE", "Germania"),
    ("deutsch", "DE", "Germania"),
    ("german", "DE", "Germania"),
    ("france", "FR", "Francia"),
    ("français", "FR", "Francia"),
    ("french", "FR", "Francia"),
    ("spain", "ES", "Spagna"),
    ("español", "ES", "Spagna"),
    ("spanish", "ES", "Spagna"),
    ("mexico", "MX", "Messico"),
    ("brazil", "BR", "Brasile"),
    ("brasil", "BR", "Brasile"),
    ("português", "BR", "Portoghese"),
    ("portugal", "PT", "Portogallo"),
    ("english", "EN", "Inglese"),
    ("usa", "US", "USA"),
    ("united states", "US", "USA"),
    ("america", "US", "USA"),
    ("uk ", "GB", "UK"),
    ("britain", "GB", "UK"),
    ("london", "GB", "UK"),
    ("india", "IN", "India"),
    ("hindi", "IN", "India"),
    ("pakistan", "PK", "Pakistan"),
    ("nigeria", "NG", "Nigeria"),
    ("africa", "AF", "Africa"),
    ("korea", "KR", "Corea"),
    ("한국", "KR", "Corea"),
    ("japan", "JP", "Giappone"),
    ("日本", "JP", "Giappone"),
    ("vietnam", "VN", "Vietnam"),
    ("thailand", "TH", "Thailandia"),
    ("indonesia", "ID", "Indonesia"),
    ("malaysia", "MY", "Malesia"),
    ("philippines", "PH", "Filippine"),
    ("poland", "PL", "Polonia"),
    ("polski", "PL", "Polonia"),
    ("czech", "CZ", "Cechia"),
    ("romania", "RO", "Romania"),
    ("hungary", "HU", "Ungheria"),
    ("netherlands", "NL", "Paesi Bassi"),
    ("dutch", "NL", "Paesi Bassi"),
    ("israel", "IL", "Israele"),
    ("hebrew", "IL", "Israele"),
    ("kazakhstan", "KZ", "Kazakistan"),
    ("узбек", "UZ", "Uzbekistan"),
    ("uzbekistan", "UZ", "Uzbekistan"),
]

# Common function words for lightweight language scoring
_LANG_STOPS: dict[str, set[str]] = {
    "IT": {"il", "lo", "la", "di", "che", "per", "non", "una", "con", "sono", "questo", "della", "degli"},
    "EN": {"the", "and", "for", "with", "this", "that", "from", "your", "have", "are"},
    "ES": {"el", "los", "las", "del", "que", "para", "con", "una", "por", "este"},
    "DE": {"der", "die", "das", "und", "für", "mit", "nicht", "ein", "eine", "ist"},
    "FR": {"les", "des", "une", "pour", "avec", "dans", "que", "est", "pas"},
    "PT": {"os", "as", "uma", "para", "com", "não", "que", "por", "este"},
    "RU": {"и", "в", "на", "не", "что", "это", "для", "как", "по"},
    "TR": {"ve", "bir", "için", "ile", "bu", "de", "da", "ne"},
}

_LABELS = {
    "IT": "Italia",
    "RU": "Russia",
    "UA": "Ucraina",
    "BY": "Bielorussia",
    "CN": "Cina",
    "IR": "Iran",
    "AR": "Arabo",
    "SA": "Arabia Saudita",
    "EG": "Egitto",
    "TR": "Turchia",
    "DE": "Germania",
    "FR": "Francia",
    "ES": "Spagna",
    "MX": "Messico",
    "BR": "Brasile",
    "PT": "Portogallo",
    "EN": "Inglese",
    "US": "USA",
    "GB": "UK",
    "IN": "India",
    "PK": "Pakistan",
    "NG": "Nigeria",
    "AF": "Africa",
    "KR": "Corea",
    "JP": "Giappone",
    "VN": "Vietnam",
    "TH": "Thailandia",
    "ID": "Indonesia",
    "MY": "Malesia",
    "PH": "Filippine",
    "PL": "Polonia",
    "CZ": "Cechia",
    "RO": "Romania",
    "HU": "Ungheria",
    "NL": "Paesi Bassi",
    "IL": "Israele",
    "KZ": "Kazakistan",
    "UZ": "Uzbekistan",
    "LATIN": "Latino / EN?",
    "CYR": "Cirillico",
    "CJK": "CJK",
    "UNK": "?",
}


def _script_hint(text: str) -> tuple[str | None, str]:
    if not text:
        return None, "empty"
    n = len(text)
    cyr = sum(1 for c in text if "\u0400" <= c <= "\u04FF")
    arab = sum(1 for c in text if "\u0600" <= c <= "\u06FF")
    cjk = sum(1 for c in text if "\u4e00" <= c <= "\u9fff")
    hang = sum(1 for c in text if "\uac00" <= c <= "\ud7af")
    thai = sum(1 for c in text if "\u0e00" <= c <= "\u0e7f")
    heb = sum(1 for c in text if "\u0590" <= c <= "\u05FF")
    deva = sum(1 for c in text if "\u0900" <= c <= "\u097F")
    if cyr / max(n, 1) > 0.15:
        return "CYR", "script:cyrillic"
    if arab / max(n, 1) > 0.12:
        return "AR", "script:arabic"
    if hang / max(n, 1) > 0.08:
        return "KR", "script:hangul"
    if cjk / max(n, 1) > 0.08:
        return "CJK", "script:cjk"
    if thai / max(n, 1) > 0.08:
        return "TH", "script:thai"
    if heb / max(n, 1) > 0.08:
        return "IL", "script:hebrew"
    if deva / max(n, 1) > 0.08:
        return "IN", "script:devanagari"
    return None, "script:latin"


def _lang_score(text: str) -> tuple[str | None, int]:
    toks = re.findall(r"[A-Za-zÀ-ÿ\u0400-\u04FF]{2,}", (text or "").lower())
    if len(toks) < 4:
        return None, 0
    best, score = None, 0
    for code, stops in _LANG_STOPS.items():
        s = sum(1 for t in toks if t in stops)
        if s > score:
            best, score = code, s
    if score >= 2:
        return best, score
    return None, score


def infer_channel_geo(
    *,
    title: str | None = None,
    username: str | None = None,
    about: str | None = None,
) -> dict[str, Any]:
    """
    Infer approximate group nationality / language region.

    Returns:
      code, label, confidence (high|medium|low), signals[]
    """
    blob = f"{title or ''} {username or ''} {about or ''}"
    blob_l = blob.lower()
    signals: list[str] = []
    votes: dict[str, int] = {}

    def vote(code: str, w: int, why: str) -> None:
        if not code:
            return
        votes[code] = votes.get(code, 0) + w
        signals.append(why)

    # Flag emoji
    for m in _FLAG_RE.findall(blob):
        cc = _flag_cc(m)
        if cc:
            vote(cc, 5, f"flag:{cc}")

    # Keywords
    for tok, code, _lab in _GEO_KEYWORDS:
        if tok in blob_l:
            vote(code, 4, f"kw:{tok}")

    # Username country suffixes / codes
    un = (username or "").lower()
    for cc in ("_it", "italia", "_ru", "_ua", "_de", "_fr", "_es", "_br", "_us", "_uk", "_cn", "_ir", "_tr", "_kz"):
        if cc.strip("_") in un or un.endswith(cc):
            mapped = {
                "it": "IT", "italia": "IT", "ru": "RU", "ua": "UA", "de": "DE",
                "fr": "FR", "es": "ES", "br": "BR", "us": "US", "uk": "GB",
                "cn": "CN", "ir": "IR", "tr": "TR", "kz": "KZ",
            }.get(cc.strip("_"), None)
            if mapped:
                vote(mapped, 3, f"user:{cc}")

    # Script
    script_code, script_sig = _script_hint(blob)
    if script_code in ("CYR",):
        vote("RU", 2, script_sig)  # default Cyrillic → RU (weak)
    elif script_code:
        vote(script_code, 2, script_sig)

    # Language stopwords
    lang, sc = _lang_score(blob)
    if lang:
        vote(lang, min(3, sc), f"lang:{lang}({sc})")

    if not votes:
        return {
            "geo": "UNK",
            "geo_label": "?",
            "geo_confidence": "low",
            "geo_signals": ["none"],
        }

    # Pick best
    ranked = sorted(votes.items(), key=lambda x: (-x[1], x[0]))
    code, score = ranked[0]
    # Cyrillic-only weak RU → label as Cirillico if no stronger keyword
    if code == "RU" and score <= 2 and not any(s.startswith("kw:") or s.startswith("flag:") for s in signals):
        label = "Cirillico (RU?)"
        conf = "low"
    elif code == "CJK" and score <= 2:
        label = "CJK (CN/JP?)"
        conf = "low"
    else:
        label = _LABELS.get(code, code)
        conf = "high" if score >= 5 else ("medium" if score >= 3 else "low")

    return {
        "geo": code,
        "geo_label": label,
        "geo_confidence": conf,
        "geo_signals": signals[:8],
    }


def apply_geo_to_channel(ch: dict) -> dict:
    """Mutate channel dict with geo_* fields; return it."""
    info = infer_channel_geo(
        title=ch.get("title"),
        username=ch.get("username"),
        about=ch.get("about"),
    )
    ch.update(info)
    return ch


def format_geo_cell(ch: dict, *, compact: bool = True) -> str:
    """Table cell: compact ISO code (IT) — full label only if compact=False."""
    code = ch.get("geo") or "UNK"
    label = ch.get("geo_label") or "?"
    conf = ch.get("geo_confidence") or "low"
    if code in ("UNK", None) or label == "?":
        return "[dim]?[/dim]"
    style = {
        "high": "bold bright_green",
        "medium": "bold cyan",
        "low": "yellow",
    }.get(conf, "dim")
    if compact:
        # Fits narrow terminals — header is "CC"
        return f"[{style}]{code}[/{style}]"
    short = label if len(label) <= 14 else code
    return f"[{style}]{code} · {short}[/{style}]"


def format_geo_label(ch: dict) -> str:
    """Plain text for kv/dossier: IT · Italia (high)."""
    code = ch.get("geo") or "UNK"
    label = ch.get("geo_label") or "?"
    conf = ch.get("geo_confidence") or ""
    if code in ("UNK", None) or label == "?":
        return "?"
    return f"{code} · {label}" + (f" ({conf})" if conf else "")
