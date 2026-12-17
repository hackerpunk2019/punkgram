"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Guided investigation wizards + case folders for LE-friendly procedural UX.
Orchestrates existing modules; does not add new Telegram API paths.
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from rich import box
from rich.panel import Panel
from rich.table import Table

import i18n
import ui
import utils
from modules import inv_session
from modules.report_guide import confidence_of, summarize_people

# Investigation workspaces live under output/session/ (active session or new)
CASES_ROOT = inv_session.SESSIONS_ROOT


def _slug(target: str) -> str:
    s = re.sub(r"^https?://", "", (target or "").strip(), flags=re.I)
    s = s.lstrip("@").replace("t.me/", "")
    s = re.sub(r"[^A-Za-z0-9._+-]+", "_", s).strip("_")
    return (s[:60] or "case")


def new_case_dir(target: str, kind: str = "target") -> Path:
    """Create/attach investigation run under the active session in output/session/."""
    path = inv_session.new_investigation_dir(target, kind=kind)
    path.mkdir(parents=True, exist_ok=True)
    return path


def write_manifest(case_dir: Path, manifest: dict) -> Path:
    manifest["updated_at"] = datetime.utcnow().isoformat() + "Z"
    manifest["case_dir"] = str(case_dir)
    path = case_dir / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    # Catalog key artifacts into the owning investigation session
    try:
        sess_root = inv_session.SESSIONS_ROOT.resolve()
        resolved = case_dir.resolve()
        sid = None
        if sess_root in resolved.parents or resolved.parent == sess_root:
            # case_dir is session root or runs/<id> under session
            parts = resolved.relative_to(sess_root).parts
            if parts:
                sid = parts[0]
        if sid and (inv_session.SESSIONS_ROOT / sid / "session.json").exists():
            try:
                rel_man = str(path.relative_to(inv_session.SESSIONS_ROOT / sid))
            except ValueError:
                rel_man = str(path)
            inv_session.catalog_add(
                "manifest",
                rel_man,
                title="Case manifest",
                target=str(manifest.get("target") or ""),
                session_id=sid,
            )
            for key, art in (manifest.get("artifacts") or {}).items():
                if not art:
                    continue
                ap = Path(str(art))
                try:
                    rel = str(ap.resolve().relative_to((inv_session.SESSIONS_ROOT / sid).resolve()))
                except Exception:
                    rel = str(art)
                inv_session.catalog_add(
                    str(key),
                    rel,
                    title=str(key),
                    target=str(manifest.get("target") or ""),
                    session_id=sid,
                )
    except Exception:
        pass
    return path


