"""Credits: @hackerpunk2019 — PhD Curzi Fernando L."""
import asyncio
from datetime import datetime
from collections import Counter

from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich import box
from telethon import TelegramClient
from telethon.errors import ChatAdminRequiredError, FloodWaitError
from telethon.tl.functions.channels import GetFullChannelRequest, GetParticipantsRequest
from telethon.tl.types import (
    Channel,
    ChannelParticipantsAdmins,
    ChannelParticipantsSearch,
    ChannelParticipantAdmin,
    ChannelParticipantCreator,
)

from client import resolve_entity
import i18n
import ui

console = Console()


def _role_of(participant) -> str:
    if isinstance(participant, ChannelParticipantCreator):
        return "creator"
    if isinstance(participant, ChannelParticipantAdmin):
        return "admin"
    return "member"


def _admin_meta(participant) -> dict:
    """Extra fields for creator/admin participants."""
    meta = {"admin_title": None, "admin_rights": None}
    if participant is None:
        return meta
    meta["admin_title"] = getattr(participant, "rank", None) or None
    rights = getattr(participant, "admin_rights", None)
    if rights is not None:
        meta["admin_rights"] = {
            k: bool(getattr(rights, k))
            for k in (
                "change_info",
                "post_messages",
                "edit_messages",
                "delete_messages",
                "ban_users",
                "invite_users",
                "pin_messages",
                "add_admins",
                "anonymous",
                "manage_call",
                "other",
                "manage_topics",
                "post_stories",
                "edit_stories",
                "delete_stories",
            )
            if hasattr(rights, k)
        }
    return meta


def _row_from_user(user, target: str, participant, scraped_at: str) -> dict:
    role = _role_of(participant) if participant else "member"
    meta = _admin_meta(participant) if role in ("creator", "admin") else {
        "admin_title": None,
        "admin_rights": None,
    }
    return {
        "id": user.id,
        "group_target": target,
        "username": user.username,
        "first_name": user.first_name or "",
        "last_name": user.last_name or "",
        "is_bot": bool(user.bot),
        "role": role,
        "admin_title": meta["admin_title"],
        "admin_rights": meta["admin_rights"],
        "scraped_at": scraped_at,
    }


def display_members(target: str, members: list[dict], preview: int = 50):
    """Show a Rich report — ordered tables (staff first, then members)."""
    ui.report_begin(i18n.t("rpt_members"), subtitle=str(target), kind="members")
    if not members:
        ui.report_notes(["Nessun membro da mostrare."])
        ui.report_end()
        return

    roles = Counter(m.get("role") or "member" for m in members)
    bots = sum(1 for m in members if m.get("is_bot"))
    with_user = sum(1 for m in members if m.get("username"))
    staff = [m for m in members if m.get("role") in ("creator", "admin")]
    staff.sort(key=lambda m: (0 if m.get("role") == "creator" else 1, (m.get("username") or "")))
    regular = [m for m in members if m.get("role") not in ("creator", "admin")]
    regular.sort(key=lambda m: ((m.get("username") or "").lower(), str(m.get("id") or "")))

    ui.report_kv(
        i18n.t("tbl_summary"),
        [
            ("Target", target),
            ("Total", len(members)),
            ("Creator", roles.get("creator", 0)),
            ("Admins", roles.get("admin", 0)),
            ("Bots", bots),
            ("With username", with_user),
        ],
    )

    has_geo = any((m.get("geo") and m.get("geo") != "UNK") for m in members)

    staff_table = ui.report_table(i18n.t("tbl_staff"))
    staff_table.add_column("#", style="dim", width=4, justify="right")
    staff_table.add_column(i18n.t("th_role"), style="magenta", width=10)
    staff_table.add_column(i18n.t("th_id"), style="cyan")
    staff_table.add_column(i18n.t("th_username"), style="green")
    staff_table.add_column(i18n.t("th_name"), style="white")
    if has_geo:
        staff_table.add_column(i18n.t("th_geo"), style="bold bright_green", width=4, justify="center")
    staff_table.add_column(i18n.t("th_title"), style="yellow")
    staff_table.add_column(i18n.t("th_bot"), justify="center")

    if not staff:
        ui.report_notes(
            [
                "Nessun admin/creator trovato "
                "(lista nascosta, broadcast senza member list, o permessi insufficienti)."
            ]
        )
    else:
        for i, m in enumerate(staff, 1):
            uname = f"@{m['username']}" if m.get("username") else "-"
            name = f"{m.get('first_name', '')} {m.get('last_name', '')}".strip() or "-"
            row = [
                str(i),
                m.get("role") or "admin",
                str(m.get("id", "")),
                uname,
                name,
            ]
            if has_geo:
                row.append(str(m.get("geo") or "?"))
            row.extend([m.get("admin_title") or "-", "yes" if m.get("is_bot") else "no"])
            staff_table.add_row(*row)
        ui.report_print(staff_table)

    show = regular[:preview]
    table = ui.report_table(
        f"{i18n.t('tbl_members')} ({min(preview, len(regular))}/{len(regular)})"
    )
    table.add_column("#", style="dim", width=5, justify="right")
    table.add_column(i18n.t("th_id"), style="cyan")
    table.add_column(i18n.t("th_username"), style="green")
    table.add_column(i18n.t("th_name"), style="white")
    if has_geo:
        table.add_column(i18n.t("th_geo"), style="bold bright_green", width=4, justify="center")
    table.add_column(i18n.t("th_role"), style="magenta")
    table.add_column(i18n.t("th_bot"), justify="center")

    for i, m in enumerate(show, 1):
        uname = f"@{m['username']}" if m.get("username") else "-"
        name = f"{m.get('first_name', '')} {m.get('last_name', '')}".strip() or "-"
        row = [str(i), str(m.get("id", "")), uname, name]
        if has_geo:
            row.append(str(m.get("geo") or "?"))
        row.extend([m.get("role") or "member", "yes" if m.get("is_bot") else "no"])
        table.add_row(*row)
    ui.report_print(table)
    if len(regular) > preview:
        ui.report_notes(
            [
                f"… altri {len(regular) - preview} membri non mostrati "
                "(aumenta --preview o salva JSON)."
            ]
        )
    ui.report_end()


