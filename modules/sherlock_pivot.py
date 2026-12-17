"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Unified cross-platform pivot: Sherlock + Maigret + Holehe
+ advanced OSINT footprint (dorks, web, wayback, GitHub, Gravatar, probes).
"""
from __future__ import annotations

import asyncio
import csv
import json
import os
import re
import shutil
import sys
import tempfile
from datetime import datetime
from pathlib import Path

from rich.progress import Progress, SpinnerColumn, TextColumn, BarColumn, TaskProgressColumn
from rich.table import Table
from rich import box

import i18n
import ui

_FOUND_RE = re.compile(r"^\[\+\]\s+(.+?):\s+(https?://\S+)\s*$")
_HOLEHE_USED_RE = re.compile(r"^\[\+\]\s+(\S+)\s*$")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")

# Domains used when guessing emails from a Telegram @
_GUESS_EMAIL_DOMAINS = ("gmail.com", "proton.me", "yahoo.com")


def _find_tool(*names: str) -> str | None:
    """Locate a CLI tool (venv first, then PATH / ~/.local / system)."""
    root = Path(__file__).resolve().parents[1]
    candidates: list[Path] = []
    exe_dir = Path(sys.executable).resolve().parent
    for name in names:
        candidates.append(exe_dir / name)
        candidates.append(root / "venv" / "bin" / name)
        path = shutil.which(name)
        if path:
            candidates.append(Path(path))
        home = Path.home()
        candidates.extend(
            [
                home / ".local" / "bin" / name,
                home / ".pyenv" / "shims" / name,
                Path("/usr/bin") / name,
                Path("/usr/local/bin") / name,
            ]
        )
    seen: set[str] = set()
    for c in candidates:
        key = str(c)
        if key in seen:
            continue
        seen.add(key)
        if c.exists() and os.access(c, os.X_OK):
            return str(c)
    return None


def find_sherlock() -> str | None:
    return _find_tool("sherlock", "sherlock-project")


def find_maigret() -> str | None:
    return _find_tool("maigret")


def find_holehe() -> str | None:
    return _find_tool("holehe")


def tools_status() -> dict[str, str | None]:
    return {
        "sherlock": find_sherlock(),
        "maigret": find_maigret(),
        "holehe": find_holehe(),
        "advanced": "builtin",  # modules.pivot_advanced — always available
    }


def parse_sherlock_output(text: str) -> list[dict]:
    found = []
    for line in (text or "").splitlines():
        m = _FOUND_RE.match(line.strip())
        if not m:
            continue
        found.append({"site": m.group(1).strip(), "url": m.group(2).strip()})
    return found


async def run_sherlock(
    username: str,
    *,
    timeout: int = 60,
    nsfw: bool = False,
    extra_args: list[str] | None = None,
    binary: str | None = None,
) -> dict:
    """Run Sherlock for one username; return structured result."""
    binary = binary or find_sherlock()
    scraped_at = datetime.utcnow().isoformat() + "Z"
    if not binary:
        return {
            "username": username,
            "ok": False,
            "error": "sherlock_not_found",
            "found": [],
            "found_count": 0,
            "scraped_at": scraped_at,
        }

    cmd = [
        binary,
        username,
        "--print-found",
        "--no-color",
        "--timeout",
        str(timeout),
    ]
    if nsfw:
        cmd.append("--nsfw")
    if extra_args:
        cmd.extend(extra_args)

    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        # Cap wall time: sites × timeout can be huge; soft limit
        try:
            out_b, _ = await asyncio.wait_for(proc.communicate(), timeout=max(120, timeout * 3))
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            return {
                "username": username,
                "ok": False,
                "error": "timeout",
                "found": [],
                "found_count": 0,
                "scraped_at": scraped_at,
                "cmd": cmd,
            }
        text = (out_b or b"").decode("utf-8", errors="replace")
        found = parse_sherlock_output(text)
        return {
            "username": username,
            "ok": True,
            "error": None,
            "found": found,
            "found_count": len(found),
            "sites": [f["site"] for f in found],
            "urls": [f["url"] for f in found],
            "scraped_at": scraped_at,
            "raw_tail": "\n".join(text.splitlines()[-30:]),
            "cmd": cmd,
            "returncode": proc.returncode,
        }
    except FileNotFoundError:
        return {
            "username": username,
            "ok": False,
            "error": "sherlock_not_found",
            "found": [],
            "found_count": 0,
            "scraped_at": scraped_at,
        }
    except Exception as e:
        return {
            "username": username,
            "ok": False,
            "error": f"{type(e).__name__}: {e}",
            "found": [],
            "found_count": 0,
            "scraped_at": scraped_at,
        }


async def run_sherlock_batch(
    usernames: list[str],
    *,
    concurrency: int = 1,
    delay: float = 1.0,
    timeout: int = 60,
    nsfw: bool = False,
) -> list[dict]:
    """Batch Sherlock with semaphore + delay (rate-limit friendly)."""
    binary = find_sherlock()
    if not binary:
        ui.err(i18n.t("pivot_sherlock_missing"))
        return [
            {
                "username": u,
                "ok": False,
                "error": "sherlock_not_found",
                "found": [],
                "found_count": 0,
            }
            for u in usernames
        ]

    sem = asyncio.Semaphore(max(1, concurrency))
    results: list[dict] = []
    lock = asyncio.Lock()

    async def one(u: str, task_id):
        async with sem:
            res = await run_sherlock(u, timeout=timeout, nsfw=nsfw, binary=binary)
            async with lock:
                results.append(res)
                progress.update(task_id, advance=1, description=f"@{u} → {res.get('found_count', 0)}")
            if delay > 0:
                await asyncio.sleep(delay)
            return res

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        console=ui.console,
    ) as progress:
        task_id = progress.add_task("Sherlock", total=len(usernames))
        await asyncio.gather(*(one(u, task_id) for u in usernames))

    # preserve input order
    by_u = {r["username"].lower(): r for r in results}
    return [by_u.get(u.lower()) or {"username": u, "ok": False, "error": "missing", "found": [], "found_count": 0} for u in usernames]


def parse_maigret_simple_json(data: dict) -> list[dict]:
    """Parse Maigret ``-J simple`` report into [{site, url}]."""
    found: list[dict] = []
    if not isinstance(data, dict):
        return found
    for site_name, payload in data.items():
        if not isinstance(payload, dict):
            continue
        status = payload.get("status") or {}
        st = str(status.get("status") or "").lower()
        url = (
            status.get("url")
            or payload.get("url_user")
            or payload.get("url")
        )
        if st and st not in ("claimed", "found", "exists"):
            # still accept if URL present and http_status 200
            if int(payload.get("http_status") or 0) != 200 or not url:
                continue
        if not url:
            continue
        found.append({"site": str(site_name), "url": str(url), "tool": "maigret"})
    return found


def parse_maigret_stdout(text: str) -> list[dict]:
    """Fallback: parse ``[+] Site: url`` lines from Maigret stdout."""
    found = []
    for line in (text or "").splitlines():
        m = _FOUND_RE.match(line.strip())
        if not m:
            # Maigret sometimes prints "[+] SiteName: url" without space quirks
            if line.strip().startswith("[+]") and "http" in line:
                parts = line.strip()[3:].strip().split(":", 1)
                if len(parts) == 2 and "http" in parts[1]:
                    found.append(
                        {
                            "site": parts[0].strip(),
                            "url": parts[1].strip().split()[0],
                            "tool": "maigret",
                        }
                    )
            continue
        found.append({"site": m.group(1).strip(), "url": m.group(2).strip(), "tool": "maigret"})
    return found


def _harvest_emails(*blobs: str | dict | list | None) -> list[str]:
    """Collect unique emails from text/JSON structures (Maigret dumps)."""
    out: list[str] = []
    seen: set[str] = set()

    def _add(em: str) -> None:
        e = (em or "").strip().lower()
        if not e or "@" not in e or e in seen:
            return
        if e.endswith((".png", ".jpg", ".jpeg", ".gif", ".webp")):
            return
        if "example.com" in e or e.startswith("user@"):
            return
        seen.add(e)
        out.append(e)

    def _walk(obj) -> None:
        if obj is None:
            return
        if isinstance(obj, str):
            for em in _EMAIL_RE.findall(obj):
                _add(em)
            return
        if isinstance(obj, dict):
            for k, v in obj.items():
                kl = str(k).lower()
                if kl in {"email", "emails", "mail", "e-mail"} and isinstance(v, str):
                    _add(v)
                _walk(v)
            return
        if isinstance(obj, (list, tuple)):
            for x in obj:
                _walk(x)

    for b in blobs:
        _walk(b)
    return out


def maigret_full_enabled() -> bool:
    """Deep Maigret (-a + extract + recursion). Default ON; PUNKGRAM_MAIGRET_FULL=0 to lighten."""
    env = os.environ.get("PUNKGRAM_MAIGRET_FULL", "").strip().lower()
    if env in {"0", "false", "no", "off"}:
        return False
    if env in {"1", "true", "yes", "on"}:
        return True
    return True


async def run_maigret(
    username: str,
    *,
    timeout: int = 30,
    top_sites: int = 50,
    full: bool | None = None,
    binary: str | None = None,
) -> dict:
    """Run Maigret for one username.

    ``full=True`` (default): all sites ``-a`` with page extracting + recursion
    to maximise email / nested-ID extraction. Light mode uses ``--top-sites``.
    """
    binary = binary or find_maigret()
    scraped_at = datetime.utcnow().isoformat() + "Z"
    if full is None:
        full = maigret_full_enabled()
    if not binary:
        return {
            "username": username,
            "ok": False,
            "error": "maigret_not_found",
            "found": [],
            "found_count": 0,
            "emails": [],
            "scraped_at": scraped_at,
            "tool": "maigret",
            "full": full,
        }

    with tempfile.TemporaryDirectory(prefix="pg_maigret_") as td:
        cmd = [
            binary,
            username,
            "--timeout",
            str(max(8, timeout)),
            "-J",
            "simple",
            "--folderoutput",
            td,
            "--no-color",
            "--no-progressbar",
        ]
        if full:
            cmd.append("-a")
        else:
            cmd.extend(["--top-sites", str(max(5, top_sites)), "--no-recursion"])

        wall = max(900, timeout * 25) if full else max(180, timeout * 4)

        try:
            proc = await asyncio.create_subprocess_exec(
                *cmd,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.STDOUT,
            )
            try:
                out_b, _ = await asyncio.wait_for(proc.communicate(), timeout=wall)
            except asyncio.TimeoutError:
                proc.kill()
                await proc.communicate()
                return {
                    "username": username,
                    "ok": False,
                    "error": "timeout",
                    "found": [],
                    "found_count": 0,
                    "emails": [],
                    "scraped_at": scraped_at,
                    "tool": "maigret",
                    "full": full,
                    "cmd": cmd,
                }
            text = (out_b or b"").decode("utf-8", errors="replace")
            found: list[dict] = []
            emails: list[str] = []
            for jp in Path(td).glob("report_*.json"):
                try:
                    blob = jp.read_text(encoding="utf-8")
                    data = json.loads(blob)
                    if isinstance(data, dict):
                        found.extend(parse_maigret_simple_json(data))
                    emails.extend(_harvest_emails(data, blob))
                except Exception:
                    pass
            emails.extend(_harvest_emails(text))
            emails = list(dict.fromkeys(emails))
            if not found:
                found = parse_maigret_stdout(text)
            seen: set[str] = set()
            uniq = []
            for f in found:
                u = str(f.get("url") or "")
                if u in seen:
                    continue
                seen.add(u)
                uniq.append(f)
            return {
                "username": username,
                "ok": True,
                "error": None,
                "found": uniq,
                "found_count": len(uniq),
                "sites": [f["site"] for f in uniq],
                "urls": [f["url"] for f in uniq],
                "emails": emails,
                "scraped_at": scraped_at,
                "tool": "maigret",
                "full": full,
                "returncode": proc.returncode,
                "cmd": cmd,
            }
        except FileNotFoundError:
            return {
                "username": username,
                "ok": False,
                "error": "maigret_not_found",
                "found": [],
                "found_count": 0,
                "emails": [],
                "scraped_at": scraped_at,
                "tool": "maigret",
                "full": full,
            }
        except Exception as e:
            return {
                "username": username,
                "ok": False,
                "error": f"{type(e).__name__}: {e}",
                "found": [],
                "found_count": 0,
                "emails": [],
                "scraped_at": scraped_at,
                "tool": "maigret",
                "full": full,
            }



def parse_holehe_output(text: str) -> list[dict]:
    """Parse holehe stdout for ``[+] site`` used accounts."""
    found = []
    for line in (text or "").splitlines():
        s = line.strip()
        m = _HOLEHE_USED_RE.match(s)
        if not m:
            continue
        site = m.group(1).strip()
        if site.lower() in {"email", "email used,", "email used"}:
            continue
        if "websites checked" in site.lower():
            continue
        found.append({"site": site, "url": f"email-used:{site}", "tool": "holehe"})
    return found


async def run_holehe(
    email: str,
    *,
    timeout: int = 10,
    binary: str | None = None,
) -> dict:
    """Run Holehe for one email — sites where the address is registered."""
    binary = binary or find_holehe()
    scraped_at = datetime.utcnow().isoformat() + "Z"
    email = (email or "").strip().lower()
    if not binary:
        return {
            "email": email,
            "ok": False,
            "error": "holehe_not_found",
            "found": [],
            "found_count": 0,
            "scraped_at": scraped_at,
            "tool": "holehe",
        }
    if not email or "@" not in email:
        return {
            "email": email,
            "ok": False,
            "error": "invalid_email",
            "found": [],
            "found_count": 0,
            "scraped_at": scraped_at,
            "tool": "holehe",
        }

    cmd = [
        binary,
        email,
        "--only-used",
        "--no-color",
        "--no-clear",
        "-NP",
        "-T",
        str(timeout),
    ]
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            out_b, _ = await asyncio.wait_for(proc.communicate(), timeout=max(120, timeout * 15))
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            return {
                "email": email,
                "ok": False,
                "error": "timeout",
                "found": [],
                "found_count": 0,
                "scraped_at": scraped_at,
                "tool": "holehe",
                "cmd": cmd,
            }
        text = (out_b or b"").decode("utf-8", errors="replace")
        found = parse_holehe_output(text)
        return {
            "email": email,
            "ok": True,
            "error": None,
            "found": found,
            "found_count": len(found),
            "sites": [f["site"] for f in found],
            "urls": [f["url"] for f in found],
            "scraped_at": scraped_at,
            "tool": "holehe",
            "returncode": proc.returncode,
            "cmd": cmd,
        }
    except FileNotFoundError:
        return {
            "email": email,
            "ok": False,
            "error": "holehe_not_found",
            "found": [],
            "found_count": 0,
            "scraped_at": scraped_at,
            "tool": "holehe",
        }
    except Exception as e:
        return {
            "email": email,
            "ok": False,
            "error": f"{type(e).__name__}: {e}",
            "found": [],
            "found_count": 0,
            "scraped_at": scraped_at,
            "tool": "holehe",
        }


def guess_emails_from_username(username: str, domains: tuple[str, ...] | None = None) -> list[str]:
    u = re.sub(r"[^A-Za-z0-9._+\-]", "", (username or "").strip().lstrip("@"))
    if not u or len(u) < 3:
        return []
    domains = domains or _GUESS_EMAIL_DOMAINS
    return [f"{u}@{d}" for d in domains]


def _merge_found(*groups: list[dict]) -> list[dict]:
    seen: set[str] = set()
    out: list[dict] = []
    for group in groups:
        for f in group or []:
            key = f"{f.get('tool')}|{f.get('site')}|{f.get('url')}"
            if key in seen:
                continue
            seen.add(key)
            out.append(f)
    return out


async def run_unified_one(
    username: str,
    *,
    emails: list[str] | None = None,
    guess_emails: bool = True,
    timeout: int = 45,
    nsfw: bool = False,
    maigret_top: int = 50,
    maigret_full: bool | None = None,
    holehe_timeout: int = 10,
    tools: list[str] | None = None,
) -> dict:
    """Sherlock + Maigret + Holehe + advanced web/OSINT footprint."""
    tools = [
        t.lower()
        for t in (tools or ["sherlock", "maigret", "holehe", "advanced"])
    ]
    scraped_at = datetime.utcnow().isoformat() + "Z"
    status = tools_status()
    tool_results: dict = {}
    errors: list[str] = []
    if maigret_full is None:
        maigret_full = maigret_full_enabled()

    coros = []
    labels = []
    if "sherlock" in tools:
        if status["sherlock"]:
            coros.append(run_sherlock(username, timeout=timeout, nsfw=nsfw, binary=status["sherlock"]))
            labels.append("sherlock")
        else:
            errors.append("sherlock_not_found")
            tool_results["sherlock"] = {"ok": False, "error": "sherlock_not_found", "found": []}
    if "maigret" in tools:
        if status["maigret"]:
            coros.append(
                run_maigret(
                    username,
                    timeout=timeout if maigret_full else min(timeout, 30),
                    top_sites=maigret_top,
                    full=maigret_full,
                    binary=status["maigret"],
                )
            )
            labels.append("maigret")
        else:
            errors.append("maigret_not_found")
            tool_results["maigret"] = {"ok": False, "error": "maigret_not_found", "found": []}

    if coros:
        parts = await asyncio.gather(*coros, return_exceptions=True)
        for lab, part in zip(labels, parts):
            if isinstance(part, Exception):
                tool_results[lab] = {
                    "ok": False,
                    "error": f"{type(part).__name__}: {part}",
                    "found": [],
                }
                errors.append(f"{lab}:{type(part).__name__}")
            else:
                tool_results[lab] = part

    # Tag sherlock hits
    sh_found = []
    for f in (tool_results.get("sherlock") or {}).get("found") or []:
        sh_found.append({**f, "tool": "sherlock"})
    mg_found = list((tool_results.get("maigret") or {}).get("found") or [])

    # Emails: Maigret-extracted first → explicit → guessed from @
    maigret_emails = list((tool_results.get("maigret") or {}).get("emails") or [])
    email_set: list[str] = []
    for e in maigret_emails:
        e = (e or "").strip().lower()
        if e and "@" in e and e not in email_set:
            email_set.append(e)
    for e in emails or []:
        e = (e or "").strip().lower()
        if e and "@" in e and e not in email_set:
            email_set.append(e)
    if guess_emails and "holehe" in tools:
        for e in guess_emails_from_username(username):
            if e not in email_set:
                email_set.append(e)

    # Advanced footprint (uses known emails for Gravatar; may discover more)
    adv_found: list[dict] = []
    if "advanced" in tools:
        try:
            from modules.pivot_advanced import run_advanced_footprint

            adv = await run_advanced_footprint(
                username,
                emails=email_set[:6] or None,
            )
            tool_results["advanced"] = adv
            adv_found = list(adv.get("found") or [])
            for e in adv.get("emails_found") or []:
                if e not in email_set:
                    email_set.insert(0, e)
        except Exception as e:
            errors.append(f"advanced:{type(e).__name__}")
            tool_results["advanced"] = {
                "ok": False,
                "error": f"{type(e).__name__}: {e}",
                "found": [],
            }

    holehe_runs: list[dict] = []
    hl_found: list[dict] = []
    if "holehe" in tools and email_set:
        if not status["holehe"]:
            errors.append("holehe_not_found")
            tool_results["holehe"] = {"ok": False, "error": "holehe_not_found", "found": []}
        else:
            # Prefer Maigret/advanced-extracted emails first; cap Holehe runs
            for em in email_set[:8]:
                hr = await run_holehe(em, timeout=holehe_timeout, binary=status["holehe"])
                holehe_runs.append(hr)
                for f in hr.get("found") or []:
                    hl_found.append({**f, "email": em})
            tool_results["holehe"] = {
                "ok": any(h.get("ok") for h in holehe_runs),
                "runs": holehe_runs,
                "found": hl_found,
                "found_count": len(hl_found),
                "emails": email_set[:8],
            }
    elif "holehe" in tools and not email_set:
        tool_results["holehe"] = {
            "ok": True,
            "skipped": True,
            "error": "no_emails",
            "found": [],
            "found_count": 0,
        }

    merged = _merge_found(sh_found, mg_found, adv_found, hl_found)
    any_ok = any(
        (tool_results.get(t) or {}).get("ok")
        for t in ("sherlock", "maigret", "holehe", "advanced")
        if t in tool_results
    )
    adv_block = tool_results.get("advanced") or {}
    return {
        "username": username,
        "ok": bool(any_ok or merged),
        "error": ",".join(errors) if errors and not merged else None,
        "found": merged,
        "found_count": len(merged),
        "sites": [f.get("site") for f in merged],
        "urls": [f.get("url") for f in merged],
        "tools": tool_results,
        "emails_checked": email_set[:8],
        "emails_from_maigret": maigret_emails,
        "emails_from_advanced": list(adv_block.get("emails_found") or []),
        "variants": list(adv_block.get("variants") or []),
        "dorks": list(adv_block.get("dorks") or [])[:20],
        "maigret_full": bool((tool_results.get("maigret") or {}).get("full")),
        "tool_hits": {
            "sherlock": len(sh_found),
            "maigret": len(mg_found),
            "holehe": len(hl_found),
            "advanced": len(adv_found),
        },
        "scraped_at": scraped_at,
    }


async def run_unified_batch(
    usernames: list[str],
    *,
    emails_by_user: dict[str, list[str]] | None = None,
    guess_emails: bool = True,
    concurrency: int = 1,
    delay: float = 1.0,
    timeout: int = 45,
    nsfw: bool = False,
    maigret_top: int = 50,
    maigret_full: bool | None = None,
    tools: list[str] | None = None,
) -> list[dict]:
    """Batch unified pivot (Sherlock + Maigret + Holehe)."""
    status = tools_status()
    if maigret_full is None:
        maigret_full = maigret_full_enabled()
    if not any(status.values()):
        ui.err(i18n.t("pivot_tools_missing"))
        ui.tip(i18n.t("pivot_tools_install"))
        return [
            {
                "username": u,
                "ok": False,
                "error": "no_tools",
                "found": [],
                "found_count": 0,
            }
            for u in usernames
        ]

    present = [k for k, v in status.items() if v]
    ui.tip(i18n.t("pivot_tools_ready", tools=", ".join(present)))
    missing = [k for k, v in status.items() if not v]
    if missing:
        ui.warn(i18n.t("pivot_tools_partial", tools=", ".join(missing)))
    if status.get("maigret"):
        if maigret_full:
            ui.tip(i18n.t("pivot_maigret_full_tip"))
        else:
            ui.tip(i18n.t("pivot_maigret_light_tip"))

    sem = asyncio.Semaphore(max(1, concurrency))
    results: list[dict] = []
    lock = asyncio.Lock()
    emails_by_user = emails_by_user or {}

    async def one(u: str, task_id):
        async with sem:
            res = await run_unified_one(
                u,
                emails=emails_by_user.get(u.lower()) or emails_by_user.get(u),
                guess_emails=guess_emails,
                timeout=timeout,
                nsfw=nsfw,
                maigret_top=maigret_top,
                maigret_full=maigret_full,
                tools=tools,
            )
            async with lock:
                results.append(res)
                th = res.get("tool_hits") or {}
                progress.update(
                    task_id,
                    advance=1,
                    description=(
                        f"@{u} → {res.get('found_count', 0)} "
                        f"(S{th.get('sherlock', 0)}/M{th.get('maigret', 0)}/"
                        f"H{th.get('holehe', 0)}/A{th.get('advanced', 0)})"
                    ),
                )
            if delay > 0:
                await asyncio.sleep(delay)
            return res

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        BarColumn(),
        TaskProgressColumn(),
        console=ui.console,
    ) as progress:
        task_id = progress.add_task("Pivot S+M+H+ADV", total=len(usernames))
        await asyncio.gather(*(one(u, task_id) for u in usernames))

    by_u = {r["username"].lower(): r for r in results}
    return [
        by_u.get(u.lower())
        or {"username": u, "ok": False, "error": "missing", "found": [], "found_count": 0}
        for u in usernames
    ]


def summarise_pivot(results: list[dict]) -> list[dict]:
    """Flatten unified/Sherlock results for CSV / analyst view."""
    rows = []
    for r in results:
        sites = r.get("sites") or [f.get("site") for f in (r.get("found") or [])]
        urls = r.get("urls") or [f.get("url") for f in (r.get("found") or [])]
        th = r.get("tool_hits") or {}
        rows.append(
            {
                "username": r.get("username"),
                "ok": r.get("ok"),
                "error": r.get("error"),
                "platforms_count": len(sites),
                "sherlock": th.get("sherlock", ""),
                "maigret": th.get("maigret", ""),
                "holehe": th.get("holehe", ""),
                "emails_maigret": ", ".join(r.get("emails_from_maigret") or []),
                "emails_advanced": ", ".join(r.get("emails_from_advanced") or []),
                "emails": ", ".join(r.get("emails_checked") or []),
                "variants": ", ".join((r.get("variants") or [])[:8]),
                "advanced": th.get("advanced", ""),
                "platforms": ", ".join(sorted(str(s) for s in sites if s)),
                "urls": " | ".join(str(u) for u in urls if u),
            }
        )
    rows.sort(key=lambda x: (-(x.get("platforms_count") or 0), str(x.get("username") or "")))
    return rows


def export_pivot_csv(summary: list[dict], path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fields = [
        "username",
        "ok",
        "error",
        "platforms_count",
        "sherlock",
        "maigret",
        "holehe",
        "advanced",
        "emails_maigret",
        "emails_advanced",
        "emails",
        "variants",
        "platforms",
        "urls",
    ]
    with path.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        for row in summary:
            w.writerow({k: row.get(k) for k in fields})
    return path


def display_pivot(results: list[dict]) -> None:
    ui.report_begin(i18n.t("rpt_pivot"), subtitle=f"usernames={len(results)}", kind="pivot")
    t = Table(title=i18n.t("tbl_pivot"), box=box.ROUNDED)
    t.add_column(i18n.t("th_username"), style="green")
    t.add_column(i18n.t("th_hits"), justify="right", width=5)
    t.add_column("S", justify="right", width=3)
    t.add_column("M", justify="right", width=3)
    t.add_column("H", justify="right", width=3)
    t.add_column("A", justify="right", width=3)
    t.add_column(i18n.t("th_platforms"), style="cyan")
    t.add_column(i18n.t("th_status"))
    for r in results:
        sites = r.get("sites") or [f.get("site") for f in (r.get("found") or [])]
        th = r.get("tool_hits") or {}
        status = "[green]ok[/green]" if r.get("ok") else f"[red]{r.get('error') or 'fail'}[/red]"
        t.add_row(
            f"@{r.get('username')}",
            str(r.get("found_count") or len(sites) or 0),
            str(th.get("sherlock", 0)),
            str(th.get("maigret", 0)),
            str(th.get("holehe", 0)),
            str(th.get("advanced", 0)),
            ", ".join(str(s) for s in sites[:5]) + ("…" if len(sites) > 5 else ""),
            status,
        )
    ui.console.print(t)
    # Surface Maigret-extracted emails first (highest value)
    any_mg_email = False
    for r in results:
        mg = r.get("emails_from_maigret") or []
        if mg:
            any_mg_email = True
            ui.console.print(
                f"[bold yellow]@{r.get('username')}[/bold yellow] "
                f"Maigret emails: [bold]{', '.join(mg)}[/bold]"
            )
        adv_em = r.get("emails_from_advanced") or []
        if adv_em:
            ui.console.print(
                f"[bold yellow]@{r.get('username')}[/bold yellow] "
                f"Advanced emails: [bold]{', '.join(adv_em)}[/bold]"
            )
    if not any_mg_email:
        ui.tip(i18n.t("pivot_maigret_no_email"))

    # Advanced OSINT: variants + top dorks + sample hits
    for r in results:
        variants = r.get("variants") or []
        dorks = r.get("dorks") or []
        if variants:
            ui.console.print(
                f"[cyan]@{r.get('username')}[/cyan] variants: "
                + ", ".join(f"`{v}`" for v in variants[:10])
                + ("…" if len(variants) > 10 else "")
            )
        if dorks:
            ui.console.print(f"[bold]@{r.get('username')}[/bold] {i18n.t('pivot_dorks_title')}:")
            for d in dorks[:8]:
                ui.console.print(
                    f"  [magenta]•[/magenta] {d.get('engine')}: {d.get('url')}"
                )

    top = sorted(results, key=lambda x: -(x.get("found_count") or 0))[:3]
    for r in top:
        if not r.get("found"):
            continue
        ui.console.print(
            f"[bold]@{r['username']}[/bold] — {r['found_count']} hit "
            f"(emails checked: {', '.join(r.get('emails_checked') or []) or '—'})"
        )
        for f in r["found"][:12]:
            tool = f.get("tool") or "?"
            ui.console.print(
                f"  [green]•[/green] [{tool}] {f.get('site')}: {f.get('url')}"
            )
    ui.report_end()
