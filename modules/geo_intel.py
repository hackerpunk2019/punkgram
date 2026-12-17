"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Geo / GPS / IP surface for investigations.

What Telegram exposes:
  • Channel/group nationality≈ — heuristic from title/@/about/flags
  • Member nationality≈ — same heuristic on name/@/bio
  • GPS — EXIF in media/profile photos + MessageMediaGeo / Venue pins
  • IP — NEVER from the API. Only IPs that appear in post text (leaked content).

Authorized lab / threat-intel use only.
"""
from __future__ import annotations

import re
from typing import Any

import i18n
import ui
from modules.channel_geo import apply_geo_to_channel, format_geo_label, infer_channel_geo

# Public-looking IPv4 (still may be RFC1918 — we classify)
_IPV4_RE = re.compile(
    r"\b(?:(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\.){3}(?:25[0-5]|2[0-4]\d|[01]?\d\d?)\b"
)
_IPV6_RE = re.compile(
    r"\b(?:[0-9a-fA-F]{1,4}:){2,7}[0-9a-fA-F]{1,4}\b"
)


def _is_private_ipv4(ip: str) -> bool:
    try:
        a, b, c, d = (int(x) for x in ip.split("."))
    except Exception:
        return True
    if a == 10 or a == 127 or a == 0:
        return True
    if a == 192 and b == 168:
        return True
    if a == 172 and 16 <= b <= 31:
        return True
    if a == 169 and b == 254:
        return True
    return False


def enrich_person_geo(person: dict) -> dict:
    """Attach geo_* fields from name / @ / bio (heuristic, not GPS)."""
    if not isinstance(person, dict):
        return person
    if person.get("geo") and person.get("geo") != "UNK":
        return person
    name = f"{person.get('first_name') or ''} {person.get('last_name') or ''}".strip()
    about = person.get("about") or person.get("bio") or ""
    info = infer_channel_geo(
        title=name or None,
        username=person.get("username"),
        about=str(about) if about and about != "-" else None,
    )
    person.update(info)
    return person


def enrich_people_geo(people: list[dict] | None) -> list[dict]:
    out = []
    for p in people or []:
        out.append(enrich_person_geo(dict(p)))
    return out


def _geo_from_raw_media(media) -> dict | None:
    """Extract lat/lon from Telethon MessageMediaGeo / Venue / GeoLive."""
    if media is None:
        return None
    name = type(media).__name__
    geo = getattr(media, "geo", None)
    if geo is None and hasattr(media, "period"):
        geo = getattr(media, "geo", None)
    lat = getattr(geo, "lat", None) if geo is not None else None
    lon = getattr(geo, "long", None) if geo is not None else None
    if lat is None or lon is None:
        return None
    title = getattr(media, "title", None) or getattr(media, "address", None)
    return {
        "kind": "tg_location",
        "media_type": name,
        "lat": float(lat),
        "lon": float(lon),
        "title": title,
        "maps_url": f"https://maps.google.com/?q={lat},{lon}",
    }


def extract_message_locations(messages: list[dict] | None) -> list[dict]:
    """GPS pins shared in the channel (Telegram location / venue)."""
    hits: list[dict] = []
    for m in messages or []:
        raw = m.get("_raw_msg")
        media = getattr(raw, "media", None) if raw is not None else None
        if media is None and isinstance(m.get("media"), dict):
            # already stripped — skip unless we stored geo earlier
            geo = m.get("geo_pin")
            if geo:
                hits.append({**geo, "message_id": m.get("message_id"), "date": m.get("date")})
            continue
        pin = _geo_from_raw_media(media)
        if not pin:
            continue
        pin["message_id"] = m.get("message_id")
        pin["date"] = m.get("date")
        pin["sender_id"] = m.get("sender_id")
        # stash on message for JSON persistence
        m["geo_pin"] = {
            "lat": pin["lat"],
            "lon": pin["lon"],
            "maps_url": pin["maps_url"],
            "title": pin.get("title"),
            "media_type": pin.get("media_type"),
        }
        hits.append(pin)
    return hits


def extract_exif_gps(media_results: list[dict] | None, *, source: str = "media") -> list[dict]:
    hits: list[dict] = []
    for r in media_results or []:
        ex = r.get("exif_analysis") or {}
        gps = ex.get("gps")
        maps = ex.get("maps_url")
        if not gps and not maps:
            continue
        hits.append(
            {
                "kind": "exif_gps",
                "source": source,
                "path": r.get("path") or r.get("file"),
                "message_id": r.get("message_id"),
                "lat": (gps or {}).get("lat"),
                "lon": (gps or {}).get("lon"),
                "maps_url": maps,
            }
        )
    return hits


def extract_profile_photo_gps(profile: dict | None) -> list[dict]:
    if not profile:
        return []
    ex = profile.get("profile_photo_exif") or {}
    gps = ex.get("gps")
    maps = ex.get("maps_url")
    if not gps and not maps:
        return []
    return [
        {
            "kind": "profile_photo_exif",
            "source": "profile",
            "entity_id": profile.get("id"),
            "path": profile.get("profile_photo"),
            "lat": (gps or {}).get("lat"),
            "lon": (gps or {}).get("lon"),
            "maps_url": maps,
        }
    ]


def extract_identity_geo(profile: dict | None) -> list[dict]:
    """GPS from photo history + stories (media areas / EXIF) collected in profile."""
    if not profile:
        return []
    out: list[dict] = []
    hist = profile.get("photo_history") or {}
    for ph in hist.get("photos") or []:
        maps = ph.get("maps_url") or (ph.get("exif") or {}).get("maps_url")
        if maps:
            out.append(
                {
                    "kind": "photo_history_exif",
                    "source": "profile",
                    "entity_id": profile.get("id"),
                    "maps_url": maps,
                    "lat": ((ph.get("exif") or {}).get("gps") or {}).get("lat"),
                    "lon": ((ph.get("exif") or {}).get("gps") or {}).get("lon"),
                }
            )
    stories = profile.get("stories") or {}
    for g in stories.get("geo_hits") or []:
        out.append(
            {
                "kind": g.get("kind") or "story_geo",
                "source": "story",
                "entity_id": profile.get("id"),
                "maps_url": g.get("maps_url"),
                "lat": g.get("lat"),
                "lon": g.get("lon"),
            }
        )
    # Business location (small-business users expose address)
    bl = ((profile.get("identity_deep") or {}).get("business_location")) or {}
    if bl.get("maps_url"):
        out.append(
            {
                "kind": "business_location",
                "source": "profile",
                "entity_id": profile.get("id"),
                "maps_url": bl.get("maps_url"),
                "lat": bl.get("lat"),
                "lon": bl.get("lon"),
                "title": bl.get("address"),
            }
        )
    return out


def extract_content_ips(messages: list[dict] | None, *, limit: int = 40) -> list[dict]:
    """IPs found inside message text — content leaks, NOT Telegram peer IPs."""
    seen: set[str] = set()
    out: list[dict] = []
    for m in messages or []:
        text = m.get("text") or ""
        if not text:
            continue
        for ip in _IPV4_RE.findall(text):
            if ip in seen:
                continue
            seen.add(ip)
            out.append(
                {
                    "ip": ip,
                    "family": "ipv4",
                    "scope": "private" if _is_private_ipv4(ip) else "public",
                    "message_id": m.get("message_id"),
                    "date": m.get("date"),
                    "context": text[:120].replace("\n", " "),
                    "note": "leaked_in_post_text",
                }
            )
            if len(out) >= limit:
                return out
        for ip in _IPV6_RE.findall(text):
            if ip in seen or ip.count(":") < 2:
                continue
            seen.add(ip)
            out.append(
                {
                    "ip": ip,
                    "family": "ipv6",
                    "scope": "unknown",
                    "message_id": m.get("message_id"),
                    "date": m.get("date"),
                    "context": text[:120].replace("\n", " "),
                    "note": "leaked_in_post_text",
                }
            )
            if len(out) >= limit:
                return out
    return out


async def find_nearby(client, lat: float, lon: float, *, accuracy: int = 500) -> dict:
    """contacts.GetLocated — Telegram users/channels geo-sharing near a coordinate.

    Strong correlation vector when a GPS pin (EXIF/story/venue) is known: lists
    peers who enabled "people nearby" around that point, sorted by distance.
    Privacy-gated server-side — returns only opt-in peers.
    """
    from telethon.tl.functions.contacts import GetLocatedRequest
    from telethon.tl.types import InputGeoPoint, PeerLocated, PeerUser, PeerChannel

    out: dict = {"lat": lat, "lon": lon, "peers": [], "error": None}
    try:
        res = await client(
            GetLocatedRequest(
                geo_point=InputGeoPoint(lat=float(lat), long=float(lon), accuracy_radius=accuracy)
            )
        )
    except Exception as e:
        out["error"] = f"{type(e).__name__}: {e}"
        return out

    users = {u.id: u for u in getattr(res, "users", None) or []}
    chats = {c.id: c for c in getattr(res, "chats", None) or []}
    for upd in getattr(res, "updates", None) or []:
        for pl in getattr(upd, "peers", None) or []:
            if not isinstance(pl, PeerLocated):
                continue
            peer = pl.peer
            dist = getattr(pl, "distance", None)
            if isinstance(peer, PeerUser):
                u = users.get(peer.user_id)
                out["peers"].append(
                    {
                        "kind": "user",
                        "id": peer.user_id,
                        "username": getattr(u, "username", None) if u else None,
                        "name": f"{getattr(u, 'first_name', '') or ''} {getattr(u, 'last_name', '') or ''}".strip()
                        if u else None,
                        "distance_m": dist,
                    }
                )
            elif isinstance(peer, PeerChannel):
                c = chats.get(peer.channel_id)
                out["peers"].append(
                    {
                        "kind": "channel",
                        "id": peer.channel_id,
                        "username": getattr(c, "username", None) if c else None,
                        "title": getattr(c, "title", None) if c else None,
                        "distance_m": dist,
                    }
                )
    out["peers"].sort(key=lambda p: (p.get("distance_m") is None, p.get("distance_m") or 0))
    return out


def build_geo_intel(
    *,
    target: str,
    profile: dict | None = None,
    channel: dict | None = None,
    people: list[dict] | None = None,
    members: list[dict] | None = None,
    messages: list[dict] | None = None,
    media_results: list[dict] | None = None,
) -> dict[str, Any]:
    """Aggregate nationality≈ + GPS hits + content IPs for a case."""
    ch = dict(channel or {})
    if not ch and profile and (profile.get("title") or profile.get("entity_type") not in ("User", "Bot", "user", "bot")):
        ch = {
            "id": profile.get("id"),
            "title": profile.get("title") or profile.get("queried_target"),
            "username": profile.get("username") if profile.get("username") not in (None, "None") else None,
            "about": profile.get("description") or profile.get("bio"),
        }
    if ch:
        apply_geo_to_channel(ch)

    # User seed geo
    user_geo = None
    et = str((profile or {}).get("entity_type") or "").lower()
    if et in ("user", "bot"):
        u = {
            "id": profile.get("id"),
            "username": profile.get("username") if profile.get("username") not in (None, "None") else None,
            "first_name": profile.get("first_name"),
            "last_name": profile.get("last_name"),
            "about": profile.get("bio"),
        }
        enrich_person_geo(u)
        user_geo = u

    people_e = enrich_people_geo(people)
    members_e = enrich_people_geo(members)

    # Persist geo onto originals when same dict refs
    by_id = {p.get("id"): p for p in people_e if p.get("id") is not None}
    for src in (people or []):
        pid = src.get("id")
        if pid in by_id:
            for k in ("geo", "geo_label", "geo_confidence", "geo_signals"):
                if by_id[pid].get(k) is not None:
                    src[k] = by_id[pid][k]
    by_mid = {m.get("id"): m for m in members_e if m.get("id") is not None}
    for src in (members or []):
        mid = src.get("id")
        if mid in by_mid:
            for k in ("geo", "geo_label", "geo_confidence", "geo_signals"):
                if by_mid[mid].get(k) is not None:
                    src[k] = by_mid[mid][k]

    gps_hits: list[dict] = []
    gps_hits.extend(extract_profile_photo_gps(profile))
    gps_hits.extend(extract_identity_geo(profile))
    gps_hits.extend(extract_message_locations(messages))
    gps_hits.extend(extract_exif_gps(media_results, source="media"))

    content_ips = extract_content_ips(messages)

    # People/members with a geo guess (not UNK)
    people_geo_rows = [
        p
        for p in (people_e + [m for m in members_e if m.get("id") not in by_id])
        if p.get("geo") and p.get("geo") != "UNK"
    ]

    return {
        "queried_target": target,
        "channel": ch or None,
        "channel_geo": format_geo_label(ch) if ch else None,
        "user_geo": user_geo,
        "gps_hits": gps_hits,
        "content_ips": content_ips,
        "people_geo": people_geo_rows[:80],
        "counts": {
            "gps": len(gps_hits),
            "content_ips": len(content_ips),
            "people_with_geo": len(people_geo_rows),
            "channel_known": bool(ch and ch.get("geo") not in (None, "UNK")),
        },
        "limits": {
            "member_ip": False,
            "channel_ip": False,
            "note": (
                "Telegram does not expose member or channel IP addresses to clients. "
                "content_ips = addresses found in post text only. "
                "GPS = EXIF / shared location pins. "
                "geo/CC = heuristic nationality≈ from names/@/flags — not proof of residence."
            ),
        },
    }


async def enrich_geo_with_nearby(client, report: dict, *, max_points: int = 1) -> dict:
    """For the strongest GPS pins, query contacts.GetLocated for nearby peers."""
    if not report or not client:
        return report
    pts = []
    for g in report.get("gps_hits") or []:
        lat, lon = g.get("lat"), g.get("lon")
        if lat is not None and lon is not None:
            pts.append((float(lat), float(lon)))
        if len(pts) >= max_points:
            break
    nearby = []
    for lat, lon in pts:
        res = await find_nearby(client, lat, lon)
        if res.get("peers") or res.get("error"):
            nearby.append(res)
    if nearby:
        report["nearby"] = nearby
        report.setdefault("counts", {})["nearby_peers"] = sum(
            len(n.get("peers") or []) for n in nearby
        )
    return report


def display_geo_intel(report: dict) -> None:
    """Terminal report: nationality≈, GPS pins, content IPs."""
    ui.report_begin(
        i18n.t("rpt_geo"),
        subtitle=str(report.get("queried_target") or ""),
        kind="geo",
    )
    counts = report.get("counts") or {}
    ui.report_kv(
        i18n.t("tbl_summary"),
        [
            ("Target", report.get("queried_target")),
            (i18n.t("th_geo_full"), report.get("channel_geo") or "?"),
            ("GPS hits", counts.get("gps", 0)),
            ("IPs in posts", counts.get("content_ips", 0)),
            ("People with CC≈", counts.get("people_with_geo", 0)),
        ],
    )
    ui.report_notes([i18n.t("geo_ip_limit_note")])

    ug = report.get("user_geo")
    if ug and ug.get("geo") not in (None, "UNK"):
        ui.report_kv(
            i18n.t("tbl_geo_user"),
            [
                ("ID", ug.get("id")),
                ("@", ug.get("username")),
                (i18n.t("th_geo_full"), format_geo_label(ug)),
                ("signals", ", ".join(ug.get("geo_signals") or [])[:80]),
            ],
        )

    gps = report.get("gps_hits") or []
    if gps:
        gt = ui.report_table(i18n.t("tbl_geo_gps"))
        gt.add_column("#", style="dim", justify="right", width=4)
        gt.add_column(i18n.t("th_kind"), style="magenta", width=16)
        gt.add_column("lat/lon", style="cyan")
        gt.add_column("maps", style="green")
        gt.add_column(i18n.t("th_id"), style="dim", width=10)
        for i, g in enumerate(gps[:30], 1):
            ll = (
                f"{g.get('lat')},{g.get('lon')}"
                if g.get("lat") is not None
                else "-"
            )
            gt.add_row(
                str(i),
                str(g.get("kind") or "-")[:16],
                ll[:28],
                str(g.get("maps_url") or "-")[:48],
                str(g.get("message_id") or g.get("entity_id") or "-"),
            )
        ui.report_print(gt)

    ips = report.get("content_ips") or []
    if ips:
        it = ui.report_table(i18n.t("tbl_geo_ips"))
        it.add_column("#", style="dim", justify="right", width=4)
        it.add_column("IP", style="bold yellow")
        it.add_column("scope", width=8)
        it.add_column(i18n.t("th_msg_id"), style="cyan", width=8)
        it.add_column(i18n.t("th_text"), overflow="fold")
        for i, row in enumerate(ips[:25], 1):
            it.add_row(
                str(i),
                str(row.get("ip")),
                str(row.get("scope") or "?"),
                str(row.get("message_id") or "-"),
                str(row.get("context") or "-")[:60],
            )
        ui.report_print(it)
    else:
        ui.report_notes([i18n.t("geo_no_content_ips")])

    people = report.get("people_geo") or []
    if people:
        pt = ui.report_table(i18n.t("tbl_geo_people"))
        pt.add_column("#", style="dim", justify="right", width=4)
        pt.add_column(i18n.t("th_geo"), style="bold bright_green", width=4, justify="center")
        pt.add_column(i18n.t("th_id"), style="cyan")
        pt.add_column(i18n.t("th_username"), style="green")
        pt.add_column(i18n.t("th_name"))
        pt.add_column(i18n.t("th_role"), style="magenta", width=10)
        for i, p in enumerate(people[:40], 1):
            name = f"{p.get('first_name') or ''} {p.get('last_name') or ''}".strip() or "-"
            un = f"@{p['username']}" if p.get("username") else "-"
            pt.add_row(
                str(i),
                str(p.get("geo") or "?"),
                str(p.get("id") or "-"),
                un,
                name[:28],
                str(p.get("role") or "-")[:10],
            )
        ui.report_print(pt)

    nearby = report.get("nearby") or []
    peers_all = [p for n in nearby for p in (n.get("peers") or [])]
    if peers_all:
        nt = ui.report_table(i18n.t("tbl_geo_nearby"))
        nt.add_column("#", style="dim", justify="right", width=4)
        nt.add_column(i18n.t("th_kind"), style="magenta", width=8)
        nt.add_column(i18n.t("th_id"), style="cyan")
        nt.add_column(i18n.t("th_username"), style="green")
        nt.add_column(i18n.t("th_name"))
        nt.add_column("dist(m)", justify="right", width=8)
        for i, p in enumerate(peers_all[:40], 1):
            nt.add_row(
                str(i),
                str(p.get("kind") or "-"),
                str(p.get("id") or "-"),
                f"@{p['username']}" if p.get("username") else "-",
                str(p.get("name") or p.get("title") or "-")[:28],
                str(p.get("distance_m") if p.get("distance_m") is not None else "-"),
            )
        ui.report_print(nt)

    ui.report_end()
