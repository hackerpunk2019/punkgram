"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Advanced OSINT footprinting for Telegram @ / emails — complements
Sherlock + Maigret + Holehe inside the unified pivot report.

Techniques (no paid API keys required):
  1) Username variants / permutations
  2) Ready-to-open dork URLs (Google, DDG, Bing, GitHub, Reddit, …)
  3) Live web search scrape (DDG/Bing HTML) → public pages mentioning @
  4) Wayback Machine CDX historical URLs
  5) GitHub public user probe
  6) Gravatar presence from emails
  7) Common profile URL probes (HEAD/GET best-effort)

Authorized lab / threat-intel use only. Hits are leads — verify before acting.
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import re
from datetime import datetime
from typing import Any
from urllib.parse import quote_plus, quote

_UA = (
    "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/120.0.0.0 Safari/Safari/537.36"
)
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_HREF_RE = re.compile(
    r"""href=["'](https?://[^"'>\s]+)["']""",
    re.I,
)


def normalize_handle(username: str) -> str:
    return re.sub(r"[^A-Za-z0-9._]", "", (username or "").strip().lstrip("@"))


def generate_username_variants(username: str, *, limit: int = 24) -> list[str]:
    """Permutations operators often reuse across platforms."""
    u = normalize_handle(username)
    if len(u) < 3:
        return []
    base = u
    low = u.lower()
    out: list[str] = []
    seen: set[str] = set()

    def add(x: str) -> None:
        x = (x or "").strip()
        if len(x) < 3 or x.lower() in seen:
            return
        seen.add(x.lower())
        out.append(x)

    add(base)
    add(low)
    # separators
    if "_" not in low and len(low) >= 6:
        mid = len(low) // 2
        add(f"{low[:mid]}_{low[mid:]}")
        add(f"{low[:mid]}.{low[mid:]}")
        add(f"{low[:mid]}-{low[mid:]}")
    add(low.replace("_", ""))
    add(low.replace(".", ""))
    add(low.replace("-", ""))
    add(low.replace("_", "."))
    add(low.replace(".", "_"))
    add(low.replace("-", "_"))
    # suffixes / prefixes common in threat ops
    for sfx in ("_official", "_real", "1", "01", "123", "_tg", "tg", "x", "xx"):
        add(f"{low}{sfx}")
    for pfx in ("the", "real", "its"):
        add(f"{pfx}{low}")
        add(f"{pfx}_{low}")
    # camel → snake-ish
    parts = re.findall(r"[A-Z]?[a-z]+|[0-9]+", base)
    if len(parts) >= 2:
        add("_".join(p.lower() for p in parts))
        add(".".join(p.lower() for p in parts))
        add("".join(p.lower() for p in parts))
    return out[:limit]


