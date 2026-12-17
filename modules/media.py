"""Credits: @hackerpunk2019 — PhD Curzi Fernando L."""
from __future__ import annotations

import asyncio
import os
from datetime import datetime

import piexif
from PIL import Image
from rich.console import Console
from rich.panel import Panel
from rich.table import Table
from rich import box
from telethon import TelegramClient
from telethon.errors import FloodWaitError
from telethon.tl.types import MessageMediaDocument, MessageMediaPhoto

import i18n
import ui

console = Console()

# Skip huge videos by default (Telegram DC switches make them look "stuck")
DEFAULT_MAX_BYTES = 15 * 1024 * 1024  # 15 MiB
DEFAULT_TIMEOUT_S = 120


def _dms_to_decimal(dms_tuple, ref: str) -> float | None:
    """Convert DMS GPS tuple to decimal degrees."""
    try:
        d = dms_tuple[0][0] / dms_tuple[0][1]
        m = dms_tuple[1][0] / dms_tuple[1][1]
        s = dms_tuple[2][0] / dms_tuple[2][1]
        decimal = d + (m / 60.0) + (s / 3600.0)
        return -round(decimal, 7) if ref in ("S", "W") else round(decimal, 7)
    except (ZeroDivisionError, IndexError, TypeError):
        return None


def extract_exif(image_path: str) -> dict:
    """Extract EXIF metadata from a JPEG. Returns GPS coords if present."""
    result = {"exif": "No EXIF data found", "dimensions": None, "gps": None, "maps_url": None}

    try:
        img = Image.open(image_path)
        result["dimensions"] = img.size
        img.close()
    except Exception:
        result["error"] = "Could not open image"
        return result

    try:
        exif_data = piexif.load(image_path)
    except Exception:
        return result

    if not exif_data or not any(exif_data.get(k) for k in ("0th", "Exif", "GPS")):
        return result

    summary = {}
    zeroth = exif_data.get("0th") or {}
    exif_ifd = exif_data.get("Exif") or {}
    gps_ifd = exif_data.get("GPS") or {}

    make = zeroth.get(piexif.ImageIFD.Make)
    model = zeroth.get(piexif.ImageIFD.Model)
    dt = zeroth.get(piexif.ImageIFD.DateTime) or exif_ifd.get(piexif.ExifIFD.DateTimeOriginal)
    if make:
        summary["make"] = make.decode(errors="ignore") if isinstance(make, bytes) else str(make)
    if model:
        summary["model"] = model.decode(errors="ignore") if isinstance(model, bytes) else str(model)
    if dt:
        summary["datetime"] = dt.decode(errors="ignore") if isinstance(dt, bytes) else str(dt)

    if gps_ifd:
        lat = gps_ifd.get(piexif.GPSIFD.GPSLatitude)
        lat_ref = gps_ifd.get(piexif.GPSIFD.GPSLatitudeRef, b"N")
        lon = gps_ifd.get(piexif.GPSIFD.GPSLongitude)
        lon_ref = gps_ifd.get(piexif.GPSIFD.GPSLongitudeRef, b"E")
        lat_ref_s = lat_ref.decode() if isinstance(lat_ref, bytes) else str(lat_ref)
        lon_ref_s = lon_ref.decode() if isinstance(lon_ref, bytes) else str(lon_ref)
        if lat and lon:
            lat_d = _dms_to_decimal(lat, lat_ref_s)
            lon_d = _dms_to_decimal(lon, lon_ref_s)
            if lat_d is not None and lon_d is not None:
                result["gps"] = {"lat": lat_d, "lon": lon_d}
                result["maps_url"] = f"https://maps.google.com/?q={lat_d},{lon_d}"
                summary["gps"] = result["gps"]
                summary["maps_url"] = result["maps_url"]

    result["exif"] = summary or "EXIF present (no parsed fields)"
    return result


def _media_size_bytes(raw) -> int | None:
    """Best-effort size from Message media."""
    if not raw or not raw.media:
        return None
    media = raw.media
    if isinstance(media, MessageMediaDocument) and media.document:
        return getattr(media.document, "size", None)
    if isinstance(media, MessageMediaPhoto):
        return None  # photos are usually small; size unknown upfront
    doc = getattr(media, "document", None)
    if doc is not None:
        return getattr(doc, "size", None)
    return None


