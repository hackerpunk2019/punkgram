"""Credits: @hackerpunk2019 — PhD Curzi Fernando L."""
import asyncio
import shutil
from datetime import datetime
from pathlib import Path
from telethon import TelegramClient
from telethon.tl.types import (
    User, Channel, Chat,
    UserStatusOnline, UserStatusRecently,
    UserStatusOffline, UserStatusLastWeek, UserStatusLastMonth,
)
from telethon.tl.functions.users import GetFullUserRequest
from telethon.tl.functions.channels import GetFullChannelRequest
from telethon.errors import UsernameNotOccupiedError, FloodWaitError
from rich.console import Console
from rich.table import Table
from rich.panel import Panel
from rich import box

import i18n
import ui

from client import resolve_entity

console = Console()


def parse_last_seen(status) -> str:
    if isinstance(status, UserStatusOnline):
        return "Online now"
    if isinstance(status, UserStatusRecently):
        return "Recently"
    if isinstance(status, UserStatusLastWeek):
        return "Within last week"
    if isinstance(status, UserStatusLastMonth):
        return "Within last month"
    if isinstance(status, UserStatusOffline):
        return status.was_online.strftime("%Y-%m-%d %H:%M UTC") if status.was_online else "Unknown"
    return "Hidden"


async def lookup_target(client: TelegramClient, target: str, join_invite: bool = False) -> dict:
    try:
        entity = await resolve_entity(client, target, join_invite=join_invite)
    except (UsernameNotOccupiedError, ValueError) as e:
        # Invite expired/invalid already printed via ui.err in resolve_invite
        detail = str(e)
        if "Invite" not in detail and "invite" not in detail:
            ui.err(f"'{target}' does not exist / non risolvibile.")
        return {}
    except FloodWaitError as e:
        ui.scan_log(f"FloodWait {e.seconds}s su resolve — abort (no sleep)")
        return {}

    result = {
        "queried_target": target,
        "timestamp": datetime.utcnow().isoformat() + "Z",
    }

    if isinstance(entity, User):
        full = await client(GetFullUserRequest(entity))
        result.update({
            "entity_type": "Bot" if entity.bot else "User",
            "id": entity.id,
            "first_name": entity.first_name or "",
            "last_name": entity.last_name or "",
            "username": entity.username or "None",
            "phone": entity.phone or "hidden",
            "bio": getattr(full.full_user, "about", None) or "-",
            "is_bot": entity.bot,
            "is_verified": entity.verified,
            "is_scam": entity.scam,
            "is_premium": entity.premium,
            "last_seen": parse_last_seen(entity.status),
        })
        # Deep identity: multi-usernames, birthday, personal channel, stories,
        # photo history, business surface (PROFILE category enrichment).
        try:
            from modules.tg_identity import gather_identity_deep

            bundle = await gather_identity_deep(client, entity, full.full_user)
            if bundle.get("deep"):
                result["identity_deep"] = bundle["deep"]
            if bundle.get("photo_history"):
                result["photo_history"] = bundle["photo_history"]
            if bundle.get("stories"):
                result["stories"] = bundle["stories"]
        except FloodWaitError as e:
            result["identity_deep_error"] = f"FloodWaitError({e.seconds}s)"
        except Exception as e:
            result["identity_deep_error"] = f"{type(e).__name__}: {e}"
    elif isinstance(entity, (Channel, Chat)):
        full = await client(GetFullChannelRequest(entity)) if isinstance(entity, Channel) else None
        result.update({
            "entity_type": "Channel" if getattr(entity, "broadcast", False) else "Group",
            "id": entity.id,
            "title": getattr(entity, "title", ""),
            "username": getattr(entity, "username", None) or "None",
            "participants_count": (
                getattr(full.full_chat, "participants_count", "N/A") if full else "N/A"
            ),
            "description": getattr(full.full_chat, "about", None) if full else "-",
            "is_verified": getattr(entity, "verified", False),
            "is_scam": getattr(entity, "scam", False),
        })

    if isinstance(entity, User):
        try:
            from telethon.tl.functions.messages import GetCommonChatsRequest

            cc = await client(GetCommonChatsRequest(user_id=entity, max_id=0, limit=20))
            result["common_chats"] = [
                {
                    "id": ch.id,
                    "title": getattr(ch, "title", None),
                    "username": getattr(ch, "username", None),
                    "megagroup": bool(getattr(ch, "megagroup", False)),
                    "broadcast": bool(getattr(ch, "broadcast", False)),
                }
                for ch in (cc.chats or [])
            ]
            result["common_chats_count"] = len(result["common_chats"])
        except Exception as e:
            result["common_chats_error"] = f"{type(e).__name__}: {e}"

    from modules import inv_session

    photos_dir = inv_session.artifact_dir("photos")
    media_dir = inv_session.artifact_dir("media")
    dest = photos_dir / f"{entity.id}.jpg"
    photo_path = await client.download_profile_photo(entity, file=str(dest))
    result["profile_photo"] = photo_path or "-"
    # Mirror into media/ so the case media folder includes the avatar
    if photo_path:
        try:
            src = Path(str(photo_path))
            mirror = media_dir / f"profile_{entity.id}.jpg"
            if src.exists() and src.resolve() != mirror.resolve():
                shutil.copy2(src, mirror)
                result["profile_photo_media"] = str(mirror)
            elif mirror.exists():
                result["profile_photo_media"] = str(mirror)
        except Exception as e:
            result["profile_photo_media_error"] = f"{type(e).__name__}: {e}"
        try:
            from modules.media import extract_exif

            result["profile_photo_exif"] = extract_exif(photo_path)
        except Exception as e:
            result["profile_photo_exif"] = {"error": f"{type(e).__name__}: {e}"}
    return result


