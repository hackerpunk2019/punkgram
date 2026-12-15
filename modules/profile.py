"""Credits: @hackerpunk2019 — PhD Curzi Fernando L."""
import os
import asyncio
from datetime import datetime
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

    os.makedirs("output/photos", exist_ok=True)
    photo_path = await client.download_profile_photo(
        entity, file=f"output/photos/{entity.id}.jpg"
    )
    result["profile_photo"] = photo_path or "-"
    if photo_path:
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

    ui.report_end()