def _media_label(raw) -> str:
    media = getattr(raw, "media", None)
    if media is None:
        return "none"
    name = type(media).__name__.replace("MessageMedia", "")
    size = _media_size_bytes(raw)
    if size:
        mb = size / (1024 * 1024)
        return f"{name} ~{mb:.1f} MiB"
    return name


def _is_image_media(media) -> bool:
    if isinstance(media, MessageMediaPhoto):
        return True
    if isinstance(media, MessageMediaDocument):
        mime = (getattr(getattr(media, "document", None), "mime_type", None) or "").lower()
        return mime.startswith("image/")
    return False


async def download_media_from_messages(
    client: TelegramClient,
    messages: list[dict],
    entity,
    output_dir: str | None = None,
    analyze_exif: bool = True,
    max_files: int | None = None,
    max_bytes: int = DEFAULT_MAX_BYTES,
    timeout_s: float = DEFAULT_TIMEOUT_S,
    images_only: bool = False,
) -> list[dict]:
    """Download media attachments with progress, size guard and per-file timeout.

    Why it used to look "stuck": large videos live on another Telegram DC;
    Telethon re-auths silently with no UI. A dropped DC left the await hanging.

    Default ``output_dir`` is the active session/run ``media/`` folder.
    """
    if not output_dir:
        from modules import inv_session

        output_dir = str(inv_session.artifact_dir("media"))
    os.makedirs(output_dir, exist_ok=True)
    results: list[dict] = []
    skipped: list[dict] = []

    # Only messages that actually have media — prefer photos (EXIF/GPS) over huge videos
    candidates = [m for m in messages if m.get("has_media") or m.get("_raw_msg")]
    with_flag = [m for m in candidates if m.get("has_media")]
    pool = with_flag or candidates

    def _photo_first(m: dict) -> tuple:
        raw = m.get("_raw_msg")
        media = getattr(raw, "media", None) if raw is not None else None
        is_img = _is_image_media(media)
        return (0 if is_img else 1, -(m.get("message_id") or 0))

    if images_only:
        filtered = []
        for m in pool:
            raw = m.get("_raw_msg")
            media = getattr(raw, "media", None) if raw is not None else None
            if _is_image_media(media):
                filtered.append(m)
            else:
                skipped.append(
                    {
                        "message_id": m.get("message_id"),
                        "reason": "not_image",
                        "label": _media_label(raw) if raw else "?",
                    }
                )
        pool = filtered

    pool = sorted(pool, key=_photo_first)
    if max_files is not None:
        candidates = pool[: max(0, max_files)]
    else:
        candidates = pool

    if not candidates:
        ui.scan_log("Nessun messaggio con media nel sample")
        return results

    ui.scan_log(
        f"Download fino a {len(candidates)} media "
        f"(skip > {max_bytes // (1024 * 1024)} MiB, timeout {int(timeout_s)}s/file)"
    )

    for idx, item in enumerate(candidates, 1):
        raw = item.get("_raw_msg")
        if raw is None:
            mid = item.get("message_id")
            if mid is None:
                continue
            try:
                raw = await client.get_messages(entity, ids=mid)
            except Exception:
                continue

        if not raw or not raw.media:
            continue

        label = _media_label(raw)
        size = _media_size_bytes(raw)
        mid = item.get("message_id")

        if size is not None and max_bytes > 0 and size > max_bytes:
            mb = size / (1024 * 1024)
            ui.scan_log(
                f"Skip msg {mid} ({label}) — {mb:.1f} MiB > "
                f"{max_bytes // (1024 * 1024)} MiB"
            )
            skipped.append(
                {
                    "message_id": mid,
                    "reason": "too_large",
                    "size": size,
                    "label": label,
                }
            )
            continue

        # Images get a longer timeout — GPS EXIF is the high-value case
        is_imageish = isinstance(raw.media, MessageMediaPhoto) or (
            isinstance(raw.media, MessageMediaDocument)
            and str(getattr(getattr(raw.media, "document", None), "mime_type", "") or "")
            .lower()
            .startswith("image/")
        )
        file_timeout = timeout_s * 1.5 if is_imageish else timeout_s

        ui.progress(f"↓ [{idx}/{len(candidates)}] msg {mid}  {label}")

        path = None
        try:
            path = await asyncio.wait_for(
                client.download_media(raw, file=output_dir),
                timeout=file_timeout,
            )
        except asyncio.TimeoutError:
            ui.scan_log(
                f"Timeout {int(file_timeout)}s su msg {mid} ({label}) — salto"
            )
            skipped.append({"message_id": mid, "reason": "timeout", "label": label})
            continue
        except FloodWaitError as e:
            ui.scan_log(f"FloodWait {e.seconds}s su download msg {mid} — skip")
            skipped.append(
                {"message_id": mid, "reason": f"FloodWait:{e.seconds}s", "label": label}
            )
            continue
        except Exception as e:
            ui.scan_log(f"Download failed msg {mid}: {e}")
            skipped.append({"message_id": mid, "reason": str(e), "label": label})
            continue

        if not path:
            continue

        entry = {
            "message_id": mid,
            "date": item.get("date"),
            "path": path,
            "size": size,
            "label": label,
            "scraped_at": datetime.utcnow().isoformat() + "Z",
        }

        lower = str(path).lower()
        if analyze_exif and lower.endswith((".jpg", ".jpeg", ".tif", ".tiff", ".webp")):
            entry["exif_analysis"] = extract_exif(path)
            gps = (entry["exif_analysis"] or {}).get("maps_url")
            if gps:
                ui.progress(f"GPS found in {path}: {gps}")

        results.append(entry)
        ui.scan_log(f"Saved media → {path}")
        await asyncio.sleep(0.15)

    ui.progress(
        f"Media download complete: {len(results)} files"
        + (f" · skipped {len(skipped)}" if skipped else "")
    )
    return results