def display_profile(data: dict):
    """Profile report — ordered key/value + common-chats table."""
    if not data:
        return

    ui.report_begin(i18n.t("rpt_profile"), subtitle=str(data.get("queried_target") or ""), kind="profile")
    geo_label = None
    try:
        from modules.channel_geo import apply_geo_to_channel, format_geo_label
        from modules.geo_intel import enrich_person_geo

        et = str(data.get("entity_type") or "").lower()
        if et in ("user", "bot"):
            tmp = {
                "username": data.get("username")
                if data.get("username") not in (None, "None")
                else None,
                "first_name": data.get("first_name"),
                "last_name": data.get("last_name"),
                "about": data.get("bio"),
            }
            enrich_person_geo(tmp)
        else:
            tmp = {
                "title": data.get("title"),
                "username": data.get("username")
                if data.get("username") not in (None, "None")
                else None,
                "about": data.get("description") or data.get("bio"),
            }
            apply_geo_to_channel(tmp)
        for k in ("geo", "geo_label", "geo_confidence", "geo_signals"):
            if tmp.get(k) is not None:
                data[k] = tmp[k]
        geo_label = format_geo_label(data) if data.get("geo") else None
    except Exception:
        geo_label = None

    gps_maps = None
    ex = data.get("profile_photo_exif") or {}
    if isinstance(ex, dict):
        gps_maps = ex.get("maps_url")

    ui.report_kv(
        i18n.t("tbl_entity"),
        [
            ("Type", data.get("entity_type")),
            ("ID", data.get("id")),
            (
                "Title / Name",
                f"{data.get('first_name', '')} {data.get('last_name', '')}".strip()
                or data.get("title"),
            ),
            (
                "Username",
                f"@{data.get('username')}"
                if data.get("username") not in (None, "None")
                else "None",
            ),
            ("Participants", data.get("participants_count")),
            (i18n.t("th_geo_full"), geo_label),
            ("GPS photo", gps_maps),
            ("Verified", "Yes" if data.get("is_verified") else "No"),
            ("Scam", "Yes" if data.get("is_scam") else "No"),
            ("Premium", "Yes" if data.get("is_premium") else "No"),
            ("Last Seen", data.get("last_seen")),
            ("Bio / Description", data.get("bio") or data.get("description") or "-"),
            ("Phone", data.get("phone")),
            ("Common chats", data.get("common_chats_count")),
            ("Profile Photo", data.get("profile_photo", "-")),
        ],
    )

    notes = []
    et = str(data.get("entity_type") or "").lower()
    if et in ("user", "bot") or "phone" in data:
        phone = data.get("phone")
        if phone in (None, "", "hidden", "-"):
            notes.append(
                "Phone hidden = atteso (privacy Telegram). "
                "Visibile solo se in rubrica / privacy lo permette."
            )

    exif = data.get("profile_photo_exif") or {}
    if exif.get("maps_url") or exif.get("gps"):
        notes.append(f"GPS su foto profilo: {exif.get('maps_url') or exif.get('gps')}")
    elif isinstance(exif.get("exif"), dict) or exif.get("exif") not in (
        None,
        "No EXIF data found",
        "-",
    ):
        notes.append("Foto profilo: EXIF presente ma senza GPS.")
    ui.report_notes(notes)

    commons = (data.get("common_chats") or [])[:8]
    if commons:
        ct = ui.report_table(i18n.t("tbl_common_chats"))
        ct.add_column("#", style="dim", justify="right", width=4)
        ct.add_column("ID", style="dim")
        ct.add_column(i18n.t("th_target"), style="green")
        ct.add_column("@", style="cyan")
        ct.add_column("Type", style="dim")
        for i, ch in enumerate(commons, 1):
            kind = (
                "megagroup"
                if ch.get("megagroup")
                else ("broadcast" if ch.get("broadcast") else "chat")
            )
            ct.add_row(
                str(i),
                str(ch.get("id") or "-"),
                str(ch.get("title") or "-")[:48],
                f"@{ch['username']}" if ch.get("username") else "-",
                kind,
            )
        ui.report_print(ct)

    _display_identity_deep(data)

    ui.report_end()