async def _fetch_participants(
    client: TelegramClient,
    entity,
    target: str,
    filt,
    scraped_at: str,
    *,
    max_count: int = 5000,
    label: str = "participants",
) -> dict[int, dict]:
    """Paginate GetParticipantsRequest for a given filter; return id→row map."""
    found: dict[int, dict] = {}
    offset = 0
    batch = 200

    while len(found) < max_count:
        try:
            result = await client(
                GetParticipantsRequest(
                    channel=entity,
                    filter=filt,
                    offset=offset,
                    limit=batch,
                    hash=0,
                )
            )
        except ChatAdminRequiredError:
            ui.scan_log(
                f"ChatAdminRequired su {label} — lista non accessibile"
            )
            break
        except FloodWaitError as e:
            ui.scan_log(
                f"FloodWait {e.seconds}s su {label} — stop (n={len(found)})"
            )
            break

        if not result.users:
            break

        participant_by_id = {p.user_id: p for p in result.participants}
        for user in result.users:
            if user.id in found:
                continue
            if len(found) >= max_count:
                break
            found[user.id] = _row_from_user(
                user, target, participant_by_id.get(user.id), scraped_at
            )

        offset += len(result.users)
        if len(result.users) < batch:
            break
        await asyncio.sleep(0.35)

    return found


async def scrape_members(
    client: TelegramClient,
    target: str,
    max_members: int = 5000,
    join_invite: bool = False,
) -> list[dict]:
    """Enumerate members — admins/creator first via dedicated filter, then members."""
    try:
        entity = await resolve_entity(client, target, join_invite=join_invite)
    except Exception as e:
        ui.err(f"Failed to access {target}: {e}")
        return []

    scraped_at = datetime.utcnow().isoformat() + "Z"

    # Short-circuit: Telegram monoforum ("Messages") — GetParticipants unsupported
    if isinstance(entity, Channel) and bool(getattr(entity, "monoforum", False)):
        parent = getattr(entity, "linked_monoforum_id", None)
        ui.scan_log(
            "Monoforum — GetParticipants non supportato"
            + (f" (parent id={parent})" if parent else "")
            + "; usa people-hunt"
        )
        return []

    # Short-circuit: broadcast channels with hidden participants cannot be enumerated
    if isinstance(entity, Channel) and bool(entity.broadcast):
        try:
            full = await client(GetFullChannelRequest(entity))
            can_view = bool(getattr(full.full_chat, "can_view_participants", False))
        except Exception:
            can_view = False
        if not can_view:
            ui.scan_log(
                "Broadcast nascosto — skip members (usa people-hunt / channel-intel)"
            )
            return []

    # 1) Explicit admin/creator pull (does not rely on appearing in search pages)
    ui.progress("Fetching group administrators / creator…")
    staff = await _fetch_participants(
        client,
        entity,
        target,
        ChannelParticipantsAdmins(),
        scraped_at,
        max_count=200,
        label="admins",
    )
    creators = sum(1 for m in staff.values() if m["role"] == "creator")
    admins = sum(1 for m in staff.values() if m["role"] == "admin")
    ui.progress(f"Staff found: {len(staff)} (creator={creators}, admin={admins})")

    # 2) General member scrape (Status line only — no Progress bar flood)
    by_id: dict[int, dict] = dict(staff)
    remaining = max(0, max_members - len(by_id))

    offset = 0
    batch = 200
    while len(by_id) < max_members:
        ui.progress(f"Scraping members… {len(by_id)}/{max_members}")
        try:
            result = await client(
                GetParticipantsRequest(
                    channel=entity,
                    filter=ChannelParticipantsSearch(""),
                    offset=offset,
                    limit=batch,
                    hash=0,
                )
            )
        except ChatAdminRequiredError:
            ui.scan_log("ChatAdminRequired — member list restricted")
            break
        except FloodWaitError as e:
            ui.scan_log(
                f"FloodWait {e.seconds}s su members — stop (n={len(by_id)})"
            )
            break

        if not result.users:
            break

        participant_by_id = {p.user_id: p for p in result.participants}
        for user in result.users:
            if len(by_id) >= max_members:
                break
            row = _row_from_user(
                user, target, participant_by_id.get(user.id), scraped_at
            )
            # Keep staff role if already known (search filter can demote type info)
            if user.id in by_id and by_id[user.id]["role"] in ("creator", "admin"):
                continue
            if user.id in by_id and row["role"] == "member":
                continue
            by_id[user.id] = row

        offset += len(result.users)
        if len(result.users) < batch:
            break
        await asyncio.sleep(0.35)
        if remaining and len(by_id) >= max_members:
            break

    # Stable order: creator → admins → members
    members = list(by_id.values())
    rank = {"creator": 0, "admin": 1, "member": 2}
    members.sort(key=lambda m: (rank.get(m.get("role"), 9), (m.get("username") or "").lower()))

    ui.progress(f"Collected {len(members)} members from {target}")
    return members