def display_media(target: str, results: list[dict], preview: int = 30):
    """Media report — ordered summary + table."""
    ui.report_begin(i18n.t("rpt_media"), subtitle=str(target), kind="media")
    if not results:
        ui.report_notes(["Nessun media da mostrare."])
        ui.report_end()
        return

    with_gps = sum(
        1
        for r in results
        if (r.get("exif_analysis") or {}).get("gps")
        or (r.get("exif_analysis") or {}).get("maps_url")
    )
    with_exif = sum(
        1
        for r in results
        if isinstance((r.get("exif_analysis") or {}).get("exif"), dict)
    )

    ui.report_kv(
        i18n.t("tbl_summary"),
        [
            ("Target", target),
            ("Files", len(results)),
            ("EXIF parsed", with_exif),
            ("GPS", with_gps),
        ],
    )

    table = ui.report_table(
        f"{i18n.t('tbl_media')} ({min(preview, len(results))}/{len(results)})"
    )
    table.add_column("#", style="dim", width=4, justify="right")
    table.add_column(i18n.t("th_msg_id"), style="cyan", width=8)
    table.add_column(i18n.t("th_date"), style="dim", width=20)
    table.add_column(i18n.t("th_path"), style="green")
    table.add_column(i18n.t("th_exif"), style="white")

    for i, r in enumerate(results[:preview], 1):
        exif = r.get("exif_analysis") or {}
        detail = "-"
        if exif.get("maps_url"):
            detail = f"GPS {exif['maps_url']}"
        elif isinstance(exif.get("exif"), dict):
            make = exif["exif"].get("make") or ""
            model = exif["exif"].get("model") or ""
            detail = (f"{make} {model}").strip() or "EXIF ok"
        elif exif.get("exif"):
            detail = str(exif.get("exif"))[:40]
        elif exif.get("error"):
            detail = exif["error"]

        table.add_row(
            str(i),
            str(r.get("message_id", "")),
            str(r.get("date") or "-")[:19],
            str(r.get("path") or "-"),
            detail,
        )

    ui.report_print(table)
    if len(results) > preview:
        ui.report_notes(
            [
                f"… altri {len(results) - preview} file non mostrati "
                "(aumenta --preview o salva JSON)."
            ]
        )
    ui.report_end()
