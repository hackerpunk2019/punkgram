"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Deep Telegram identity surface for the PROFILE report.

Maximizes user/channel fingerprint from MTProto fields that the basic
profile lookup ignored:

  • Deep GetFullUser fields — personal_channel_id, birthday, multi-usernames,
    emoji status, business (work hours / location / intro), blocked flags,
    stories availability, read_dates / forward privacy, ttl_period.
  • Photo history — photos.GetUserPhotos (old avatars reused across ops);
    downloads a few + EXIF/GPS on each.
  • Stories — stories.GetPeerStories (active) + pinned; media download + EXIF,
    geo media-areas, caption.

Authorized lab / threat-intel use only.
"""
from __future__ import annotations

import asyncio
import os
from datetime import datetime
from typing import Any

from telethon import TelegramClient
from telethon.errors import FloodWaitError
from telethon.tl.functions.photos import GetUserPhotosRequest
from telethon.tl.functions.users import GetFullUserRequest
from telethon.tl.types import User

import ui


def _birthday_str(bd) -> str | None:
    if bd is None:
        return None
    try:
        d = int(getattr(bd, "day", 0))
        m = int(getattr(bd, "month", 0))
        y = getattr(bd, "year", None)
        base = f"{d:02d}/{m:02d}"
        return f"{base}/{y}" if y else base
    except Exception:
        return None


def _usernames_list(user: User) -> list[str]:
    out: list[str] = []
    if getattr(user, "username", None):
        out.append(user.username)
    for un in getattr(user, "usernames", None) or []:
        u = getattr(un, "username", None)
        if u and u not in out:
            out.append(u)
    return out


def extract_full_user_deep(user: User, full_user) -> dict[str, Any]:
    """Pull high-value identity fields from User + UserFull (no extra API calls)."""
    fu = full_user
    deep: dict[str, Any] = {}

    usernames = _usernames_list(user)
    if len(usernames) > 1:
        deep["usernames_all"] = usernames

    deep["birthday"] = _birthday_str(getattr(fu, "birthday", None))
    deep["personal_channel_id"] = getattr(fu, "personal_channel_id", None)
    deep["personal_channel_message"] = getattr(fu, "personal_channel_message", None)
    deep["lang_code"] = getattr(user, "lang_code", None)
    deep["ttl_period"] = getattr(fu, "ttl_period", None)
    deep["common_chats_count"] = getattr(fu, "common_chats_count", None)
    deep["blocked"] = bool(getattr(fu, "blocked", False)) or None
    deep["phone_calls_available"] = bool(getattr(fu, "phone_calls_available", False)) or None
    deep["video_calls_available"] = bool(getattr(fu, "video_calls_available", False)) or None
    deep["voice_messages_forbidden"] = bool(getattr(fu, "voice_messages_forbidden", False)) or None
    deep["has_scheduled"] = bool(getattr(fu, "has_scheduled", False)) or None
    deep["private_forward_name"] = getattr(fu, "private_forward_name", None)
    deep["contact_require_premium"] = bool(getattr(fu, "contact_require_premium", False)) or None
    deep["read_dates_private"] = bool(getattr(fu, "read_dates_private", False)) or None
    deep["sponsored_enabled"] = bool(getattr(fu, "sponsored_enabled", False)) or None

    # Stories availability
    deep["stories_pinned_available"] = bool(getattr(fu, "stories_pinned_available", False)) or None
    deep["stories_max_id"] = getattr(user, "stories_max_id", None)
    deep["stories_hidden"] = bool(getattr(user, "stories_hidden", False)) or None
    deep["close_friend"] = bool(getattr(user, "close_friend", False)) or None

    # Emoji status (document id of the custom emoji worn as status)
    es = getattr(user, "emoji_status", None)
    if es is not None:
        deep["emoji_status_doc_id"] = getattr(es, "document_id", None)

    # Business surface (small businesses expose address / hours / intro)
    bl = getattr(fu, "business_location", None)
    if bl is not None:
        geo = getattr(bl, "geo_point", None)
        deep["business_location"] = {
            "address": getattr(bl, "address", None),
            "lat": getattr(geo, "lat", None) if geo is not None else None,
            "lon": getattr(geo, "long", None) if geo is not None else None,
        }
        lat = deep["business_location"].get("lat")
        lon = deep["business_location"].get("lon")
        if lat is not None and lon is not None:
            deep["business_location"]["maps_url"] = f"https://maps.google.com/?q={lat},{lon}"
    bwh = getattr(fu, "business_work_hours", None)
    if bwh is not None:
        deep["business_timezone"] = getattr(bwh, "timezone_id", None)
    bi = getattr(fu, "business_intro", None)
    if bi is not None:
        deep["business_intro"] = {
            "title": getattr(bi, "title", None),
            "description": getattr(bi, "description", None),
        }

    # Drop empties for a clean report
    return {k: v for k, v in deep.items() if v not in (None, [], {}, "")}


async def fetch_photo_history(
    client: TelegramClient,
    user,
    *,
    max_photos: int = 8,
    download: int = 3,
    out_dir: str | None = None,
) -> dict[str, Any]:
    """photos.GetUserPhotos — count old avatars + download/EXIF a few (reuse pivot)."""
    if out_dir is None:
        from modules import inv_session

        out_dir = str(inv_session.artifact_dir("photos"))
    out: dict[str, Any] = {"count": 0, "photos": [], "error": None}
    try:
        res = await client(
            GetUserPhotosRequest(user_id=user, offset=0, max_id=0, limit=max_photos)
        )
    except FloodWaitError as e:
        out["error"] = f"FloodWaitError({e.seconds}s)"
        return out
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"
        return out

    photos = list(getattr(res, "photos", None) or [])
    out["count"] = getattr(res, "count", None) or len(photos)
    os.makedirs(out_dir, exist_ok=True)

    uid = getattr(user, "id", None) or getattr(user, "user_id", None) or "u"
    for i, ph in enumerate(photos[:max_photos]):
        entry: dict[str, Any] = {
            "photo_id": getattr(ph, "id", None),
            "date": getattr(ph, "date", None).isoformat() if getattr(ph, "date", None) else None,
        }
        if i < download:
            try:
                path = await asyncio.wait_for(
                    client.download_media(ph, file=f"{out_dir}/{uid}_hist_{i}.jpg"),
                    timeout=45,
                )
                entry["path"] = path
                if path:
                    try:
                        from modules.media import extract_exif

                        ex = extract_exif(path)
                        entry["exif"] = ex
                        if ex.get("maps_url"):
                            entry["maps_url"] = ex["maps_url"]
                    except Exception:
                        pass
            except Exception as e:
                entry["download_error"] = f"{type(e).__name__}: {e}"
        out["photos"].append(entry)
        await asyncio.sleep(0.1)
    return out


def _story_media_geo(story) -> list[dict]:
    """Geo pins embedded in a story (media areas / venue)."""
    geos: list[dict] = []
    for area in getattr(story, "media_areas", None) or []:
        geo = getattr(area, "geo", None)
        lat = getattr(geo, "lat", None) if geo is not None else None
        lon = getattr(geo, "long", None) if geo is not None else None
        if lat is None and hasattr(area, "geo_point"):
            gp = getattr(area, "geo_point", None)
            lat = getattr(gp, "lat", None) if gp is not None else None
            lon = getattr(gp, "long", None) if gp is not None else None
        if lat is not None and lon is not None:
            geos.append(
                {
                    "lat": float(lat),
                    "lon": float(lon),
                    "title": getattr(area, "title", None),
                    "maps_url": f"https://maps.google.com/?q={lat},{lon}",
                }
            )
    return geos


async def fetch_stories(
    client: TelegramClient,
    peer,
    *,
    download: int = 3,
    out_dir: str | None = None,
) -> dict[str, Any]:
    """stories.GetPeerStories — active stories: media + EXIF/geo + caption."""
    from telethon.tl.functions.stories import GetPeerStoriesRequest

    if out_dir is None:
        from modules import inv_session

        out_dir = str(inv_session.artifact_dir("stories"))
    out: dict[str, Any] = {"count": 0, "stories": [], "geo_hits": [], "error": None}
    try:
        res = await client(GetPeerStoriesRequest(peer=peer))
    except FloodWaitError as e:
        out["error"] = f"FloodWaitError({e.seconds}s)"
        return out
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"
        return out

    ps = getattr(res, "stories", None)
    items = list(getattr(ps, "stories", None) or []) if ps is not None else []
    out["count"] = len(items)
    os.makedirs(out_dir, exist_ok=True)

    for i, story in enumerate(items):
        entry: dict[str, Any] = {
            "id": getattr(story, "id", None),
            "date": getattr(story, "date", None).isoformat() if getattr(story, "date", None) else None,
            "expire_date": getattr(story, "expire_date", None).isoformat()
            if getattr(story, "expire_date", None)
            else None,
            "caption": getattr(story, "caption", None),
            "pinned": bool(getattr(story, "pinned", False)) or None,
            "public": bool(getattr(story, "public", False)) or None,
        }
        views = getattr(story, "views", None)
        if views is not None:
            entry["views"] = getattr(views, "views_count", None)
        geos = _story_media_geo(story)
        if geos:
            entry["geo"] = geos
            for g in geos:
                out["geo_hits"].append({**g, "kind": "story_geo", "story_id": entry["id"]})
        if i < download and getattr(story, "media", None) is not None:
            try:
                path = await asyncio.wait_for(
                    client.download_media(story.media, file=f"{out_dir}/"),
                    timeout=45,
                )
                entry["path"] = path
                if path and str(path).lower().endswith((".jpg", ".jpeg", ".webp", ".png")):
                    try:
                        from modules.media import extract_exif

                        ex = extract_exif(path)
                        entry["exif"] = ex
                        if ex.get("maps_url"):
                            out["geo_hits"].append(
                                {
                                    "kind": "story_exif",
                                    "story_id": entry["id"],
                                    "maps_url": ex["maps_url"],
                                    **(ex.get("gps") or {}),
                                }
                            )
                    except Exception:
                        pass
            except Exception as e:
                entry["download_error"] = f"{type(e).__name__}: {e}"
        out["stories"].append(entry)
        await asyncio.sleep(0.1)
    return out


async def gather_identity_deep(
    client: TelegramClient,
    entity,
    full_user=None,
    *,
    photo_history: bool = True,
    stories: bool = True,
) -> dict[str, Any]:
    """One-call deep identity bundle for a User entity (merge into profile report)."""
    bundle: dict[str, Any] = {}
    if not isinstance(entity, User):
        return bundle
    try:
        if full_user is None:
            full = await client(GetFullUserRequest(entity))
            full_user = full.full_user
        bundle["deep"] = extract_full_user_deep(entity, full_user)
    except Exception as e:
        bundle["deep_error"] = f"{type(e).__name__}: {e}"

    if photo_history:
        try:
            bundle["photo_history"] = await fetch_photo_history(client, entity)
        except Exception as e:
            bundle["photo_history"] = {"error": f"{type(e).__name__}: {e}"}

    if stories:
        has_stories = bool(
            getattr(entity, "stories_max_id", None)
            or (bundle.get("deep") or {}).get("stories_pinned_available")
        )
        if has_stories:
            try:
                bundle["stories"] = await fetch_stories(client, entity)
            except Exception as e:
                bundle["stories"] = {"error": f"{type(e).__name__}: {e}"}
    return bundle
