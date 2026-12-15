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
from modules.report_guide import confidence_of, summarize_people

CASES_ROOT = Path("output/cases")


def _slug(target: str) -> str:
    s = re.sub(r"^https?://", "", (target or "").strip(), flags=re.I)
    s = s.lstrip("@").replace("t.me/", "")
    s = re.sub(r"[^A-Za-z0-9._+-]+", "_", s).strip("_")
    return (s[:60] or "case")


def new_case_dir(target: str, kind: str = "target") -> Path:
    CASES_ROOT.mkdir(parents=True, exist_ok=True)
    stamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    path = CASES_ROOT / f"{kind}_{_slug(target)}_{stamp}"
    path.mkdir(parents=True, exist_ok=True)
    return path


def write_manifest(case_dir: Path, manifest: dict) -> Path:
    manifest = {
        **manifest,
        "updated_at": datetime.utcnow().isoformat() + "Z",
        "case_dir": str(case_dir),
    }
    path = case_dir / "manifest.json"
    path.write_text(json.dumps(manifest, indent=2, ensure_ascii=False, default=str), encoding="utf-8")
    return path


def list_cases(limit: int = 30) -> list[dict]:
    if not CASES_ROOT.exists():
        return []
    rows = []
    for d in sorted(CASES_ROOT.iterdir(), key=lambda p: p.stat().st_mtime, reverse=True):
        if not d.is_dir():
            continue
        man = d / "manifest.json"
        data = {}
        if man.exists():
            try:
                data = json.loads(man.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        rows.append(
            {
                "dir": str(d),
                "name": d.name,
                "target": data.get("target") or d.name,
                "kind": data.get("kind") or "?",
                "created_at": data.get("created_at") or data.get("updated_at"),
                "high": data.get("counts", {}).get("high", 0),
                "people": data.get("counts", {}).get("people", 0),
                "graph": data.get("artifacts", {}).get("graph"),
                "dossier_md": data.get("artifacts", {}).get("dossier_md"),
                "steps": data.get("steps") or [],
            }
        )
        if len(rows) >= limit:
            break
    return rows


def display_cases(rows: list[dict]) -> None:
    ui.report_begin(i18n.t("rpt_cases"), subtitle=i18n.t("cases_sub"), kind="cases")
    if not rows:
        ui.warn(i18n.t("cases_empty"))
        ui.report_end()
        return
    t = Table(title=i18n.t("tbl_cases"), box=box.ROUNDED)
    t.add_column("#", justify="right", style="dim")
    t.add_column(i18n.t("th_date"), style="cyan")
    t.add_column(i18n.t("th_target"), style="green")
    t.add_column(i18n.t("th_kind"))
    t.add_column(i18n.t("th_high"), justify="right")
    t.add_column(i18n.t("th_path"), style="dim")
    for i, r in enumerate(rows, 1):
        t.add_row(
            str(i),
            str(r.get("created_at") or "-")[:19],
            str(r.get("target") or "-")[:36],
            str(r.get("kind") or "-"),
            str(r.get("high") or 0),
            str(r.get("name") or "")[:40],
        )
    ui.console.print(t)
    ui.tip(i18n.t("cases_open_hint"))
    ui.report_end()


def show_case_detail(row: dict) -> None:
    ui.console.print(
        Panel(
            f"[bold]{row.get('target')}[/bold]\n"
            f"kind={row.get('kind')}  ·  high={row.get('high')}  ·  people={row.get('people')}\n"
            f"dir: {row.get('dir')}\n"
            f"graph: {row.get('graph') or '-'}\n"
            f"dossier: {row.get('dossier_md') or '-'}\n"
            f"steps: {', '.join(row.get('steps') or [])}",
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
    from client import resolve_entity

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
    ui.console.print(
        Panel(
            f"[bold]{i18n.t('inv_doing')}[/bold]\n{i18n.t('inv_known_doing')}\n\n"
            f"[cyan]→ {i18n.t('inv_known_next_intro')}[/cyan]",
            title=i18n.t("howto_report_title"),
            border_style="bright_blue",
        )
    )
    ui.case_begin(target=target, case_dir=str(case_dir), label=i18n.t("case_ctx_label"))

    # 1) Profile
    ui.step(1, 6, i18n.t("inv_step_profile"))
    try:
        profile = await lookup_target(client, target, join_invite=join_invite)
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
    except Exception as e:
        notes.append(f"profile: {type(e).__name__}: {e}")
        ui.err(notes[-1])

    et = (profile.get("entity_type") or "").lower()
    is_user = et in ("user", "bot")
    # Detect channel surface from profile / entity
    broadcast = False
    megagroup = False
    if not is_user and profile:
        # lightweight classify via resolve
        try:
            ent = await resolve_entity(client, target, join_invite=False)
            broadcast = bool(getattr(ent, "broadcast", False))
            megagroup = bool(getattr(ent, "megagroup", False))
        except Exception:
            broadcast = et == "channel"

    surface = "user" if is_user else ("megagroup" if megagroup else ("broadcast" if broadcast else "group"))
    ui.ok(i18n.t("inv_surface", surface=surface))

    # USER path
    if is_user:
        uid = profile.get("id")
        uname = profile.get("username")
        if uname and uname not in ("None", "-", ""):
            people = [
                {
                    "id": uid,
                    "username": uname if uname != "None" else None,
                    "first_name": profile.get("first_name"),
                    "last_name": profile.get("last_name"),
                    "role": "bot" if profile.get("is_bot") else "user",
                    "is_bot": profile.get("is_bot"),
                    "membership": "confirmed",
                    "sources": ["profile"],
                }
            ]
        if people and not people[0].get("is_bot"):
            try:
                await watchlist_from_person(
                    people[0], context_target=target, source="investigation", why="known user"
                )
                steps.append("watchlist")
            except Exception as e:
                notes.append(f"watchlist: {e}")
        # optional messages N/A for user card
        _finalize_graph_people(case_dir, artifacts, target, profile, people, ph_report)
        if run_pivot is None:
            run_pivot = ui.prompt_yes_no(i18n.t("inv_offer_pivot"), default=False)
        if run_pivot and people:
            await _maybe_pivot(case_dir, artifacts, people, limit=3)
            steps.append("pivot")
        manifest = _build_manifest(
            target, "target", created, surface, steps, notes, artifacts, people, members
        )
        write_manifest(case_dir, manifest)
        ui.ok(i18n.t("inv_case_saved", path=str(case_dir)))
        ui.case_end(summary=i18n.t("inv_case_saved", path=str(case_dir)))
        return manifest

    # MEGAGROUP → members
    if megagroup or (not broadcast and not is_user):
        ui.step(2, 6, i18n.t("inv_step_members"))
        try:
            members = await scrape_members(
                client, target, max_members=200, join_invite=join_invite
            )
            display_members(target, members, preview=30)
            m_path = case_dir / "02_members.json"
            m_path.write_text(json.dumps(members, indent=2, ensure_ascii=False, default=str))
            artifacts["members"] = str(m_path)
            steps.append("members")
            if members:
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
                    people.append({**m, "membership": "confirmed", "sources": m.get("sources") or ["members"]})
            steps.append("watchlist")
        except Exception as e:
            notes.append(f"members: {type(e).__name__}: {e}")
            ui.err(notes[-1])
            # fall through to intel/people if empty
            if not members:
                broadcast = True

    # BROADCAST / hidden → intel + people-hunt
    if broadcast or not members:
        ui.step(3, 6, i18n.t("inv_step_intel"))
        try:
            intel = await gather_channel_intel(
                client,
                target,
                join_invite=join_invite,
                message_limit=message_limit,
                linked_member_limit=100,
            )
            display_channel_intel(intel)
            i_path = case_dir / "03_channel_intel.json"
            i_path.write_text(json.dumps(intel, indent=2, ensure_ascii=False, default=str))
            artifacts["channel_intel"] = str(i_path)
            steps.append("channel_intel")
            g = maybe_export_graph(intel, i_path)
            if g:
                artifacts["graph_intel"] = str(g)
                ui.ok(i18n.t("graph_saved", path=str(g)))
        except Exception as e:
            notes.append(f"intel: {type(e).__name__}: {e}")

        ui.step(4, 6, i18n.t("inv_step_people"))
        try:
            ph_report = await gather_people_hunt(
                client,
                target,
                join_invite=join_invite,
                message_limit=message_limit,
                alphabet=False,
                enrich=True,
                advanced=True,
            )
            display_people_hunt(ph_report)
            people = list(ph_report.get("people") or [])
            ph_path = case_dir / "04_people_hunt.json"
            ph_path.write_text(json.dumps(ph_report, indent=2, ensure_ascii=False, default=str))
            artifacts["people_hunt"] = str(ph_path)
            steps.append("people_hunt")
            g = maybe_export_graph(ph_report, ph_path)
            if g:
                artifacts["graph"] = str(g)
                ui.ok(i18n.t("graph_saved", path=str(g)))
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
        except Exception as e:
            notes.append(f"people-hunt: {type(e).__name__}: {e}")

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
                ui.ok(i18n.t("graph_saved", path=str(g)))
        except Exception as e:
            notes.append(f"graph: {type(e).__name__}: {e}")

    # Messages + media (short)
    ui.step(5, 6, i18n.t("inv_step_content"))
    try:
        msgs = await scrape_messages(
            client, target, limit=min(40, message_limit), join_invite=join_invite
        )
        display_messages(target, msgs, preview=8)
        msg_path = case_dir / "05_messages.json"
        msg_path.write_text(
            json.dumps(serializable_messages(msgs), indent=2, ensure_ascii=False, default=str)
        )
        artifacts["messages"] = str(msg_path)
        steps.append("messages")
        entity = await resolve_entity(client, target, join_invite=False)
        media_dir = case_dir / "media"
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
        if media_res:
            display_media(target, media_res, preview=10)
            media_path = case_dir / "05_media.json"
            media_path.write_text(json.dumps(media_res, indent=2, ensure_ascii=False, default=str))
            artifacts["media"] = str(media_path)
            steps.append("media")
    except Exception as e:
        notes.append(f"content: {type(e).__name__}: {e}")

    # Track fingerprint
    ui.step(6, 6, i18n.t("inv_step_track"))
    try:
        fp = await build_fingerprint(
            client, target, message_sample=12, labels=["investigation"]
        )
        await save_fingerprint(fp, source="investigation")
        display_fingerprint(fp)
        fp_path = case_dir / "06_track.json"
        fp_path.write_text(json.dumps(fp, indent=2, ensure_ascii=False, default=str))
        artifacts["track"] = str(fp_path)
        steps.append("track")
    except Exception as e:
        notes.append(f"track: {type(e).__name__}: {e}")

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

    if run_pivot is None:
        run_pivot = ui.prompt_yes_no(i18n.t("inv_offer_pivot"), default=False)
    if run_pivot:
        await _maybe_pivot(case_dir, artifacts, people, limit=3)
        steps.append("pivot")

    manifest = _build_manifest(
        target, "target", created, surface, steps, notes, artifacts, people, members
    )
    write_manifest(case_dir, manifest)
    ui.ok(i18n.t("inv_case_saved", path=str(case_dir)))
    if artifacts.get("graph"):
        ui.tip(i18n.t("open_graph_hint") + f" → {artifacts['graph']}")
    ui.case_end(summary=i18n.t("inv_case_saved", path=str(case_dir)))
    return manifest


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


async def _maybe_pivot(case_dir: Path, artifacts: dict, people: list[dict], limit: int = 3):
    from modules.sherlock_pivot import (
        display_pivot,
        export_pivot_csv,
        find_sherlock,
        run_sherlock_batch,
        summarise_pivot,
    )
    from modules.username_extractor import normalize_username

    if not find_sherlock():
        ui.warn(i18n.t("pivot_sherlock_missing"))
        return
    names = []
    for p in people:
        if p.get("is_bot"):
            continue
        if confidence_of(p) not in ("high", "medium") and p.get("membership") != "confirmed":
            continue
        u = normalize_username(p.get("username"))
        if u and u not in names:
            names.append(u)
        if len(names) >= limit:
            break
    if not names:
        ui.warn(i18n.t("pivot_no_usernames"))
        return
    ui.progress(f"Sherlock pivot × {len(names)}")
    results = await run_sherlock_batch(names, concurrency=1, delay=0.5, timeout=45)
    display_pivot(results)
    summary = summarise_pivot(results)
    out = {
        "scraped_at": datetime.utcnow().isoformat() + "Z",
        "tool": "sherlock",
        "results": results,
        "summary": summary,
    }
    j = case_dir / "07_pivot.json"
    j.write_text(json.dumps(out, indent=2, ensure_ascii=False, default=str))
    export_pivot_csv(summary, case_dir / "07_pivot.csv")
    artifacts["pivot"] = str(j)
    artifacts["pivot_csv"] = str(case_dir / "07_pivot.csv")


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
    ui.case_end(summary=i18n.t("inv_case_saved", path=str(case_dir)))
    return manifest
