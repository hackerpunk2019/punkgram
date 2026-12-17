"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Non-interactive OSINT chain:
  cybercrime discovery → pick best target → members → people-hunt →
  channel-intel → profile (admins/humans) → media EXIF/GPS → dossier export.
"""
from __future__ import annotations

import json
from datetime import datetime
from pathlib import Path

import i18n
import ui
from client import resolve_entity
from modules.channel_intel import gather_channel_intel
from modules.cybercrime import discover_cybercrime
from modules.media import download_media_from_messages
from modules.members import scrape_members
from modules.messages import scrape_messages
from modules.people_hunt import gather_people_hunt
from modules.profile import lookup_target


def _is_monoforum(ch: dict) -> bool:
    return bool(ch.get("monoforum"))


def _is_enumerable_surface(ch: dict) -> bool:
    """True megagroup usable for GetParticipants (excludes Telegram monoforum)."""
    if _is_monoforum(ch):
        return False
    if "enumerable" in ch:
        return bool(ch.get("enumerable"))
    return bool(ch.get("megagroup"))


def _pick_targets(channels: list[dict], limit: int = 3) -> list[dict]:
    """Prefer enumerable megagroup; skip monoforum (or remap to linked broadcast)."""
    by_id = {c.get("id"): c for c in channels if c.get("id") is not None}
    out: list[dict] = []
    seen: set[int] = set()

    def _add(ch: dict) -> None:
        cid = ch.get("id")
        if cid is None or cid in seen:
            return
        seen.add(cid)
        out.append(ch)

    # 1) Real megagroups first (discovery rank already prefers them)
    for ch in channels:
        if not ch.get("id"):
            continue
        if _is_enumerable_surface(ch):
            _add(ch)
        if len(out) >= limit:
            return out

    # 2) Non-monoforum broadcasts / channels (people-hunt / linked path)
    for ch in channels:
        if not ch.get("id") or _is_monoforum(ch):
            continue
        # If this channel only appeared as monoforum sibling, prefer parent broadcast
        _add(ch)
        if len(out) >= limit:
            return out

    # 3) Monoforum → remap to linked parent broadcast when known in the hit list
    for ch in channels:
        if not _is_monoforum(ch):
            continue
        parent_id = ch.get("linked_monoforum_id")
        parent = by_id.get(parent_id) if parent_id else None
        if parent and not _is_monoforum(parent):
            _add(parent)
        if len(out) >= limit:
            break
    return out


def _target_ref(ch: dict) -> str:
    if ch.get("username"):
        return f"@{ch['username']}"
    return str(ch.get("id"))


def _person_confidence(person: dict) -> str:
    from modules.report_guide import confidence_of

    return confidence_of(person)


def build_dossier(entry: dict) -> dict:
    """Compact operator dossier from a chain entry."""
    humans = [
        p
        for p in (entry.get("people") or []) + (entry.get("members") or [])
        if not p.get("is_bot")
    ]
    # dedupe
    seen: set[int] = set()
    uniq = []
    for h in humans:
        hid = h.get("id")
        if not hid or hid in seen:
            continue
        seen.add(hid)
        h = {**h, "confidence": _person_confidence(h)}
        uniq.append(h)
    uniq.sort(
        key=lambda m: (
            {"high": 0, "medium": 1, "low": 2}.get(m.get("confidence"), 9),
            0 if m.get("role") in ("creator", "admin") else 1,
        )
    )

    return {
        "target": entry.get("target"),
        "channel": (entry.get("intel") or {}).get("channel") or entry.get("channel"),
        "staff": [
            m
            for m in (entry.get("members") or [])
            if m.get("role") in ("creator", "admin")
        ],
        "humans": uniq[:40],
        "humans_high": [h for h in uniq if h.get("confidence") == "high"][:20],
        "profiles": entry.get("profiles") or [],
        "pivots": (entry.get("intel") or {}).get("pivots") or [],
        "gps": entry.get("gps_hits") or [],
        "phones": [
            p
            for p in (entry.get("profiles") or [])
            if p.get("phone") and p.get("phone") not in ("hidden", "-", None, "")
        ],
        "notes": entry.get("notes") or [],
        "scraped_at": entry.get("scraped_at"),
    }


def export_dossier(dossier: dict, path: str | Path) -> Path:
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(dossier, indent=2, ensure_ascii=False, default=str))

    md = path.with_suffix(".md")
    ch = dossier.get("channel") or {}
    ch_title = ch.get("title") if isinstance(ch, dict) else ch
    lines = [
        f"# Dossier operatore — {dossier.get('target')}",
        "",
        "> Guida rapida: priorità agli utenti **ALTA** / confermati nel canale. "
        "MEDIA = pista utile. BASSA = da verificare. "
        "Apri il file `*_graph.html` per il grafo visuale.",
        "",
        f"- scraped_at: `{dossier.get('scraped_at')}`",
        f"- canale: `{ch_title}`",
        f"- iscritti≈: **{(ch.get('participants_count') if isinstance(ch, dict) else None) or '?'}**",
        f"- nazionalità≈: **{(ch.get('geo_label') if isinstance(ch, dict) else None) or (ch.get('geo') if isinstance(ch, dict) else None) or '?'}**",
        f"- staff (admin/owner): **{len(dossier.get('staff') or [])}**",
        f"- umani aggregati: **{len(dossier.get('humans') or [])}** "
        f"(alta confidenza: **{len(dossier.get('humans_high') or [])}**)",
        f"- telefoni esposti: **{len(dossier.get('phones') or [])}**",
        f"- hit GPS: **{len(dossier.get('gps') or [])}**",
        "",
        "## Cosa significa",
        "",
        "- **Staff** = owner/admin se la lista è esposta.",
        "- **Humans** = persone trovate via path alternate (mention, peek, forward…).",
        "- **Confidenza ALTA** = da monitorare subito (watchlist).",
        "",
        "## Staff",
    ]
    for s in dossier.get("staff") or []:
        lines.append(
            f"- `{s.get('role')}` id=`{s.get('id')}` "
            f"@{s.get('username') or '-'} {s.get('first_name') or ''}"
        )
    lines += ["", "## Umani / operatori (per confidenza)"]
    for h in (dossier.get("humans") or [])[:30]:
        lines.append(
            f"- **[{h.get('confidence') or '?'}]** id=`{h.get('id')}` @{h.get('username') or '-'} "
            f"ruolo={h.get('role')} membership={h.get('membership') or '-'} "
            f"fonti={h.get('sources') or h.get('source')}"
        )
    lines += ["", "## Profili"]
    for p in dossier.get("profiles") or []:
        lines.append(
            f"- {p.get('handle')} phone=`{p.get('phone')}` "
            f"last={p.get('last_seen')} bio={(p.get('bio') or '')[:80]!r}"
        )
    lines += ["", "## Pivot"]
    for piv in (dossier.get("pivots") or [])[:20]:
        lines.append(f"- {piv.get('kind')}: {piv.get('value')}")
    lines += ["", "## GPS"]
    for g in dossier.get("gps") or []:
        lines.append(f"- {g}")
    lines += ["", "## Note"]
    for n in dossier.get("notes") or []:
        lines.append(f"- {n}")
    md.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return path


async def run_osint_chain(
    client,
    *,
    pack: str = "fraud",
    max_queries: int = 6,
    deep: bool = True,
    pick: int = 2,
    target: str | None = None,
    message_limit: int = 80,
    max_members: int = 200,
    media_files: int = 8,
    images_only: bool = True,
    out_dir: str | None = None,
) -> dict:
    """Full non-interactive chain. Returns aggregate report."""
    from modules import inv_session

    if not out_dir:
        out = inv_session.ensure_layout(inv_session.workspace_root()) / "files" / "osint_chain"
    else:
        out = Path(out_dir)
        # Fold any non-session path into the active session tree
        try:
            out.resolve().relative_to(inv_session.SESSIONS_ROOT.resolve())
        except Exception:
            out = inv_session.ensure_layout(inv_session.workspace_root()) / "files" / "osint_chain"
    out.mkdir(parents=True, exist_ok=True)
    scraped_at = datetime.utcnow().isoformat() + "Z"
    report: dict = {
        "scraped_at": scraped_at,
        "pack": pack,
        "discovery": {},
        "entries": [],
        "dossiers": [],
    }

    targets: list[str] = []
    picked_by_ref: dict[str, dict] = {}
    if target:
        targets = [target]
    else:
        ui.progress(f"CHAIN cybercrime pack={pack} deep={deep}")
        disc = await discover_cybercrime(
            client,
            pack=pack,
            max_queries=max_queries,
            deep=deep,
            use_posts=False,
            fingerprint=True,
        )
        report["discovery"] = {
            "channels": len(disc.get("channels") or []),
            "noise": disc.get("filtered_noise"),
            "raw": disc.get("raw_hits_total"),
            "top": [
                {
                    "id": c.get("id"),
                    "username": c.get("username"),
                    "title": c.get("title"),
                    "megagroup": c.get("megagroup"),
                    "participants_count": c.get("participants_count"),
                    "geo": c.get("geo"),
                    "geo_label": c.get("geo_label"),
                    "osint_score": c.get("osint_score"),
                }
                for c in (disc.get("channels") or [])[:10]
            ],
        }
        (out / "discovery.json").write_text(
            json.dumps(disc, indent=2, ensure_ascii=False, default=str)
        )
        # On-screen channel table (same as Advanced → Cybercrime)
        ui.scan_end()
        from modules.cybercrime import display_cybercrime

        display_cybercrime(disc)
        picked = _pick_targets(disc.get("channels") or [], limit=pick)
        targets = [_target_ref(c) for c in picked]
        picked_by_ref = {_target_ref(c): c for c in picked}
        if not targets:
            report["notes"] = ["Nessun target dalla discovery."]
            return report
        ui.progress(f"CHAIN picked → {', '.join(targets)}")

    for t in targets:
        ui.progress(f"CHAIN target {t}")
        seed_ch = picked_by_ref.get(t) or {}
        entry: dict = {
            "target": t,
            "scraped_at": scraped_at,
            "channel": {
                "id": seed_ch.get("id"),
                "username": seed_ch.get("username"),
                "title": seed_ch.get("title"),
                "participants_count": seed_ch.get("participants_count"),
                "megagroup": seed_ch.get("megagroup"),
                "broadcast": seed_ch.get("broadcast"),
                "geo": seed_ch.get("geo"),
                "geo_label": seed_ch.get("geo_label"),
                "about": seed_ch.get("about"),
            }
            if seed_ch
            else {},
            "members": [],
            "people": [],
            "intel": {},
            "profiles": [],
            "gps_hits": [],
            "notes": [],
        }

        try:
            mem = await scrape_members(client, t, max_members=max_members, join_invite=False)
            entry["members"] = mem
        except Exception as e:
            entry["notes"].append(f"members: {type(e).__name__}: {e}")

        try:
            ph = await gather_people_hunt(
                client,
                t,
                join_invite=False,
                message_limit=message_limit,
                alphabet=False,
                enrich=True,
                advanced=True,
            )
            entry["people"] = ph.get("people") or []
            entry["notes"].extend(ph.get("notes") or [])
            entry["api_status"] = ph.get("api_status")
        except Exception as e:
            entry["notes"].append(f"people-hunt: {type(e).__name__}: {e}")

        try:
            intel = await gather_channel_intel(
                client,
                t,
                join_invite=False,
                message_limit=message_limit,
                linked_member_limit=100,
            )
            entry["intel"] = {
                "channel": intel.get("channel"),
                "pivots": intel.get("resolved_pivots") or intel.get("about_pivots"),
                "linked": intel.get("linked_discussion"),
                "notes": intel.get("notes"),
            }
            # Prefer intel full count when present
            ich = intel.get("channel") or {}
            if isinstance(ich, dict) and ich.get("participants_count") is not None:
                entry.setdefault("channel", {})["participants_count"] = ich[
                    "participants_count"
                ]
                for k in ("id", "username", "title", "megagroup", "broadcast"):
                    if ich.get(k) is not None:
                        entry["channel"][k] = ich.get(k)
        except Exception as e:
            entry["notes"].append(f"intel: {type(e).__name__}: {e}")

        # Profiles: human staff + confirmed people + pivots users
        to_profile: list[str] = []
        for m in entry["members"]:
            if m.get("is_bot"):
                continue
            # Always profile staff; sample a few regular members without username noise
            if m.get("role") in ("creator", "admin") or (
                m.get("username") and len(to_profile) < 6
            ):
                to_profile.append(
                    f"@{m['username']}" if m.get("username") else str(m.get("id"))
                )
        for p in entry["people"]:
            if p.get("is_bot"):
                continue
            if p.get("membership") == "confirmed" or p.get("role") in ("creator", "admin"):
                to_profile.append(
                    f"@{p['username']}" if p.get("username") else str(p.get("id"))
                )
        for piv in (entry.get("intel") or {}).get("pivots") or []:
            if piv.get("kind") in ("mention", "username", "bot_deeplink") and piv.get(
                "username"
            ):
                to_profile.append(f"@{piv['username'].lstrip('@')}")

        seen_h: set[str] = set()
        for handle in to_profile:
            if not handle or handle in seen_h or handle == "None":
                continue
            seen_h.add(handle)
            if len(seen_h) > 12:
                break
            try:
                prof = await lookup_target(client, handle, join_invite=False)
                if not prof:
                    continue
                entry["profiles"].append(
                    {
                        "handle": handle,
                        "id": prof.get("id"),
                        "phone": prof.get("phone"),
                        "username": prof.get("username"),
                        "bio": prof.get("bio") or prof.get("description"),
                        "last_seen": prof.get("last_seen"),
                        "common_chats_count": prof.get("common_chats_count"),
                        "profile_photo": prof.get("profile_photo"),
                        "photo_gps": (prof.get("profile_photo_exif") or {}).get("maps_url"),
                    }
                )
                if (prof.get("profile_photo_exif") or {}).get("maps_url"):
                    entry["gps_hits"].append(
                        {
                            "source": "profile_photo",
                            "handle": handle,
                            "maps": prof["profile_photo_exif"]["maps_url"],
                        }
                    )
            except Exception as e:
                entry["notes"].append(f"profile {handle}: {type(e).__name__}: {e}")

        # Media GPS on channel
        try:
            entity = await resolve_entity(client, t, join_invite=False)
            msgs = await scrape_messages(client, t, limit=message_limit, join_invite=False)
            media_dir = out / f"media_{t.lstrip('@').replace('/', '_')}"
            results = await download_media_from_messages(
                client,
                msgs,
                entity,
                output_dir=str(media_dir),
                analyze_exif=True,
                max_files=media_files,
                max_bytes=12 * 1024 * 1024,
                timeout_s=90,
                images_only=images_only,
            )
            entry["media_files"] = len(results)
            for r in results:
                ex = r.get("exif_analysis") or {}
                if ex.get("maps_url") or ex.get("gps"):
                    entry["gps_hits"].append(
                        {
                            "source": "channel_media",
                            "path": r.get("path"),
                            "maps": ex.get("maps_url"),
                            "gps": ex.get("gps"),
                            "msg": r.get("message_id"),
                        }
                    )
        except Exception as e:
            entry["notes"].append(f"media: {type(e).__name__}: {e}")

        # Persist high-confidence operators to watchlist
        try:
            from modules.watchlist import watchlist_from_person

            for m in entry.get("members") or []:
                if m.get("is_bot"):
                    continue
                if m.get("role") in ("creator", "admin"):
                    await watchlist_from_person(
                        m, context_target=t, source="members", why=f"staff on {t}"
                    )
            for p in entry.get("people") or []:
                if p.get("is_bot"):
                    continue
                if p.get("membership") == "confirmed" or p.get("role") in (
                    "creator",
                    "admin",
                ):
                    await watchlist_from_person(
                        p, context_target=t, source="people-hunt", why=f"confirmed on {t}"
                    )
            for piv in (entry.get("intel") or {}).get("pivots") or []:
                res = piv.get("resolved") or {}
                if res.get("type") == "User" and res.get("id") and not res.get("bot"):
                    await watchlist_from_person(
                        {
                            "id": res["id"],
                            "username": res.get("username"),
                            "first_name": res.get("title") or "",
                            "source": "pivot",
                            "role": "user",
                        },
                        context_target=t,
                        source="intel-pivot",
                        why=f"pivot {piv.get('kind')} {piv.get('value')}",
                    )
        except Exception as e:
            entry["notes"].append(f"watchlist: {type(e).__name__}: {e}")

        dossier = build_dossier(entry)
        slug = t.lstrip("@").replace("/", "_")[:60] or "target"
        export_dossier(dossier, out / f"dossier_{slug}.json")
        report["entries"].append(entry)
        report["dossiers"].append(dossier)

    chain_json = out / "chain_report.json"
    chain_json.write_text(
        json.dumps(report, indent=2, ensure_ascii=False, default=str)
    )
    try:
        from modules.graph_export import maybe_export_graph
        from modules.report_guide import print_howto

        print_howto("chain")
        maybe_export_graph(report, chain_json)
    except Exception as e:
        ui.tip(f"graph export skipped: {type(e).__name__}: {e}")

    ui.report_begin(i18n.t("rpt_chain"), kind="chain")
    ui.report_kv(
        i18n.t("tbl_summary"),
        [
            ("pack", pack),
            ("targets", len(report.get("entries") or [])),
            ("dossiers", len(report.get("dossiers") or [])),
            ("out", str(out)),
        ],
    )
    dt = ui.report_table(i18n.t("tbl_chain_dossiers"))
    dt.add_column("#", style="dim", width=3, justify="right", no_wrap=True)
    dt.add_column(i18n.t("th_geo"), style="bold bright_green", width=4, justify="center", no_wrap=True)
    dt.add_column(i18n.t("th_target"), style="cyan", no_wrap=True, max_width=22)
    dt.add_column(i18n.t("th_members"), justify="right", style="bright_green", width=8, no_wrap=True)
    dt.add_column("staff", justify="right", width=5, no_wrap=True)
    dt.add_column("humans", justify="right", width=6, no_wrap=True)
    dt.add_column("HIGH", justify="right", style="bright_green", width=4, no_wrap=True)
    dt.add_column("phones", justify="right", width=6, no_wrap=True)
    dt.add_column("gps", justify="right", width=3, no_wrap=True)
    for i, d in enumerate(report.get("dossiers") or [], 1):
        ch = d.get("channel") if isinstance(d.get("channel"), dict) else {}
        n_mem = ch.get("participants_count") if ch else None
        geo_code = ch.get("geo") if ch else None
        # fallback: discovery top / entry channel
        if n_mem is None or not geo_code or geo_code == "UNK":
            for top in (report.get("discovery") or {}).get("top") or []:
                tu = f"@{top.get('username')}" if top.get("username") else None
                if tu and tu == d.get("target"):
                    if n_mem is None:
                        n_mem = top.get("participants_count")
                    if not geo_code or geo_code == "UNK":
                        geo_code = top.get("geo")
                    break
        if ch and (not geo_code or geo_code == "UNK"):
            try:
                from modules.channel_geo import apply_geo_to_channel

                apply_geo_to_channel(ch)
                geo_code = ch.get("geo")
            except Exception:
                pass
        geo_cell = (
            f"[bold bright_green]{geo_code}[/bold bright_green]"
            if geo_code and geo_code != "UNK"
            else "[dim]?[/dim]"
        )
        dt.add_row(
            str(i),
            geo_cell,
            str(d.get("target") or "?"),
            str(n_mem) if n_mem is not None else "?",
            str(len(d.get("staff") or [])),
            str(len(d.get("humans") or [])),
            str(len(d.get("humans_high") or [])),
            str(len(d.get("phones") or [])),
            str(len(d.get("gps") or [])),
        )
    if dt.row_count:
        ui.report_print(dt)
    ui.report_end()
    ui.ok(f"Chain saved → {ui.path_link(out)}")

    # Case manifest when writing under a session / investigation run
    try:
        if "cases" in out.parts:
            from modules.investigation import write_manifest

            high = sum(len(d.get("humans_high") or []) for d in report.get("dossiers") or [])
            people_n = sum(len(d.get("humans") or []) for d in report.get("dossiers") or [])
            artifacts = {"chain_report": str(chain_json)}
            for p in out.glob("dossier_*.md"):
                artifacts["dossier_md"] = str(p)
                break
            for p in list(out.glob("*graph*.html")) + list(out.glob("chain_report.html")):
                artifacts["graph"] = str(p)
                break
            write_manifest(
                out,
                {
                    "target": target or f"pack:{pack}",
                    "kind": "chain",
                    "surface": "multi",
                    "created_at": scraped_at,
                    "steps": ["cybercrime", "chain", "dossier", "watchlist"],
                    "notes": report.get("notes") or [],
                    "artifacts": artifacts,
                    "counts": {
                        "people": people_n,
                        "high": high,
                        "medium": 0,
                        "low": 0,
                        "confirmed": 0,
                        "members": 0,
                    },
                    "pack": pack,
                    "entries": len(report.get("entries") or []),
                },
            )
    except Exception as e:
        ui.tip(f"case manifest skipped: {type(e).__name__}: {e}")

    return report