def _display_identity_deep(data: dict) -> None:
    """Deep identity surface: multi-@, birthday, personal channel, stories, avatars."""
    deep = data.get("identity_deep") or {}
    if deep:
        rows = []
        if deep.get("usernames_all"):
            rows.append((i18n.t("id_usernames_all"), ", ".join(f"@{u}" for u in deep["usernames_all"])))
        if deep.get("birthday"):
            rows.append((i18n.t("id_birthday"), deep["birthday"]))
        if deep.get("personal_channel_id"):
            rows.append((i18n.t("id_personal_channel"), deep["personal_channel_id"]))
        if deep.get("lang_code"):
            rows.append((i18n.t("id_lang"), deep["lang_code"]))
        if deep.get("common_chats_count") is not None:
            rows.append(("Common chats", deep["common_chats_count"]))
        if deep.get("private_forward_name"):
            rows.append((i18n.t("id_fwd_privacy"), deep["private_forward_name"]))
        if deep.get("ttl_period"):
            rows.append((i18n.t("id_ttl"), f"{deep['ttl_period']}s"))
        flags = [
            k
            for k in (
                "blocked",
                "contact_require_premium",
                "voice_messages_forbidden",
                "phone_calls_available",
                "video_calls_available",
                "has_scheduled",
                "read_dates_private",
                "sponsored_enabled",
                "stories_hidden",
                "close_friend",
            )
            if deep.get(k)
        ]
        if flags:
            rows.append(("flags", ", ".join(flags)))
        if deep.get("emoji_status_doc_id"):
            rows.append((i18n.t("id_emoji_status"), deep["emoji_status_doc_id"]))
        bl = deep.get("business_location") or {}
        if bl:
            txt = bl.get("address") or ""
            if bl.get("maps_url"):
                txt = f"{txt} · {bl['maps_url']}".strip(" ·")
            rows.append((i18n.t("id_business_loc"), txt or "-"))
        if deep.get("business_timezone"):
            rows.append((i18n.t("id_business_tz"), deep["business_timezone"]))
        bi = deep.get("business_intro") or {}
        if bi:
            rows.append((i18n.t("id_business_intro"), f"{bi.get('title') or ''} {bi.get('description') or ''}".strip()))
        if rows:
            ui.report_kv(i18n.t("tbl_identity_deep"), rows)

    hist = data.get("photo_history") or {}
    photos = hist.get("photos") or []
    if hist.get("count") or photos:
        pt = ui.report_table(i18n.t("tbl_photo_history"))
        pt.add_column("#", style="dim", justify="right", width=4)
        pt.add_column(i18n.t("th_date"), width=20)
        pt.add_column("photo_id", style="cyan")
        pt.add_column(i18n.t("th_path"), style="green")
        pt.add_column("GPS", style="bold yellow")
        for i, ph in enumerate(photos, 1):
            pt.add_row(
                str(i),
                str(ph.get("date") or "-")[:19],
                str(ph.get("photo_id") or "-"),
                str(ph.get("path") or "-"),
                str(ph.get("maps_url") or "-"),
            )
        ui.report_print(pt)
        total = hist.get("count")
        if total and total > len(photos):
            ui.report_notes([i18n.t("id_photo_more", n=total)])

    stories = data.get("stories") or {}
    st_items = stories.get("stories") or []
    if stories.get("count") or st_items:
        stt = ui.report_table(i18n.t("tbl_stories"))
        stt.add_column("#", style="dim", justify="right", width=4)
        stt.add_column("id", style="cyan", width=8)
        stt.add_column(i18n.t("th_date"), width=20)
        stt.add_column(i18n.t("th_views"), justify="right", width=6)
        stt.add_column(i18n.t("th_text"))
        stt.add_column("GPS", style="bold yellow")
        for i, s in enumerate(st_items, 1):
            geo = s.get("geo") or []
            gps = (geo[0].get("maps_url") if geo else None) or (s.get("exif") or {}).get("maps_url")
            stt.add_row(
                str(i),
                str(s.get("id") or "-"),
                str(s.get("date") or "-")[:19],
                str(s.get("views") or "-"),
                str(s.get("caption") or s.get("path") or "-")[:40],
                str(gps or "-"),
            )
        ui.report_print(stt)
        gh = stories.get("geo_hits") or []
        if gh:
            ui.report_notes([i18n.t("id_story_geo", n=len(gh))])

    # Reverse-image search links for the profile photo (face/avatar attribution)
    photo = data.get("profile_photo")
    if photo and photo not in ("-", "", None):
        try:
            from modules.pivot_advanced import build_reverse_image_dorks

            ridorks = build_reverse_image_dorks(photo)
            if ridorks:
                rt = ui.report_table(i18n.t("tbl_reverse_image"))
                rt.add_column("#", style="dim", justify="right", width=4)
                rt.add_column("engine", style="magenta")
                rt.add_column("url", style="cyan", overflow="fold")
                for i, d in enumerate(ridorks, 1):
                    rt.add_row(str(i), d.get("engine"), d.get("url"))
                ui.report_print(rt)
                ui.report_notes([i18n.t("reverse_image_note")])
        except Exception:
            pass