def build_osint_dorks(username: str) -> list[dict[str, str]]:
    """Analyst-ready dork links (open in browser) for deep manual / parallel hunt."""
    u = normalize_handle(username)
    if not u:
        return []
    q = u
    quoted = f'"{u}"'
    dorks = [
        ("duckduckgo", quoted, f"https://duckduckgo.com/?q={quote_plus(quoted)}"),
        ("google", quoted, f"https://www.google.com/search?q={quote_plus(quoted)}"),
        ("bing", quoted, f"https://www.bing.com/search?q={quote_plus(quoted)}"),
        (
            "google_filetype",
            f'{quoted} (filetype:pdf OR filetype:xlsx OR filetype:csv OR filetype:txt)',
            f"https://www.google.com/search?q={quote_plus(quoted + ' (filetype:pdf OR filetype:xlsx OR filetype:csv OR filetype:txt)')}",
        ),
        (
            "github_code",
            f"{quoted} language:ANY",
            f"https://github.com/search?q={quote_plus(quoted)}&type=code",
        ),
        (
            "github_users",
            u,
            f"https://github.com/{quote(u)}",
        ),
        (
            "gitlab",
            quoted,
            f"https://gitlab.com/search?search={quote_plus(u)}",
        ),
        (
            "reddit",
            quoted,
            f"https://www.reddit.com/search/?q={quote_plus(quoted)}",
        ),
        (
            "stackoverflow",
            quoted,
            f"https://stackoverflow.com/search?q={quote_plus(quoted)}",
        ),
        (
            "pastebin",
            quoted,
            f"https://pastebin.com/search?q={quote_plus(u)}",
        ),
        (
            "telegram_web",
            f"site:t.me {u}",
            f"https://duckduckgo.com/?q={quote_plus('site:t.me ' + u)}",
        ),
        (
            "twitter_x",
            f"@{u}",
            f"https://duckduckgo.com/?q={quote_plus('site:x.com OR site:twitter.com ' + u)}",
        ),
        (
            "linkedin",
            quoted,
            f"https://www.google.com/search?q={quote_plus('site:linkedin.com/in ' + quoted)}",
        ),
        (
            "instagram",
            f"site:instagram.com {u}",
            f"https://www.google.com/search?q={quote_plus('site:instagram.com/' + u)}",
        ),
        (
            "tiktok",
            f"site:tiktok.com @{u}",
            f"https://www.google.com/search?q={quote_plus('site:tiktok.com/@' + u)}",
        ),
        (
            "keybase",
            u,
            f"https://keybase.io/{quote(u)}",
        ),
        (
            "aboutme",
            u,
            f"https://about.me/{quote(u)}",
        ),
        (
            "hackerone",
            quoted,
            f"https://hackerone.com/{quote(u)}",
        ),
        (
            "wayback",
            u,
            f"https://web.archive.org/web/*/{quote(u)}*",
        ),
        (
            "intelx",
            u,
            f"https://intelx.io/?s={quote_plus(u)}",
        ),
        (
            "hudsonrock",
            u,
            f"https://cavalier.hudsonrock.com/api/json/v2/osint-tools/search-by-login?login={quote_plus(u)}",
        ),
        # Breach / leak surface (username-keyed)
        (
            "dehashed",
            u,
            f"https://www.dehashed.com/search?query={quote_plus(u)}",
        ),
        (
            "snusbase",
            u,
            f"https://snusbase.com/search/{quote_plus(u)}",
        ),
        (
            "breachdirectory",
            u,
            f"https://breachdirectory.org/?query={quote_plus(u)}",
        ),
        (
            "leakcheck",
            u,
            f"https://leakcheck.io/dashboard?query={quote_plus(u)}",
        ),
        (
            "ghostproject",
            u,
            f"https://ghostproject.fr/?q={quote_plus(u)}",
        ),
    ]
    return [{"engine": e, "query": qy, "url": url} for e, qy, url in dorks]


def build_email_breach_dorks(emails: list[str] | None) -> list[dict[str, str]]:
    """Breach / HIBP-class dork links for known emails (open in browser)."""
    out: list[dict[str, str]] = []
    for em in dict.fromkeys((e or "").strip().lower() for e in (emails or [])):
        if not em or "@" not in em:
            continue
        qe = quote_plus(em)
        for engine, url in (
            ("haveibeenpwned", f"https://haveibeenpwned.com/account/{qe}"),
            ("dehashed", f"https://www.dehashed.com/search?query={qe}"),
            ("intelx", f"https://intelx.io/?s={qe}"),
            ("hudsonrock", f"https://cavalier.hudsonrock.com/api/json/v2/osint-tools/search-by-email?email={qe}"),
            ("leakcheck", f"https://leakcheck.io/dashboard?query={qe}"),
            ("hunter_io", f"https://hunter.io/email-verifier/{qe}"),
            ("epieos", f"https://epieos.com/?q={qe}"),
            ("google_leak", f"https://www.google.com/search?q={quote_plus(chr(34) + em + chr(34) + ' (leak OR dump OR password OR database)')}"),
        ):
            out.append({"engine": engine, "query": em, "url": url})
    return out


def build_domain_dorks(urls_or_bio: list[str] | None) -> list[dict[str, str]]:
    """Domain / WHOIS / cert dork links extracted from bio URLs or blog fields."""
    domains: list[str] = []
    dom_re = re.compile(r"https?://([A-Za-z0-9.\-]+\.[A-Za-z]{2,})", re.I)
    for blob in urls_or_bio or []:
        for m in dom_re.finditer(str(blob or "")):
            d = m.group(1).lower().lstrip("www.")
            if d not in domains:
                domains.append(d)
    out: list[dict[str, str]] = []
    for d in domains[:5]:
        qd = quote_plus(d)
        for engine, url in (
            ("whois", f"https://who.is/whois/{qd}"),
            ("crtsh", f"https://crt.sh/?q={qd}"),
            ("dnsdumpster", f"https://dnsdumpster.com/?q={qd}"),
            ("securitytrails", f"https://securitytrails.com/domain/{qd}/dns"),
            ("wayback_domain", f"https://web.archive.org/web/*/{qd}/*"),
            ("google_site", f"https://www.google.com/search?q={quote_plus('site:' + d)}"),
        ):
            out.append({"engine": engine, "query": d, "url": url})
    return out


