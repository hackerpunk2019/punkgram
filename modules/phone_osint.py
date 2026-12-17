"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Phone-number OSINT — authorized lab / threat-intel use only.

Telegram (MTProto):
  • contacts.ResolvePhone      — phone → Telegram user (if privacy allows)
  • contacts.ImportContacts    — add+resolve then remove (deeper match)

External (no paid keys):
  • ignorant CLI               — registration presence on IG/Amazon/… by phone
  • phone dork links           — Google/Truecaller/sync.me/numverify/etc.

A phone number here must be explicitly provided by the operator (known target
number). The tool never harvests numbers the API does not already expose.
"""
from __future__ import annotations

import asyncio
import re
import shutil
from datetime import datetime
from typing import Any
from urllib.parse import quote_plus

import ui

_PHONE_RE = re.compile(r"^\+?\d[\d\s\-()]{5,}$")


def normalize_phone(phone: str) -> str:
    return "+" + re.sub(r"\D", "", (phone or "").strip())


def split_cc(phone: str) -> tuple[str, str]:
    """Best-effort split into (country_code, national) for ignorant."""
    p = re.sub(r"\D", "", (phone or ""))
    # common ccs by length prefix — fall back to +39 (IT lab default heuristic)
    for cc in ("1", "7", "20", "27", "30", "31", "32", "33", "34", "39", "40",
               "41", "44", "49", "90", "91", "7", "380", "381", "385", "386"):
        if p.startswith(cc) and len(p) > len(cc) + 5:
            return cc, p[len(cc):]
    # default: assume first 2 digits are CC
    return p[:2], p[2:]


async def resolve_phone_tg(client, phone: str) -> dict[str, Any]:
    """contacts.ResolvePhone → Telegram user when number privacy allows."""
    from telethon.tl.functions.contacts import ResolvePhoneRequest
    from telethon.tl.types import User

    out: dict[str, Any] = {"phone": phone, "user": None, "error": None}
    digits = re.sub(r"\D", "", phone or "")
    if not digits:
        out["error"] = "empty_phone"
        return out
    try:
        res = await client(ResolvePhoneRequest(phone=digits))
        for u in getattr(res, "users", None) or []:
            if isinstance(u, User):
                out["user"] = {
                    "id": u.id,
                    "username": u.username,
                    "first_name": u.first_name or "",
                    "last_name": u.last_name or "",
                    "is_bot": bool(getattr(u, "bot", False)),
                    "premium": bool(getattr(u, "premium", False)),
                }
                break
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"
    return out


async def import_contact_tg(
    client, phone: str, *, first_name: str = "osint", remove_after: bool = True
) -> dict[str, Any]:
    """contacts.ImportContacts — add number as a contact, resolve, then remove.

    Deeper than ResolvePhone for some numbers. Cleans up the added contact.
    """
    from telethon.tl.functions.contacts import (
        DeleteContactsRequest,
        ImportContactsRequest,
    )
    from telethon.tl.types import InputPhoneContact, User

    out: dict[str, Any] = {"phone": phone, "user": None, "error": None, "imported": False}
    digits = normalize_phone(phone)
    try:
        res = await client(
            ImportContactsRequest(
                contacts=[
                    InputPhoneContact(
                        client_id=0, phone=digits, first_name=first_name, last_name=""
                    )
                ]
            )
        )
        users = getattr(res, "users", None) or []
        for u in users:
            if isinstance(u, User):
                out["imported"] = True
                out["user"] = {
                    "id": u.id,
                    "username": u.username,
                    "first_name": u.first_name or "",
                    "last_name": u.last_name or "",
                    "is_bot": bool(getattr(u, "bot", False)),
                    "premium": bool(getattr(u, "premium", False)),
                }
                if remove_after:
                    try:
                        await client(DeleteContactsRequest(id=[u.id]))
                    except Exception:
                        pass
                break
        if not out["user"]:
            out["error"] = "no_match (number not on Telegram / privacy)"
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"
    return out


def find_ignorant() -> str | None:
    return shutil.which("ignorant")


async def run_ignorant(phone: str, *, timeout: int = 40) -> dict[str, Any]:
    """ignorant CLI — registration presence of a phone on IG/Amazon/…"""
    out: dict[str, Any] = {"phone": phone, "used": [], "raw": None, "error": None}
    binary = find_ignorant()
    if not binary:
        out["error"] = "ignorant_not_found"
        return out
    cc, national = split_cc(phone)
    try:
        proc = await asyncio.create_subprocess_exec(
            binary,
            "--no-color",
            "--no-clear",
            cc,
            national,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.STDOUT,
        )
        try:
            raw_b, _ = await asyncio.wait_for(proc.communicate(), timeout=timeout)
        except asyncio.TimeoutError:
            proc.kill()
            await proc.communicate()
            out["error"] = "timeout"
            return out
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"
        return out
    raw = (raw_b or b"").decode("utf-8", errors="ignore")
    out["raw"] = raw[:4000]
    for line in raw.splitlines():
        s = line.strip()
        if s.startswith("[+]"):
            out["used"].append(s[3:].strip())
    return out


def build_phone_dorks(phone: str) -> list[dict[str, str]]:
    """Analyst-ready phone-OSINT links (open in browser)."""
    p = normalize_phone(phone)
    bare = p.lstrip("+")
    dq = '"'
    quoted = f"{dq}{p}{dq}"
    formats_q = f"{dq}{p}{dq} OR {dq}{bare}{dq}"
    leaked_q = f"{dq}{p}{dq} (leak OR database OR dump OR pastebin)"
    dorks = [
        ("google", f"https://www.google.com/search?q={quote_plus(quoted)}"),
        ("google_formats", f"https://www.google.com/search?q={quote_plus(formats_q)}"),
        ("truecaller", f"https://www.truecaller.com/search/intl/{quote_plus(bare)}"),
        ("sync_me", f"https://sync.me/search/?number={quote_plus(p)}"),
        ("numverify", f"https://numverify.com/?number={quote_plus(bare)}"),
        ("whocalld", f"https://whocalld.com/{quote_plus(p)}"),
        ("whatsapp", f"https://wa.me/{quote_plus(bare)}"),
        ("telegram_tdl", f"https://t.me/+{quote_plus(bare)}"),
        ("hlr_lookup", f"https://www.phonevalidator.com/index.aspx?number={quote_plus(bare)}"),
        ("osint_industries", f"https://osint.industries/search?q={quote_plus(p)}"),
        ("leaked_dork", f"https://www.google.com/search?q={quote_plus(leaked_q)}"),
    ]
    return [{"engine": e, "url": u} for e, u in dorks]


async def gather_phone_osint(
    client,
    phone: str,
    *,
    use_import: bool = True,
    use_ignorant: bool = True,
) -> dict[str, Any]:
    """Full phone bundle: TG resolve + import + ignorant + dorks."""
    phone = normalize_phone(phone)
    scraped_at = datetime.utcnow().isoformat() + "Z"
    report: dict[str, Any] = {
        "phone": phone,
        "scraped_at": scraped_at,
        "tg_resolve": None,
        "tg_import": None,
        "ignorant": None,
        "dorks": build_phone_dorks(phone),
    }
    if client is not None:
        report["tg_resolve"] = await resolve_phone_tg(client, phone)
        if use_import and not (report["tg_resolve"] or {}).get("user"):
            report["tg_import"] = await import_contact_tg(client, phone)
    if use_ignorant:
        report["ignorant"] = await run_ignorant(phone)
    return report


def display_phone_osint(report: dict) -> None:
    import i18n

    ui.report_begin(
        i18n.t("rpt_phone_osint"),
        subtitle=str(report.get("phone") or ""),
        kind="phone",
    )
    tgr = report.get("tg_resolve") or {}
    tgi = report.get("tg_import") or {}
    user = tgr.get("user") or tgi.get("user")
    ign = report.get("ignorant") or {}
    ui.report_kv(
        i18n.t("tbl_summary"),
        [
            ("phone", report.get("phone")),
            ("tg_user", f"id={user.get('id')} @{user.get('username') or '-'}" if user else None),
            ("tg_resolve", tgr.get("error") or ("match" if tgr.get("user") else "no_match")),
            ("tg_import", tgi.get("error") or ("match" if tgi.get("user") else None)),
            ("ignorant_used", ", ".join(ign.get("used") or []) or ign.get("error") or "-"),
        ],
    )
    ui.report_notes([i18n.t("phone_osint_note")])
    dorks = report.get("dorks") or []
    if dorks:
        dt = ui.report_table(i18n.t("pivot_dorks_title"))
        dt.add_column("#", style="dim", justify="right", width=4)
        dt.add_column("engine", style="magenta")
        dt.add_column("url", style="cyan", overflow="fold")
        for i, d in enumerate(dorks, 1):
            dt.add_row(str(i), d.get("engine"), d.get("url"))
        ui.report_print(dt)
    ui.report_end()