def list_cases(limit: int = 30) -> list[dict]:
    """List investigation sessions (output/session) — includes migrated legacy cases."""
    inv_session.ensure_root()
    inv_session.migrate_legacy_cases()
    rows = []
    for s in inv_session.list_sessions(limit=limit):
        sid = s["id"]
        root = Path(s["path"])
        man = {}
        mp = root / "manifest.json"
        if mp.exists():
            try:
                man = json.loads(mp.read_text(encoding="utf-8"))
            except Exception:
                man = {}
        # also look in latest run/
        runs = root / "runs"
        if runs.exists():
            for rd in sorted(runs.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
                rman = rd / "manifest.json"
                if rman.exists():
                    try:
                        man = json.loads(rman.read_text(encoding="utf-8"))
                        break
                    except Exception:
                        pass
        cat = inv_session.read_catalog(sid)
        rows.append(
            {
                "dir": str(root),
                "name": s.get("name") or sid,
                "id": sid,
                "active": s.get("active"),
                "target": s.get("target") or man.get("target") or s.get("name") or sid,
                "kind": man.get("kind") or s.get("kind") or "session",
                "created_at": s.get("created_at") or man.get("created_at"),
                "high": man.get("counts", {}).get("high", 0),
                "people": man.get("counts", {}).get("people", 0),
                "reports": s.get("reports") or len(cat.get("reports") or []),
                "graph": man.get("artifacts", {}).get("graph"),
                "dossier_md": man.get("artifacts", {}).get("dossier_md"),
                "steps": man.get("steps") or [],
                "catalog": cat.get("reports") or [],
            }
        )
    return rows


def display_cases(rows: list[dict]) -> None:
    active = inv_session.get_active()
    sub = i18n.t("cases_sub")
    if active:
        sub = f"{sub} · {i18n.t('sess_active_label', name=active.get('name') or active.get('id'))}"
    ui.report_begin(i18n.t("rpt_cases"), subtitle=sub, kind="cases")
    if not rows:
        ui.warn(i18n.t("cases_empty"))
        ui.report_end()
        return
    t = Table(title=i18n.t("tbl_cases"), box=box.ROUNDED)
    t.add_column("#", justify="right", style="dim")
    t.add_column("", width=2)
    t.add_column(i18n.t("th_date"), style="cyan")
    t.add_column(i18n.t("th_target"), style="green")
    t.add_column(i18n.t("th_kind"))
    t.add_column(i18n.t("th_reports"), justify="right")
    t.add_column(i18n.t("th_path"), style="dim")
    for i, r in enumerate(rows, 1):
        mark = "●" if r.get("active") else ""
        t.add_row(
            str(i),
            mark,
            str(r.get("created_at") or "-")[:19],
            str(r.get("target") or "-")[:36],
            str(r.get("kind") or "-"),
            str(r.get("reports") or 0),
            str(r.get("name") or "")[:40],
        )
    ui.console.print(t)
    ui.tip(i18n.t("cases_open_hint"))
    ui.report_end()


def show_case_detail(row: dict) -> None:
    catalog_lines = []
    for e in (row.get("catalog") or [])[:20]:
        catalog_lines.append(
            f"  [{e.get('seq')}] {e.get('kind')} — {e.get('path')}"
        )
    catalog_txt = "\n".join(catalog_lines) if catalog_lines else "  —"
    ui.console.print(
        Panel(
            f"[bold]{row.get('target')}[/bold]"
            f"{'  [green]● ACTIVE[/green]' if row.get('active') else ''}\n"
            f"kind={row.get('kind')}  ·  reports={row.get('reports')}  ·  "
            f"high={row.get('high')}  ·  people={row.get('people')}\n"
            f"dir: {row.get('dir')}\n"
            f"graph: {row.get('graph') or '-'}\n"
            f"dossier: {row.get('dossier_md') or '-'}\n"
            f"steps: {', '.join(row.get('steps') or [])}\n\n"
            f"[bold]{i18n.t('sess_catalog')}[/bold]\n{catalog_txt}",
            title=i18n.t("case_detail"),
            border_style="green",
        )
    )


# ---------------------------------------------------------------------------
# Wizard: known channel / group / user
# ---------------------------------------------------------------------------

async def investigate_known_target(
    client,
    target: str,
    *,
    join_invite: bool = False,
    message_limit: int = 60,
    media_files: int = 4,
    keyword: str | None = None,
    run_pivot: bool | None = None,
) -> dict:
    """Procedural investigation on a known seed. Returns case manifest dict."""
    from modules.channel_intel import display_channel_intel, gather_channel_intel
    from modules.channel_track import build_fingerprint, display_fingerprint, save_fingerprint
    from modules.graph_export import maybe_export_graph
    from modules.media import display_media, download_media_from_messages
    from modules.members import display_members, scrape_members
    from modules.messages import display_messages, scrape_messages, serializable_messages
    from modules.people_hunt import display_people_hunt, gather_people_hunt
    from modules.profile import display_profile, lookup_target
    from modules.watchlist import watchlist_from_person
    from client import resolve_entity, username_flood_remaining
    from telethon.errors import FloodWaitError

    created = datetime.utcnow().isoformat() + "Z"
    case_dir = new_case_dir(target, kind="target")
    artifacts: dict = {}
    steps: list[str] = []
    notes: list[str] = []
    people: list[dict] = []
    members: list[dict] = []
    profile: dict = {}
    intel: dict = {}
    ph_report: dict = {}

    ui.section(i18n.t("inv_known_title"), i18n.t("inv_known_sub"))
    ui.case_begin(target=target, case_dir=str(case_dir), label=i18n.t("case_ctx_label"))

    def _abort_case(reason: str, *, surface: str = "unresolved") -> dict:
        notes.append(reason)
        ui.err(reason)
        rem = username_flood_remaining()
        if rem > 0:
            ui.tip(
                i18n.t(
                    "inv_abort_flood_tip",
                    minutes=max(1, rem // 60),
                    seconds=rem,
                )
            )
        else:
            ui.tip(i18n.t("inv_abort_resolve_tip"))
        manifest = _build_manifest(
            target, "target", created, surface, steps, notes, artifacts, people, members
        )
        write_manifest(case_dir, manifest)
        ui.warn(i18n.t("inv_case_aborted", path=str(case_dir)))
        ui.case_set_artifacts(artifacts)
        ui.case_end(summary=i18n.t("inv_case_aborted", path=str(case_dir)))
        return manifest

    # 1) Profile
    ui.scan_begin(f"[1/7] {i18n.t('inv_step_profile')}")
    try:
        profile = await lookup_target(client, target, join_invite=join_invite)
    except FloodWaitError as e:
        notes.append(f"profile: FloodWaitError({getattr(e, 'seconds', '?')}s)")
        ui.err(notes[-1])
        profile = {}
    except Exception as e:
        notes.append(f"profile: {type(e).__name__}: {e}")
        ui.err(notes[-1])
        profile = {}
    ui.scan_end()
    if profile:
        display_profile(profile)
        p_path = case_dir / "01_profile.json"
        p_path.write_text(json.dumps(profile, indent=2, ensure_ascii=False, default=str))
        artifacts["profile"] = str(p_path)
        steps.append("profile")
        try:
            await utils.save_profile_db(profile)
        except Exception:
            pass

    # No seed resolved → stop (avoid FloodWait storms + empty REPORT spam)
    if not profile:
        rem = username_flood_remaining()
        if rem > 0:
            return _abort_case(
                i18n.t(
                    "inv_abort_flood",
                    target=target,
                    seconds=rem,
                    minutes=max(1, rem // 60),
                ),
                surface="floodwait",
            )
        return _abort_case(
            i18n.t("inv_abort_no_seed", target=target),
            surface="unresolved",
        )

    et = (profile.get("entity_type") or "").lower()
    is_user = et in ("user", "bot")
    # Detect channel surface from profile / entity
    broadcast = False
    megagroup = False
    if not is_user and profile:
        # Prefer profile fields; resolve only if needed (uses cooldown / dialog)
        broadcast = et == "channel" or bool(profile.get("broadcast"))
        megagroup = "mega" in et or bool(profile.get("megagroup"))
        if not broadcast and not megagroup:
            try:
                ent = await resolve_entity(client, target, join_invite=False)
                broadcast = bool(getattr(ent, "broadcast", False))
                megagroup = bool(getattr(ent, "megagroup", False))
            except FloodWaitError:
                broadcast = et == "channel"
            except Exception:
                broadcast = et == "channel"

    surface = "user" if is_user else ("megagroup" if megagroup else ("broadcast" if broadcast else "group"))
    ui.ok(i18n.t("inv_surface", surface=surface))

    # USER path — profile + geo + optional common-chats pivot seeds
    if is_user:
        uid = profile.get("id")
        uname = profile.get("username")
        person = {
            "id": uid,
            "username": uname if uname not in (None, "None", "-", "") else None,
            "first_name": profile.get("first_name"),
            "last_name": profile.get("last_name"),
            "about": profile.get("bio"),
            "role": "bot" if profile.get("is_bot") else "user",
            "is_bot": profile.get("is_bot"),
            "membership": "confirmed",
            "sources": ["profile"],
        }
        people = [person]
        if people and not people[0].get("is_bot"):
            try:
                await watchlist_from_person(
                    people[0], context_target=target, source="investigation", why="known user"
                )
                steps.append("watchlist")
            except Exception as e:
                notes.append(f"watchlist: {e}")

        # Geo / GPS (profile photo EXIF + nationality≈)
        try:
            from modules.geo_intel import build_geo_intel, display_geo_intel

            geo_rep = build_geo_intel(
                target=target, profile=profile, people=people, members=[]
            )
            try:
                from modules.geo_intel import enrich_geo_with_nearby

                await enrich_geo_with_nearby(client, geo_rep)
            except Exception as e:
                notes.append(f"geo_nearby: {type(e).__name__}: {e}")
            display_geo_intel(geo_rep)
            gpath = case_dir / "07_geo_intel.json"
            gpath.write_text(json.dumps(geo_rep, indent=2, ensure_ascii=False, default=str))
            artifacts["geo_intel"] = str(gpath)
            steps.append("geo_intel")
        except Exception as e:
            notes.append(f"geo_intel: {type(e).__name__}: {e}")

        # Phone OSINT when the number is visible (privacy allowed it)
        phone = profile.get("phone")
        if phone and phone not in ("hidden", "-", "", "None"):
            try:
                from modules.phone_osint import display_phone_osint, gather_phone_osint

                ph_osint = await gather_phone_osint(client, phone, use_import=False)
                display_phone_osint(ph_osint)
                pop = case_dir / "09_phone_osint.json"
                pop.write_text(json.dumps(ph_osint, indent=2, ensure_ascii=False, default=str))
                artifacts["phone_osint"] = str(pop)
                steps.append("phone_osint")
            except Exception as e:
                notes.append(f"phone_osint: {type(e).__name__}: {e}")

        # Common chats → light channel intel on top seeds (optional)
        commons = list(profile.get("common_chats") or [])
        if commons and ui.prompt_yes_no(i18n.t("inv_offer_common_chats"), default=True):
            await _investigate_common_chats(
                client, case_dir, artifacts, notes, steps, commons, limit=3
            )

        _finalize_graph_people(case_dir, artifacts, target, profile, people, ph_report)
        if await _offer_and_run_pivot(
            case_dir, artifacts, people, run_pivot=run_pivot, limit=3
        ):
            steps.append("pivot")
        manifest = _build_manifest(
            target, "target", created, surface, steps, notes, artifacts, people, members
        )
        write_manifest(case_dir, manifest)
        ui.ok(i18n.t("inv_case_saved", path=str(case_dir)))
        ui.case_set_artifacts(artifacts)
        ui.case_end(summary=i18n.t("inv_case_saved", path=str(case_dir)))
        return manifest

    # MEGAGROUP → members (still run intel+people after)
    if megagroup or (not broadcast and not is_user):
        ui.scan_begin(f"[2/7] {i18n.t('inv_step_members')}")
        try:
            members = await scrape_members(
                client, target, max_members=200, join_invite=join_invite
            )
        except Exception as e:
            notes.append(f"members: {type(e).__name__}: {e}")
            ui.err(notes[-1])
        ui.scan_end()
        if members:
            try:
                from modules.geo_intel import enrich_people_geo

                enrich_people_geo(members)
            except Exception:
                pass
            display_members(target, members, preview=30)
            m_path = case_dir / "02_members.json"
            m_path.write_text(json.dumps(members, indent=2, ensure_ascii=False, default=str))
            artifacts["members"] = str(m_path)
            steps.append("members")
            try:
                await utils.save_members_db(members)
            except Exception:
                pass
            for m in members:
                if m.get("is_bot"):
                    continue
                if m.get("role") in ("creator", "admin"):
                    try:
                        await watchlist_from_person(
                            m, context_target=target, source="members", why=f"staff on {target}"
                        )
                    except Exception:
                        pass
                    people.append(
                        {
                            **m,
                            "membership": "confirmed",
                            "sources": m.get("sources") or ["members"],
                        }
                    )
            steps.append("watchlist")

    # ALWAYS for channels/groups: intel + people-hunt (even if members OK)
    ui.scan_begin(f"[3/7] {i18n.t('inv_step_intel')}")
    intel = None
    try:
        intel = await gather_channel_intel(
            client,
            target,
            join_invite=join_invite,
            message_limit=message_limit,
            linked_member_limit=100,
        )
    except Exception as e:
        notes.append(f"intel: {type(e).__name__}: {e}")
    ui.scan_end()
    if intel:
        display_channel_intel(intel)
        i_path = case_dir / "03_channel_intel.json"
        i_path.write_text(json.dumps(intel, indent=2, ensure_ascii=False, default=str))
        artifacts["channel_intel"] = str(i_path)
        steps.append("channel_intel")
        g = maybe_export_graph(intel, i_path)
        if g:
            artifacts["graph_intel"] = str(g)
        # Follow linked discussion with a second people-hunt seed (optional light)
        linked = intel.get("linked_discussion") or {}
        linked_id = linked.get("id")
        linked_un = linked.get("username")
        if linked_id or linked_un:
            notes.append(
                f"linked_discussion: id={linked_id} @{linked_un or '-'} "
                f"members_recovered={len(linked.get('members') or [])}"
            )

    # Alphabet only on megagroup (broadcast GetParticipants alphabet = FloodWait bait)
    use_alphabet = bool(megagroup and not broadcast)
    ui.scan_begin(f"[4/7] {i18n.t('inv_step_people')}")
    try:
        ph_report = await gather_people_hunt(
            client,
            target,
            join_invite=join_invite,
            message_limit=message_limit,
            alphabet=use_alphabet,
            enrich=True,
            advanced=True,
        )
    except Exception as e:
        notes.append(f"people-hunt: {type(e).__name__}: {e}")
        ph_report = {}
    ui.scan_end()
    if ph_report:
        display_people_hunt(ph_report)
        hunted = list(ph_report.get("people") or [])
        # Merge with staff already collected from members
        by_id = {p.get("id"): dict(p) for p in people if p.get("id") is not None}
        for p in hunted:
            pid = p.get("id")
            if pid is None:
                continue
            if pid in by_id:
                srcs = list(by_id[pid].get("sources") or [])
                for s in p.get("sources") or []:
                    if s not in srcs:
                        srcs.append(s)
                by_id[pid].update({k: v for k, v in p.items() if v not in (None, "", [])})
                by_id[pid]["sources"] = srcs
            else:
                by_id[pid] = dict(p)
        people = list(by_id.values())
        ph_path = case_dir / "04_people_hunt.json"
        ph_path.write_text(json.dumps(ph_report, indent=2, ensure_ascii=False, default=str))
        artifacts["people_hunt"] = str(ph_path)
        steps.append("people_hunt")
        try:
            from modules.people_hunt.engine import export_forwards_edgelist_csv

            edge_path = export_forwards_edgelist_csv(
                ph_report, case_dir / "04_forwards_edgelist.csv"
            )
            if edge_path:
                artifacts["forwards_edgelist"] = edge_path
        except Exception as e:
            notes.append(f"forwards_edgelist: {type(e).__name__}: {e}")
        g = maybe_export_graph(ph_report, ph_path)
        if g:
            artifacts["graph"] = str(g)
        for p in people:
            if p.get("is_bot"):
                continue
            if confidence_of(p) == "high" or p.get("membership") == "confirmed" or p.get("role") in (
                "creator",
                "admin",
            ):
                try:
                    await watchlist_from_person(
                        p,
                        context_target=target,
                        source="people-hunt",
                        why=f"investigation {target}",
                    )
                except Exception:
                    pass
        steps.append("watchlist")

    # Graph from people aggregated so far (megagroup staff / people-hunt)
    if people and not artifacts.get("graph"):
        try:
            from modules.graph_export import maybe_export_graph

            fake = {
                "queried_target": target,
                "channel": {
                    "id": profile.get("id"),
                    "title": profile.get("title"),
                    "username": profile.get("username")
                    if profile.get("username") not in (None, "None")
                    else None,
                    "broadcast": broadcast,
                    "megagroup": megagroup,
                },
                "people": people,
                "api_status": (ph_report or {}).get("api_status") or {},
                "invite_peek": {},
                "forwards": (ph_report or {}).get("forwards") or {},
                "homonym_replies": (ph_report or {}).get("homonym_replies") or {},
            }
            ph_path = case_dir / "04_people_agg.json"
            ph_path.write_text(json.dumps(fake, indent=2, ensure_ascii=False, default=str))
            artifacts["people"] = str(ph_path)
            g = maybe_export_graph(fake, ph_path)
            if g:
                artifacts["graph"] = str(g)
        except Exception as e:
            notes.append(f"graph: {type(e).__name__}: {e}")

    # Messages + media (short) — optional keyword filter (same as ADVANCED → MESSAGES)
    if keyword is None:
        keyword = ui.prompt_str(
            i18n.t("inv_msg_keyword"),
            default="",
            empty_hint=ui.guide(i18n.t("empty_none")),
        ) or None
    ui.scan_begin(f"[5/7] {i18n.t('inv_step_content')}")
    msgs: list = []
    media_res: list = []
    try:
        msgs = await scrape_messages(
            client,
            target,
            keyword=keyword,
            limit=min(40, message_limit),
            join_invite=join_invite,
        )
        entity = await resolve_entity(client, target, join_invite=False)
        media_dir = inv_session.ensure_layout(case_dir) / "media"
        media_dir.mkdir(exist_ok=True)
        media_res = await download_media_from_messages(
            client,
            msgs,
            entity,
            output_dir=str(media_dir),
            analyze_exif=True,
            max_files=media_files,
            max_bytes=12 * 1024 * 1024,
            timeout_s=60,
            images_only=True,
        )
    except Exception as e:
        notes.append(f"content: {type(e).__name__}: {e}")
    ui.scan_end()
    # Always surface profile avatar inside the media report when present
    avatar = (profile or {}).get("profile_photo_media") or (profile or {}).get("profile_photo")
    if avatar and avatar not in ("-", "", None):
        from pathlib import Path as _P

        ap = _P(str(avatar))
        if ap.exists():
            media_res = [
                {
                    "message_id": None,
                    "date": None,
                    "path": str(ap),
                    "size": ap.stat().st_size if ap.is_file() else None,
                    "label": "Profile photo",
                    "kind": "profile_photo",
                    "scraped_at": created,
                    "exif_analysis": (profile or {}).get("profile_photo_exif"),
                }
            ] + list(media_res or [])
    if msgs:
        display_messages(target, msgs, preview=8)
        msg_path = case_dir / "05_messages.json"
        payload = {
            "target": target,
            "keyword": keyword,
            "count": len(msgs),
            "messages": serializable_messages(msgs),
        }
        msg_path.write_text(json.dumps(payload, indent=2, ensure_ascii=False, default=str))
        artifacts["messages"] = str(msg_path)
        steps.append("messages")
    if media_res:
        display_media(target, media_res, preview=10)
        media_path = case_dir / "05_media.json"
        media_path.write_text(json.dumps(media_res, indent=2, ensure_ascii=False, default=str))
        artifacts["media"] = str(media_path)
        steps.append("media")

    # Track fingerprint
    ui.scan_begin(f"[6/7] {i18n.t('inv_step_track')}")
    fp = None
    try:
        fp = await build_fingerprint(
            client, target, message_sample=12, labels=["investigation"]
        )
        await save_fingerprint(fp, source="investigation")
    except Exception as e:
        notes.append(f"track: {type(e).__name__}: {e}")
    ui.scan_end()
    if fp:
        display_fingerprint(fp)
        fp_path = case_dir / "06_track.json"
        fp_path.write_text(json.dumps(fp, indent=2, ensure_ascii=False, default=str))
        artifacts["track"] = str(fp_path)
        steps.append("track")

    # Geo / GPS / content-IP aggregate (after content so EXIF + pins + text IPs exist)
    ui.scan_begin(f"[7/7] {i18n.t('inv_step_geo')}")
    try:
        from modules.geo_intel import build_geo_intel, display_geo_intel

        ch_for_geo = (intel or {}).get("channel") if intel else None
        geo_rep = build_geo_intel(
            target=target,
            profile=profile,
            channel=ch_for_geo,
            people=people,
            members=members,
            messages=msgs,
            media_results=media_res,
        )
        try:
            from modules.geo_intel import enrich_geo_with_nearby

            await enrich_geo_with_nearby(client, geo_rep)
        except Exception as e:
            notes.append(f"geo_nearby: {type(e).__name__}: {e}")
        display_geo_intel(geo_rep)
        gpath = case_dir / "07_geo_intel.json"
        gpath.write_text(json.dumps(geo_rep, indent=2, ensure_ascii=False, default=str))
        artifacts["geo_intel"] = str(gpath)
        steps.append("geo_intel")
        # rewrite members JSON with geo_* if enriched
        if members and artifacts.get("members"):
            Path(artifacts["members"]).write_text(
                json.dumps(members, indent=2, ensure_ascii=False, default=str)
            )
    except Exception as e:
        notes.append(f"geo_intel: {type(e).__name__}: {e}")
    ui.scan_end()

    # Dossier-ish summary md
    counts = summarize_people(people)
    md = case_dir / "dossier.md"
    md.write_text(
        _case_markdown(target, surface, steps, counts, notes, artifacts),
        encoding="utf-8",
    )
    artifacts["dossier_md"] = str(md)

    # PDF + STIX-lite (Pro base export)
    try:
        from modules.pdf_export import export_dossier_pdf, export_stix_lite

        fwd_n = None
        if artifacts.get("graph"):
            try:
                gpath = Path(artifacts["graph"])
                candidates = [
                    gpath.with_suffix(".graph.json"),
                    Path(str(gpath).replace("_graph.html", "_graph.graph.json")),
                    gpath.with_suffix(".json"),
                ]
                for gj in candidates:
                    if gj.exists():
                        gdata = json.loads(gj.read_text(encoding="utf-8"))
                        fwd_n = (gdata.get("stats") or {}).get("forward_chain_channels")
                        break
            except Exception:
                fwd_n = None
        pdf_path = export_dossier_pdf(
            md,
            title=f"PunkGram dossier — {target}",
            meta={"target": target, "created_at": created, "forward_chain_channels": fwd_n},
        )
        artifacts["dossier_pdf"] = str(pdf_path)
        stix_path = export_stix_lite(
            people or [],
            dest=case_dir / "dossier_stix_lite.json",
            target=target,
        )
        artifacts["stix_lite"] = str(stix_path)
        steps.append("pdf_export")
    except Exception as e:
        notes.append(f"pdf_export: {type(e).__name__}: {e}")

    if await _offer_and_run_pivot(
        case_dir, artifacts, people, run_pivot=run_pivot, limit=3
    ):
        steps.append("pivot")

    manifest = _build_manifest(
        target, "target", created, surface, steps, notes, artifacts, people, members
    )
    write_manifest(case_dir, manifest)
    ui.ok(i18n.t("inv_case_saved", path=str(case_dir)))
    ui.case_set_artifacts(artifacts)
    ui.case_end(summary=i18n.t("inv_case_saved", path=str(case_dir)))
    return manifest


async def _investigate_common_chats(
    client,
    case_dir: Path,
    artifacts: dict,
    notes: list,
    steps: list,
    commons: list[dict],
    *,
    limit: int = 3,
) -> None:
    """Light follow-up on a user's common chats (geo + short intel)."""
    from modules.channel_geo import apply_geo_to_channel, format_geo_label
    from modules.channel_intel import gather_channel_intel
    from modules.profile import lookup_target

    rows: list[dict] = []
    for ch in commons[:limit]:
        seed = f"@{ch['username']}" if ch.get("username") else str(ch.get("id") or "")
        if not seed:
            continue
        row = {
            "seed": seed,
            "id": ch.get("id"),
            "title": ch.get("title"),
            "username": ch.get("username"),
            "megagroup": ch.get("megagroup"),
            "broadcast": ch.get("broadcast"),
        }
        apply_geo_to_channel(row)
        try:
            prof = await lookup_target(client, seed, join_invite=False)
            if prof:
                row["profile_id"] = prof.get("id")
                row["participants"] = prof.get("participants_count")
                row["title"] = prof.get("title") or row.get("title")
                row["about"] = prof.get("description") or prof.get("bio")
                un = prof.get("username")
                if un not in (None, "None", ""):
                    row["username"] = un
                apply_geo_to_channel(row)
        except Exception as e:
            row["profile_error"] = f"{type(e).__name__}: {e}"
        try:
            intel = await gather_channel_intel(
                client, seed, join_invite=False, message_limit=25, linked_member_limit=40
            )
            if intel:
                row["intel_notes"] = (intel.get("notes") or [])[:3]
                ich = intel.get("channel") or {}
                if ich.get("geo") and ich.get("geo") != "UNK":
                    row["geo"] = ich.get("geo")
                    row["geo_label"] = ich.get("geo_label") or format_geo_label(ich)
                    row["geo_confidence"] = ich.get("geo_confidence")
        except Exception as e:
            row["intel_error"] = f"{type(e).__name__}: {e}"
        row["geo_label"] = format_geo_label(row)
        rows.append(row)

    if not rows:
        return
    ui.report_begin(i18n.t("rpt_common_follow"), kind="intel")
    t = ui.report_table(i18n.t("tbl_common_follow"))
    t.add_column("#", style="dim", justify="right", width=4)
    t.add_column(i18n.t("th_geo"), width=4, justify="center")
    t.add_column(i18n.t("th_id"), style="cyan")
    t.add_column(i18n.t("th_title"))
    t.add_column("@", style="green")
    for i, r in enumerate(rows, 1):
        t.add_row(
            str(i),
            str(r.get("geo") or "?"),
            str(r.get("id") or "-"),
            str(r.get("title") or "-")[:36],
            f"@{r['username']}" if r.get("username") else "-",
        )
    ui.report_print(t)
    ui.report_end()
    out = case_dir / "01b_common_chats.json"
    out.write_text(json.dumps(rows, indent=2, ensure_ascii=False, default=str))
    artifacts["common_chats"] = str(out)
    steps.append("common_chats")


def _finalize_graph_people(case_dir, artifacts, target, profile, people, ph_report):
    from modules.graph_export import maybe_export_graph

    fake = {
        "queried_target": target,
        "channel": {
            "id": profile.get("id"),
            "title": profile.get("title") or profile.get("first_name"),
            "username": profile.get("username") if profile.get("username") != "None" else None,
            "broadcast": False,
            "megagroup": False,
        },
        "people": people,
        "api_status": {},
        "invite_peek": {},
    }
    path = case_dir / "04_people.json"
    path.write_text(json.dumps(fake, indent=2, ensure_ascii=False, default=str))
    artifacts["people"] = str(path)
    g = maybe_export_graph(fake, path)
    if g:
        artifacts["graph"] = str(g)


def _collect_pivot_usernames(
    people: list[dict],
    *,
    limit: int = 3,
) -> tuple[list[str], str]:
    """Pick @ for Sherlock/Maigret/Holehe.

    Tier 1: high/medium confidence or confirmed membership (membership-grade).
    Tier 2 fallback: any non-bot with a public @ — soft leads (contacts_search /
    homonym) still have handles worth pivoting even when membership is unproven.

    Returns (usernames, tier) where tier is "high_medium" | "soft" | "none".
    """
    from modules.username_extractor import normalize_username

    def _add(bucket: list[str], person: dict) -> None:
        if person.get("is_bot"):
            return
        u = normalize_username(person.get("username"))
        if u and u not in bucket:
            bucket.append(u)

    strong: list[str] = []
    soft: list[str] = []
    for p in people or []:
        conf = confidence_of(p)
        if conf in ("high", "medium") or p.get("membership") == "confirmed":
            _add(strong, p)
        else:
            _add(soft, p)
        if len(strong) >= limit:
            break

    if strong:
        return strong[:limit], "high_medium"
    if soft:
        return soft[:limit], "soft"
    return [], "none"


async def _offer_and_run_pivot(
    case_dir: Path,
    artifacts: dict,
    people: list[dict],
    *,
    run_pivot: bool | None,
    limit: int = 3,
) -> bool:
    """Prompt only when @ exist; run pivot; return True if artifact written."""
    names, tier = _collect_pivot_usernames(people, limit=limit)
    if not names:
        if run_pivot is True:
            ui.warn(i18n.t("pivot_no_usernames"))
        return False

    shown = ", ".join(f"@{u}" for u in names)
    if run_pivot is None:
        key = "inv_offer_pivot_soft" if tier == "soft" else "inv_offer_pivot"
        run_pivot = ui.prompt_yes_no(
            i18n.t(key, n=len(names), names=shown),
            default=False,
        )
    if not run_pivot:
        return False
    if tier == "soft":
        ui.tip(i18n.t("pivot_soft_tip", names=shown))
    return await _maybe_pivot(case_dir, artifacts, people, limit=limit, names=names)


async def _maybe_pivot(
    case_dir: Path,
    artifacts: dict,
    people: list[dict],
    limit: int = 3,
    names: list[str] | None = None,
) -> bool:
    from modules.sherlock_pivot import (
        display_pivot,
        export_pivot_csv,
        run_unified_batch,
        summarise_pivot,
        tools_status,
    )

    if not any(tools_status().values()):
        ui.warn(i18n.t("pivot_tools_missing"))
        ui.tip(i18n.t("pivot_tools_install"))
        return False
    if names is None:
        names, _tier = _collect_pivot_usernames(people, limit=limit)
    if not names:
        ui.warn(i18n.t("pivot_no_usernames"))
        return False
    ui.scan_begin(f"Pivot S+M+H × {len(names)} ({', '.join('@'+u for u in names)})")
    results = await run_unified_batch(
        names, guess_emails=True, concurrency=1, delay=0.5, timeout=45, maigret_top=40
    )
    ui.scan_end()
    display_pivot(results)
    summary = summarise_pivot(results)
    out = {
        "scraped_at": datetime.utcnow().isoformat() + "Z",
        "tool": "sherlock+maigret+holehe+advanced",
        "tools_status": tools_status(),
        "usernames": names,
        "results": results,
        "summary": summary,
    }
    j = case_dir / "08_pivot.json"
    j.write_text(json.dumps(out, indent=2, ensure_ascii=False, default=str))
    export_pivot_csv(summary, case_dir / "08_pivot.csv")
    artifacts["pivot"] = str(j)
    artifacts["pivot_csv"] = str(case_dir / "08_pivot.csv")
    return True


def _build_manifest(target, kind, created, surface, steps, notes, artifacts, people, members):
    counts = summarize_people(people)
    return {
        "target": target,
        "kind": kind,
        "surface": surface,
        "created_at": created,
        "steps": steps,
        "notes": notes,
        "artifacts": artifacts,
        "counts": {
            "people": counts.get("total", 0),
            "high": counts.get("high", 0),
            "medium": counts.get("medium", 0),
            "low": counts.get("low", 0),
            "confirmed": counts.get("confirmed", 0),
            "members": len(members or []),
        },
    }


def _case_markdown(target, surface, steps, counts, notes, artifacts) -> str:
    lines = [
        f"# Caso PunkGram — {target}",
        "",
        f"- superficie: `{surface}`",
        f"- passi: {', '.join(steps)}",
        f"- persone: {counts.get('total', 0)} (alta {counts.get('high', 0)} / media {counts.get('medium', 0)})",
        "",
        "## Artefatti",
    ]
    for k, v in (artifacts or {}).items():
        lines.append(f"- **{k}**: `{v}`")
    lines += ["", "## Note"]
    for n in notes or ["—"]:
        lines.append(f"- {n}")
    lines += [
        "",
        "## Come leggere",
        i18n.t("howto_people"),
        "",
        f"→ {i18n.t('howto_people_next')}",
    ]
    return "\n".join(lines) + "\n"


# ---------------------------------------------------------------------------
# Wizard: discovery / chain into a case
# ---------------------------------------------------------------------------

async def investigate_discovery(
    client,
    *,
    pack: str = "fraud",
    pick: int = 2,
    deep: bool = True,
    max_queries: int = 6,
    images_only: bool = True,
) -> dict:
    from modules.osint_chain import run_osint_chain

    case_dir = new_case_dir(pack, kind="discovery")
    ui.section(i18n.t("inv_disc_title"), i18n.t("inv_disc_sub"))
    ui.case_begin(
        target=f"pack:{pack}",
        case_dir=str(case_dir),
        label=i18n.t("case_ctx_label"),
    )
    report = await run_osint_chain(
        client,
        pack=pack,
        max_queries=max_queries,
        deep=deep,
        pick=pick,
        target=None,
        message_limit=80,
        max_members=200,
        media_files=8,
        images_only=images_only,
        out_dir=str(case_dir),
    )
    # Aggregate counts from dossiers
    high = sum(len(d.get("humans_high") or []) for d in report.get("dossiers") or [])
    people_n = sum(len(d.get("humans") or []) for d in report.get("dossiers") or [])
    artifacts = {
        "chain_report": str(case_dir / "chain_report.json"),
        "graph": str(case_dir / "chain_report.html")
        if (case_dir / "chain_report.html").exists()
        else str(case_dir / "chain_report_graph.html")
        if (case_dir / "chain_report_graph.html").exists()
        else None,
    }
    # find dossier md
    for p in case_dir.glob("dossier_*.md"):
        artifacts["dossier_md"] = str(p)
        break
    for p in case_dir.glob("*graph*.html"):
        artifacts["graph"] = str(p)
        break
    manifest = {
        "target": f"pack:{pack}",
        "kind": "discovery",
        "surface": "multi",
        "created_at": datetime.utcnow().isoformat() + "Z",
        "steps": ["cybercrime", "chain", "dossier", "watchlist"],
        "notes": report.get("notes") or [],
        "artifacts": {k: v for k, v in artifacts.items() if v},
        "counts": {"people": people_n, "high": high, "medium": 0, "low": 0, "confirmed": 0, "members": 0},
        "pack": pack,
        "entries": len(report.get("entries") or []),
    }
    write_manifest(case_dir, manifest)
    ui.ok(i18n.t("inv_case_saved", path=str(case_dir)))
    ui.case_set_artifacts(artifacts)
    ui.case_end(summary=i18n.t("inv_case_saved", path=str(case_dir)))
    return manifest