def build_reverse_image_dorks(image_ref: str | None) -> list[dict[str, str]]:
    """Reverse-image engines for a profile/story photo (URL or upload page)."""
    if not image_ref:
        return []
    is_url = str(image_ref).lower().startswith(("http://", "https://"))
    if is_url:
        q = quote_plus(image_ref)
        engines = [
            ("google_lens", f"https://lens.google.com/uploadbyurl?url={q}"),
            ("yandex", f"https://yandex.com/images/search?rpt=imageview&url={q}"),
            ("bing", f"https://www.bing.com/images/search?view=detailv2&iss=sbi&q=imgurl:{q}"),
            ("tineye", f"https://tineye.com/search?url={q}"),
        ]
    else:
        # Local file — give the upload pages (operator drops the file)
        engines = [
            ("google_lens", "https://lens.google.com/"),
            ("yandex", "https://yandex.com/images/"),
            ("tineye", "https://tineye.com/"),
            ("pimeyes", "https://pimeyes.com/en"),
        ]
    return [{"engine": e, "query": str(image_ref), "url": u} for e, u in engines]


async def _http_get(url: str, *, timeout: float = 12.0) -> tuple[int, str]:
    import urllib.request
    import urllib.error

    def _do() -> tuple[int, str]:
        req = urllib.request.Request(url, headers={"User-Agent": _UA, "Accept": "*/*"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                return int(resp.status), resp.read().decode("utf-8", errors="ignore")
        except urllib.error.HTTPError as e:
            body = ""
            try:
                body = e.read().decode("utf-8", errors="ignore")
            except Exception:
                pass
            return int(e.code), body
        except Exception as e:
            return 0, f"{type(e).__name__}: {e}"

    return await asyncio.to_thread(_do)


async def run_web_mentions(username: str, *, limit: int = 20) -> list[dict]:
    """Scrape DDG/Bing HTML for public pages mentioning the handle."""
    u = normalize_handle(username)
    if not u:
        return []
    queries = [
        f'"{u}"',
        f'"{u}" (telegram OR github OR discord OR email OR @)',
        f"site:pastebin.com OR site:ghostbin.com OR site:rentry.co {u}",
    ]
    engines = []
    for q in queries:
        engines.append(f"https://html.duckduckgo.com/html/?q={quote_plus(q)}")
        engines.append(f"https://lite.duckduckgo.com/lite/?q={quote_plus(q)}")
        engines.append(f"https://www.bing.com/search?q={quote_plus(q)}")

    hits: list[dict] = []
    seen: set[str] = set()
    ulow = u.lower()
    for url in engines:
        code, html = await _http_get(url, timeout=10)
        if code not in (200, 202) or not html:
            continue
        for m in _HREF_RE.finditer(html):
            href = m.group(1)
            if "duckduckgo." in href or "bing.com" in href or "google." in href:
                continue
            if "uddg=" in href:
                # DDG redirect wrapper
                from urllib.parse import parse_qs, urlparse

                qs = parse_qs(urlparse(href).query)
                real = (qs.get("uddg") or [None])[0]
                if real:
                    href = real
            if ulow not in href.lower() and ulow not in html[max(0, m.start() - 80) : m.end() + 80].lower():
                # still keep if surrounding snippet has username
                snip = html[max(0, m.start() - 120) : m.end() + 120]
                if ulow not in snip.lower():
                    continue
            if href in seen:
                continue
            seen.add(href)
            hits.append(
                {
                    "site": "web_mention",
                    "url": href[:300],
                    "tool": "web_search",
                    "query": url.split("q=", 1)[-1][:80],
                }
            )
            if len(hits) >= limit:
                return hits
        await asyncio.sleep(0.2)
    return hits


async def run_wayback_cdx(username: str, *, limit: int = 15) -> list[dict]:
    """Wayback CDX: historical URLs that embed the username."""
    u = normalize_handle(username)
    if not u:
        return []
    # Broad host wildcards mentioning the handle in path
    api = (
        "https://web.archive.org/cdx/search/cdx"
        f"?url=*.{quote(u)}.*"
        f"&matchType=domain&output=json&fl=original,timestamp,statuscode"
        f"&filter=statuscode:200&limit={limit}"
    )
    # Also path contains
    api2 = (
        "https://web.archive.org/cdx/search/cdx"
        f"?url=*{quote(u)}*&output=json&fl=original,timestamp,statuscode"
        f"&filter=statuscode:200&limit={limit}&collapse=urlkey"
    )
    out: list[dict] = []
    seen: set[str] = set()
    for api_url in (api2, api):
        code, body = await _http_get(api_url, timeout=15)
        if code != 200 or not body or body.lstrip().startswith("<"):
            continue
        try:
            data = json.loads(body)
        except Exception:
            continue
        if not isinstance(data, list) or len(data) < 2:
            continue
        for row in data[1:]:
            if not isinstance(row, (list, tuple)) or len(row) < 1:
                continue
            original = str(row[0])
            ts = str(row[1]) if len(row) > 1 else ""
            if original in seen:
                continue
            seen.add(original)
            wb = f"https://web.archive.org/web/{ts}/{original}" if ts else original
            out.append(
                {
                    "site": "wayback",
                    "url": wb,
                    "original": original,
                    "timestamp": ts,
                    "tool": "wayback",
                }
            )
            if len(out) >= limit:
                return out
        await asyncio.sleep(0.3)
    return out


async def run_github_user_probe(username: str) -> list[dict]:
    """Public GitHub user API — strong lead when 200."""
    u = normalize_handle(username)
    if not u:
        return []
    code, body = await _http_get(
        f"https://api.github.com/users/{quote(u)}",
        timeout=10,
    )
    if code != 200:
        return []
    try:
        data = json.loads(body)
    except Exception:
        return [
            {
                "site": "GitHub",
                "url": f"https://github.com/{u}",
                "tool": "github_api",
            }
        ]
    found = [
        {
            "site": "GitHub",
            "url": data.get("html_url") or f"https://github.com/{u}",
            "tool": "github_api",
            "extra": {
                "name": data.get("name"),
                "bio": data.get("bio"),
                "blog": data.get("blog"),
                "email": data.get("email"),
                "twitter": data.get("twitter_username"),
                "company": data.get("company"),
                "location": data.get("location"),
                "public_repos": data.get("public_repos"),
                "followers": data.get("followers"),
            },
        }
    ]
    return found


async def run_gravatar(emails: list[str] | None) -> list[dict]:
    """Gravatar: MD5(email) → avatar (200 with real image ≈ registered)."""
    out = []
    for em in emails or []:
        e = (em or "").strip().lower()
        if not e or "@" not in e:
            continue
        digest = hashlib.md5(e.encode("utf-8")).hexdigest()
        url = f"https://www.gravatar.com/avatar/{digest}?d=404"
        code, _ = await _http_get(url, timeout=8)
        if code == 200:
            out.append(
                {
                    "site": "Gravatar",
                    "url": f"https://www.gravatar.com/{digest}",
                    "avatar": url,
                    "email": e,
                    "tool": "gravatar",
                }
            )
        await asyncio.sleep(0.05)
    return out


async def run_profile_probes(username: str, *, limit: int = 18) -> list[dict]:
    """Best-effort GET on common profile URL templates."""
    u = normalize_handle(username)
    if not u:
        return []
    templates = [
        ("GitHub", f"https://github.com/{u}"),
        ("GitLab", f"https://gitlab.com/{u}"),
        ("Bitbucket", f"https://bitbucket.org/{u}/"),
        ("Reddit", f"https://www.reddit.com/user/{u}"),
        ("HackerNews", f"https://news.ycombinator.com/user?id={u}"),
        ("Keybase", f"https://keybase.io/{u}"),
        ("About.me", f"https://about.me/{u}"),
        ("Dev.to", f"https://dev.to/{u}"),
        ("Medium", f"https://medium.com/@{u}"),
        ("Pinterest", f"https://www.pinterest.com/{u}/"),
        ("Steam", f"https://steamcommunity.com/id/{u}"),
        ("Twitch", f"https://www.twitch.tv/{u}"),
        ("Linktree", f"https://linktr.ee/{u}"),
        ("Telegram", f"https://t.me/{u}"),
        ("HackerOne", f"https://hackerone.com/{u}"),
        ("Bugcrowd", f"https://bugcrowd.com/{u}"),
        ("DockerHub", f"https://hub.docker.com/u/{u}"),
        ("PyPI", f"https://pypi.org/user/{u}/"),
    ]
    found = []
    for site, url in templates[:limit]:
        code, body = await _http_get(url, timeout=8)
        # Heuristic: 200 and not an obvious soft-404 page
        if code != 200:
            continue
        blow = (body or "").lower()
        if any(
            x in blow
            for x in (
                "page not found",
                "404 not found",
                "couldn't find that",
                "user not found",
                "this account doesn’t exist",
                "this account doesn't exist",
                "sorry, this page isn't available",
            )
        ):
            continue
        found.append({"site": site, "url": url, "tool": "profile_probe", "http": code})
        await asyncio.sleep(0.08)
    return found


async def run_advanced_footprint(
    username: str,
    *,
    emails: list[str] | None = None,
    include_web: bool = True,
    include_wayback: bool = True,
    include_probes: bool = True,
) -> dict[str, Any]:
    """Run the advanced OSINT suite; return structured block for pivot report."""
    scraped_at = datetime.utcnow().isoformat() + "Z"
    u = normalize_handle(username)
    variants = generate_username_variants(u)
    dorks = build_osint_dorks(u)

    web_hits: list[dict] = []
    wayback: list[dict] = []
    github: list[dict] = []
    gravatar: list[dict] = []
    probes: list[dict] = []

    tasks = [run_github_user_probe(u)]
    labels = ["github"]
    if emails:
        tasks.append(run_gravatar(emails))
        labels.append("gravatar")
    if include_web:
        tasks.append(run_web_mentions(u))
        labels.append("web")
    if include_wayback:
        tasks.append(run_wayback_cdx(u))
        labels.append("wayback")
    if include_probes:
        tasks.append(run_profile_probes(u))
        labels.append("probes")

    parts = await asyncio.gather(*tasks, return_exceptions=True)
    by = {}
    for lab, part in zip(labels, parts):
        if isinstance(part, Exception):
            by[lab] = []
            by[f"{lab}_error"] = f"{type(part).__name__}: {part}"
        else:
            by[lab] = part or []

    github = by.get("github") or []
    gravatar = by.get("gravatar") or []
    web_hits = by.get("web") or []
    wayback = by.get("wayback") or []
    probes = by.get("probes") or []

    # Harvest emails exposed by GitHub public profile
    extra_emails: list[str] = []
    for g in github:
        em = ((g.get("extra") or {}).get("email") or "") if isinstance(g, dict) else ""
        if em and "@" in em:
            extra_emails.append(em.strip().lower())
        blog = ((g.get("extra") or {}).get("blog") or "") if isinstance(g, dict) else ""
        for m in _EMAIL_RE.findall(str(blog)):
            extra_emails.append(m.lower())

    found = []
    for bucket in (github, probes, gravatar, web_hits, wayback):
        for f in bucket:
            found.append(f)

    # Breach dorks for any email we know about (explicit + discovered)
    all_emails = list(dict.fromkeys((emails or []) + extra_emails))
    breach_dorks = build_email_breach_dorks(all_emails)

    # Domain / WHOIS dorks from GitHub blog + bio URLs discovered
    bio_urls: list[str] = []
    for g in github:
        ex = g.get("extra") or {}
        for k in ("blog", "twitter", "company"):
            if ex.get(k):
                bio_urls.append(str(ex[k]))
    domain_dorks = build_domain_dorks(bio_urls)

    # Merge extended dorks into the main dork set so the report surfaces them
    dorks = dorks + breach_dorks + domain_dorks

    # Dorks as non-claim leads (tool=dork) — useful in report / HTML
    dork_leads = [
        {"site": f"dork:{d['engine']}", "url": d["url"], "tool": "dork", "query": d["query"]}
        for d in dorks[:20]
    ]

    return {
        "username": u,
        "ok": True,
        "tool": "advanced",
        "scraped_at": scraped_at,
        "variants": variants,
        "dorks": dorks,
        "breach_dorks": breach_dorks,
        "domain_dorks": domain_dorks,
        "github": github,
        "gravatar": gravatar,
        "web_hits": web_hits,
        "wayback": wayback,
        "profile_probes": probes,
        "emails_found": list(dict.fromkeys(extra_emails)),
        "found": found,  # verified-ish hits (not raw dorks)
        "found_count": len(found),
        "dork_leads": dork_leads,
        "errors": {k: v for k, v in by.items() if k.endswith("_error")},
    }
