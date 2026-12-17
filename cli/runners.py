"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Async investigation runners shared by CLI commands and interactive menu.
"""
from __future__ import annotations

import asyncio
from datetime import datetime
from pathlib import Path

import click

import i18n
import ui
import utils
from cli.slug import safe_target_slug
from client import get_client, start_client

# Menu sets True so Telethon stays connected across investigations.
_CLIENT_KEEPALIVE = False
# Sticky event loop — Telethon forbids reconnecting the same client on a new loop
# (asyncio.run() creates a fresh loop each call → "event loop must not change").
_MENU_LOOP: asyncio.AbstractEventLoop | None = None


def set_client_keepalive(enabled: bool) -> None:
    global _CLIENT_KEEPALIVE
    _CLIENT_KEEPALIVE = bool(enabled)


def ensure_menu_loop() -> asyncio.AbstractEventLoop:
    """One event loop for the whole interactive menu session."""
    global _MENU_LOOP
    if _MENU_LOOP is None or _MENU_LOOP.is_closed():
        _MENU_LOOP = asyncio.new_event_loop()
    asyncio.set_event_loop(_MENU_LOOP)
    return _MENU_LOOP


def run_async(coro):
    """Run a coroutine — sticky loop when menu keepalive is on, else asyncio.run."""
    if _CLIENT_KEEPALIVE:
        loop = ensure_menu_loop()
        return loop.run_until_complete(coro)
    return asyncio.run(coro)


def close_menu_loop() -> None:
    global _MENU_LOOP
    if _MENU_LOOP is not None and not _MENU_LOOP.is_closed():
        try:
            _MENU_LOOP.close()
        except Exception:
            pass
    _MENU_LOOP = None
    try:
        asyncio.set_event_loop(asyncio.new_event_loop())
    except Exception:
        pass


async def _run_track_purge():
    from modules.channel_track import purge_polluted_fingerprints

    ui.banner()
    ui.section(i18n.t("act_track_purge"), "Rimuove FP spurii cybercrime→drugs")
    await utils.init_db()
    scrub = await purge_polluted_fingerprints()
    removed = scrub.get("removed") or []
    ui.ok(f"Rimossi {len(removed)} · mantenuti {scrub.get('kept', 0)}")
    for r in removed[:20]:
        ui.info(f"  − id={r.get('channel_id')} {(r.get('title') or '')[:40]} labels={r.get('labels')}")
    if not removed:
        ui.info("Nessun fingerprint spurio da rimuovere.")


async def _offer_monitor_pivot(*, limit: int = 3) -> None:
    """After watch-hunt: offer pivot only when @ exist (prefer medium+, else soft)."""
    from modules.username_extractor import extract_usernames

    await utils.init_db()
    strong = await extract_usernames(
        min_confidence="medium",
        limit=limit,
        include_bots=False,
        include_watchlist=True,
    )
    soft: list[dict] = []
    if not strong:
        soft = await extract_usernames(
            min_confidence="low",
            limit=limit,
            include_bots=False,
            include_watchlist=True,
        )
    rows = strong or soft
    names = [r["username"] for r in rows if r.get("username")]
    if not names:
        ui.tip(i18n.t("pivot_no_usernames"))
        return
    shown = ", ".join(f"@{u}" for u in names)
    key = "inv_offer_pivot" if strong else "inv_offer_pivot_soft"
    if not ui.prompt_yes_no(i18n.t(key, n=len(names), names=shown), default=False):
        return
    if soft and not strong:
        ui.tip(i18n.t("pivot_soft_tip", names=shown))
    await _run_pivot(
        tool="all",
        source=None,
        usernames=names,
        json_paths=[],
        limit=limit,
        min_confidence="low",
        include_bots=False,
        concurrency=1,
        delay=1.0,
        timeout=60,
        nsfw=False,
        output=None,
        force_save=True,
        no_save=False,
        extract_only=False,
    )


async def _run_pivot(
    *,
    tool: str,
    source,
    usernames: list[str],
    json_paths: list[str],
    limit: int,
    min_confidence: str,
    include_bots: bool,
    concurrency: int,
    delay: float,
    timeout: int,
    nsfw: bool,
    output,
    force_save,
    no_save,
    extract_only: bool,
):
    from modules.sherlock_pivot import (
        display_pivot,
        export_pivot_csv,
        run_sherlock_batch,
        run_unified_batch,
        summarise_pivot,
        tools_status,
    )
    from modules.username_extractor import (
        display_extracted,
        export_usernames_txt,
        extract_usernames,
        normalize_username,
    )

    ui.banner()
    ui.section(i18n.t("act_pivot"), i18n.t("pivot_sub"))
    ui.tip(i18n.t("howto_pivot"))

    await utils.init_db()

    rows = []
    if usernames:
        for u in usernames:
            nu = normalize_username(u)
            if nu:
                rows.append(
                    {
                        "username": nu,
                        "confidence": "high",
                        "sources": ["cli"],
                        "source_count": 1,
                        "contexts": [],
                    }
                )
    else:
        ui.step(1, 3 if not extract_only else 2, "Extract usernames")
        rows = await extract_usernames(
            source_filter=source,
            min_confidence=min_confidence,
            limit=limit,
            include_bots=include_bots,
            # When pivoting a specific report, don't flood with whole watchlist
            include_watchlist=not bool(json_paths),
            json_paths=json_paths or None,
        )

    display_extracted(rows)
    if not rows:
        return

    stamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
    from modules import inv_session

    out_dir = inv_session.artifact_dir("pivot")
    txt_path = out_dir / f"usernames_{stamp}.txt"
    export_usernames_txt(rows, txt_path)
    ui.ok(i18n.t("pivot_usernames_saved", path=str(txt_path)))

    if extract_only:
        payload = {"scraped_at": datetime.utcnow().isoformat() + "Z", "usernames": rows}
        ui.maybe_save_json(
            payload,
            str(out_dir / f"usernames_{stamp}.json"),
            output=output,
            force_save=True if force_save or output else True,
            no_save=no_save,
        )
        return

    tool_l = (tool or "all").lower()
    names = [r["username"] for r in rows]

    if tool_l in ("all", "unified", "smh"):
        ui.step(2, 3, f"Pivot Sherlock+Maigret+Holehe × {len(rows)}")
        results = await run_unified_batch(
            names,
            guess_emails=True,
            concurrency=concurrency,
            delay=delay,
            timeout=timeout,
            nsfw=nsfw,
            maigret_top=50,
        )
        report_tool = "sherlock+maigret+holehe+advanced"
    elif tool_l == "sherlock":
        st = tools_status()
        if not st.get("sherlock"):
            ui.err(i18n.t("pivot_sherlock_missing"))
            ui.tip(i18n.t("pivot_tools_install"))
            return
        ui.step(2, 3, f"Sherlock × {len(rows)}")
        results = await run_sherlock_batch(
            names,
            concurrency=concurrency,
            delay=delay,
            timeout=timeout,
            nsfw=nsfw,
        )
        report_tool = "sherlock"
    else:
        ui.err(f"Tool non supportato: {tool} (usa: all|sherlock)")
        return

    display_pivot(results)

    summary = summarise_pivot(results)
    report = {
        "scraped_at": datetime.utcnow().isoformat() + "Z",
        "tool": report_tool,
        "tools_status": tools_status(),
        "source_filter": source,
        "usernames_extracted": rows,
        "results": results,
        "summary": summary,
    }
    default_json = str(out_dir / f"pivot_results_{stamp}.json")
    # Pivot results are the deliverable — save by default unless --no-save
    do_save = not no_save
    saved = False
    if do_save:
        saved = ui.maybe_save_json(
            report,
            default_json,
            output=output,
            force_save=True,
            no_save=False,
        )
        json_path = Path(output or default_json)
        csv_path = export_pivot_csv(summary, json_path.with_suffix(".csv"))
        ui.ok(i18n.t("pivot_csv_saved", path=str(csv_path)))
    elif force_save or output:
        saved = ui.maybe_save_json(
            report,
            default_json,
            output=output,
            force_save=force_save,
            no_save=no_save,
        )


async def _run_cybercrime(
    pack,
    extra,
    max_queries,
    fingerprint,
    use_global,
    output,
    force_save,
    no_save,
    use_posts=True,
    use_hashtag=True,
    use_web=True,
    use_about=True,
    deep=False,
):
    from modules.cybercrime import discover_cybercrime, display_cybercrime
    from modules.input_gate import require_int, require_pack

    pack = require_pack(pack)
    max_queries = require_int(max_queries, field="max_queries", minimum=1, maximum=40)

    ui.banner()
    ui.section(
        i18n.t("act_cybercrime"),
        f"pack={pack}  ·  max_queries={max_queries}  ·  fingerprint={fingerprint}  ·  "
        f"posts={use_posts} hashtag={use_hashtag} web={use_web} about={use_about}  ·  "
        f"deep={deep}",
    )
    await utils.init_db()

    async def work(client):
        ui.step(1, 2, "Multi-API keyword discovery" + (" + DEEP" if deep else ""))
        return await discover_cybercrime(
            client,
            pack=pack,
            extra_queries=extra or None,
            use_global=use_global,
            use_posts=use_posts,
            use_hashtag=use_hashtag,
            use_web=use_web,
            use_about=use_about,
            deep=deep,
            max_queries=max_queries,
            fingerprint=fingerprint,
        )

    report = await _with_client(work)
    display_cybercrime(report)
    ui.maybe_save_json(
        report,
        f"output/cybercrime_{pack}.json",
        output=output,
        force_save=force_save,
        no_save=no_save,
    )


async def _run_osint_chain(
    pack,
    max_queries,
    deep,
    pick,
    target,
    message_limit,
    max_members,
    media_files,
    images_only,
    out_dir,
):
    from modules.osint_chain import run_osint_chain

    ui.banner()
    ui.section(i18n.t("sec_osint_chain"), i18n.t("sec_chain_zero"))
    ui.tip(
        "Phone hidden = atteso senza numero in rubrica. "
        "GPS solo se EXIF presente su foto (video/doc di solito no)."
    )
    await utils.init_db()

    async def work(client):
        return await run_osint_chain(
            client,
            pack=pack,
            max_queries=max_queries,
            deep=deep,
            pick=pick,
            target=target,
            message_limit=message_limit,
            max_members=max_members,
            media_files=media_files,
            images_only=images_only,
            out_dir=out_dir,
        )

    return await _with_client(work)


async def _run_channel_intel(
    target, join_invite, limit, linked_members, output, force_save, no_save
):
    from modules.channel_intel import gather_channel_intel, display_channel_intel

    ui.banner()
    ui.section(i18n.t("act_intel"), i18n.t("sec_intel_sub"))
    ui.tip(ui.PLACEHOLDERS()["intel"])
    ui.tip(f"Target → {target}")

    await utils.init_db()

    async def work(client):
        ui.step(1, 2, "Raccolta intel")
        return await gather_channel_intel(
            client,
            target,
            join_invite=join_invite,
            message_limit=limit,
            linked_member_limit=linked_members,
        )

    report = await _with_client(work)
    display_channel_intel(report)
    ui.maybe_save_json(
        report,
        f"output/channel_intel_{safe_target_slug(target)}.json",
        output=output,
        force_save=force_save,
        no_save=no_save,
    )


async def _run_bulk_search(
    *,
    targets: list[str],
    keywords: list[str],
    per_query_limit: int = 30,
    join_invite: bool = False,
    output=None,
    force_save=False,
    no_save=False,
):
    from modules.live_monitor import bulk_keyword_search, display_bulk_search

    ui.banner()
    ui.section(i18n.t("rpt_bulk_search"), i18n.t("tbl_bulk_hits"))
    await utils.init_db()

    async def work(client):
        return await bulk_keyword_search(
            client, targets, keywords, per_query_limit=per_query_limit, join_invite=join_invite
        )

    report = await _with_client(work)
    display_bulk_search(report)
    ui.maybe_save_json(
        report,
        f"output/bulk_search_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.json",
        output=output,
        force_save=force_save,
        no_save=no_save,
        kind="bulk",
    )


async def _run_live_monitor(
    *,
    targets: list[str],
    keywords: list[str],
    duration_s: int = 120,
    join_invite: bool = False,
    output=None,
    force_save=False,
    no_save=False,
):
    from modules.live_monitor import display_live_monitor, live_monitor

    ui.banner()
    ui.section(i18n.t("rpt_live_monitor"), i18n.t("tbl_bulk_hits"))
    await utils.init_db()

    async def work(client):
        return await live_monitor(
            client, targets, keywords, duration_s=duration_s, join_invite=join_invite
        )

    report = await _with_client(work)
    display_live_monitor(report)
    ui.maybe_save_json(
        report,
        f"output/live_monitor_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.json",
        output=output,
        force_save=force_save,
        no_save=no_save,
        kind="monitor",
    )


async def _run_phone_osint(
    *,
    phone: str,
    use_import: bool = True,
    use_ignorant: bool = True,
    output=None,
    force_save=False,
    no_save=False,
):
    from modules.phone_osint import display_phone_osint, gather_phone_osint

    ui.banner()
    ui.section(i18n.t("rpt_phone_osint"), i18n.t("phone_osint_note"))
    await utils.init_db()

    async def work(client):
        return await gather_phone_osint(
            client, phone, use_import=use_import, use_ignorant=use_ignorant
        )

    report = await _with_client(work)
    display_phone_osint(report)
    ui.maybe_save_json(
        report,
        f"output/phone_osint_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.json",
        output=output,
        force_save=force_save,
        no_save=no_save,
        kind="phone",
    )


async def _run_watch_hunt(
    *,
    extra_targets: list[str],
    pack: str | None,
    max_soft: int,
    message_limit: int,
    min_confidence: str,
    use_common_chats: bool,
    use_dialogs: bool,
    use_fingerprints: bool,
    output,
    force_save,
    no_save,
):
    from modules.watch_hunt import display_watch_hunt, hunt_watchlist

    ui.banner()
    ui.section(i18n.t("sec_watch_hunt"), i18n.t("monitor_sub"))
    await utils.init_db()

    async def work(client):
        return await hunt_watchlist(
            client,
            extra_targets=extra_targets or None,
            pack=pack,
            max_soft=max_soft,
            message_limit=message_limit,
            use_common_chats=use_common_chats,
            use_dialogs=use_dialogs,
            use_fingerprints=use_fingerprints,
            min_confidence=min_confidence,
            persist=True,
        )

    report = await _with_client(work)
    display_watch_hunt(report)
    ui.maybe_save_json(
        report,
        f"output/watch_hunt_{datetime.utcnow().strftime('%Y%m%d_%H%M%S')}.json",
        output=output,
        force_save=force_save,
        no_save=no_save,
    )


async def _run_track_add(target, join_invite, labels, output, force_save, no_save):
    from modules.channel_track import build_fingerprint, save_fingerprint, display_fingerprint

    ui.banner()
    ui.section(i18n.t("act_track_add"), f"Target → {target}")
    await utils.init_db()

    async def work(client):
        ui.step(1, 2, "Build fingerprint")
        fp = await build_fingerprint(
            client, target, join_invite=join_invite, labels=labels
        )
        await save_fingerprint(fp, source="track_add")
        return fp

    fp = await _with_client(work)
    display_fingerprint(fp)
    ui.ok(f"Fingerprint salvato → channel_id={fp.get('channel_id')}")
    ui.maybe_save_json(
        fp,
        f"output/fingerprint_{fp.get('channel_id')}.json",
        output=output,
        force_save=force_save,
        no_save=no_save,
    )


async def _run_profile(target, join_invite, output, force_save, no_save, db):
    from modules.profile import lookup_target, display_profile

    ui.banner()
    ui.section(i18n.t("act_profile"), f"Target → {target}")
    ui.tip(ui.PLACEHOLDERS()["profile"])

    await utils.init_db()

    async def work(client):
        ui.step(1, 2, "Lookup entità")
        return await lookup_target(client, target, join_invite=join_invite)

    data = await _with_client(work)
    if not data:
        ui.err("Nessun dato profilo.")
        return

    display_profile(data)
    ui.maybe_save_json(
        data,
        f"output/profile_{safe_target_slug(target)}.json",
        output=output,
        force_save=force_save,
        no_save=no_save,
    )
    if db:
        await utils.save_profile_db(data)


async def _with_client(coro_factory, *, ephemeral: bool | None = None):
    """Run ``coro_factory(client)`` on Telethon.

    Menu keepalive (``set_client_keepalive(True)``): reuse one shared client.
    CLI default: connect → run → disconnect + reclaim (ephemeral).
    """
    from client import (
        ensure_shared_client,
        get_client,
        reclaim_session_storage,
        start_client,
    )

    use_ephemeral = (not _CLIENT_KEEPALIVE) if ephemeral is None else ephemeral

    if use_ephemeral:
        client = get_client()
        try:
            await start_client(client)
            return await coro_factory(client)
        finally:
            try:
                await client.disconnect()
            except Exception:
                pass
            try:
                reclaim_session_storage(compact=True, verbose=True)
            except Exception:
                pass

    client = await ensure_shared_client()
    return await coro_factory(client)


async def _run_track_list(label=None):
    from modules.channel_track import (
        list_fingerprints,
        display_track_list,
        purge_polluted_fingerprints,
    )

    ui.banner()
    ui.section(i18n.t("act_track_list"), "Fingerprint in SQLite")
    await utils.init_db()
    # Always scrub cybersec-news FPs mislabeled as drugs/weapons by early cybercrime runs
    scrub = await purge_polluted_fingerprints()
    n_rm = len(scrub.get("removed") or [])
    if n_rm:
        ui.warn(
            f"Purgati {n_rm} fingerprint spurii (cybersec news etichettati drugs/weapons)."
        )
        for r in scrub["removed"][:8]:
            ui.info(f"  − {r.get('title')} @{r.get('username')} labels={r.get('labels')}")
    rows = await list_fingerprints(label=label)
    display_track_list(rows)
    if not rows:
        ui.warn("Nessuna firma in DB. Usa track add o cybercrime con fingerprint.")


async def _run_track_resolve(channel_id: int):
    from modules.channel_track import resolve_tracked, display_resolve

    ui.banner()
    ui.section(i18n.t("act_track_resolve"), f"Ri-trova channel_id={channel_id}")
    await utils.init_db()

    async def work(client):
        ui.step(1, 2, "Re-resolve suite")
        return await resolve_tracked(client, channel_id)

    result = await _with_client(work)
    display_resolve(result)


async def _run_people_hunt(
    target,
    join_invite,
    limit,
    alphabet,
    enrich,
    output,
    force_save,
    no_save,
    advanced=True,
    peek_session=None,
    invite_link=None,
):
    from modules.people_hunt import gather_people_hunt, display_people_hunt, INVITE_PEEK_WARNING

    ui.banner()
    ui.section(i18n.t("act_people"), i18n.t("sec_people_sub"))
    ui.tip(ui.PLACEHOLDERS()["people"])
    ui.tip(f"Target → {target}")
    if advanced:
        ui.tip(INVITE_PEEK_WARNING)

    await utils.init_db()

    async def work(client):
        ui.step(1, 2, "People-hunt suite" + (" + advanced" if advanced else ""))
        return await gather_people_hunt(
            client,
            target,
            join_invite=join_invite,
            message_limit=limit,
            alphabet=alphabet,
            enrich=enrich,
            advanced=advanced,
            peek_session=peek_session,
            invite_link=invite_link,
        )

    report = await _with_client(work)
    display_people_hunt(report)
    ui.maybe_save_json(
        report,
        f"output/people_hunt_{safe_target_slug(target)}.json",
        output=output,
        force_save=force_save,
        no_save=no_save,
    )


async def _run_test_connection():
    from client import get_run_session_info, cleanup_orphan_run_sessions

    ui.banner()
    ui.section(i18n.t("act_test_conn"), i18n.t("test_conn_sub"))
    await utils.init_db()
    n = cleanup_orphan_run_sessions()
    if n:
        ui.info(f"Puliti {n} file orfani da run precedenti")

    async def work(client):
        me = await client.get_me()
        info = get_run_session_info()
        ui.ok(
            f"Connesso come: {me.first_name} "
            f"(@{me.username or '-'})  id={me.id}"
        )
        ui.info(
            f"Sessione isolata: {info.get('run_id')}  ·  "
            f"canonical={info.get('canonical')}"
        )
        return me

    await _with_client(work)


async def _run_members(
    target,
    join_invite,
    max_members,
    preview,
    skip_intel,
    force_intel,
    intel_limit,
    output,
    force_save,
    no_save,
    db,
):
    from modules.members import scrape_members, display_members

    ui.banner()
    ui.section(i18n.t("act_members"), i18n.t("sec_members_sub"))
    ui.tip(ui.PLACEHOLDERS()["members"])
    ui.tip(f"Target → {target}  ·  max={max_members}")

    slug = safe_target_slug(target)
    await utils.init_db()

    async def work(client):
        ui.step(1, 3, "Scrape members / admin")
        data = await scrape_members(
            client,
            target,
            max_members=max_members,
            join_invite=join_invite,
        )
        ui.scan_end()
        return data

    data = await _with_client(work)

    if data:
        display_members(target, data, preview=preview)
        ui.maybe_save_json(
            data,
            f"output/members_{slug}.json",
            output=output,
            force_save=force_save,
            no_save=no_save,
        )
        if db:
            await utils.save_members_db(data)

        if skip_intel:
            ui.tip("Channel-intel disabilitato (--no-intel).")
            return

        # Offer intel in a fresh client session (previous run already reclaimed)
        ui.step(3, 3, "Opzione channel-intel")

        async def work_intel(client):
            await ui.offer_channel_intel(
                client,
                target,
                join_invite=join_invite,
                intel_limit=intel_limit,
                linked_member_limit=min(max_members, 500),
                output=output,
                force_save=force_save,
                no_save=no_save,
                default_yes=bool(force_intel),
                slug=slug,
            )

        await _with_client(work_intel)
        return

    # Empty / hidden member list
    ui.warn(
        "Member list vuota o nascosta (tipico dei canali broadcast). "
        "La lista iscritti non è esposta via API senza privilegi admin."
    )
    if skip_intel:
        ui.tip("Fallback intel disabilitato (--no-intel).")
        return

    ui.step(2, 3, "Channel-intel consigliato")

    async def work_intel_fallback(client):
        await ui.offer_channel_intel(
            client,
            target,
            join_invite=join_invite,
            intel_limit=intel_limit,
            linked_member_limit=min(max_members, 500),
            output=output,
            force_save=force_save,
            no_save=no_save,
            default_yes=True,
            slug=slug,
        )
        ui.step(3, 3, "People-hunt consigliato")
        await ui.offer_people_hunt(
            client,
            target,
            join_invite=join_invite,
            message_limit=intel_limit,
            alphabet=True,
            enrich=True,
            output=output,
            force_save=force_save,
            no_save=no_save,
            default_yes=True,
            slug=slug,
        )

    await _with_client(work_intel_fallback)


async def _run_messages(
    target, join_invite, limit, keyword, since, until, preview, output, force_save, no_save, db
):
    from modules.messages import scrape_messages, display_messages, serializable_messages

    ui.banner()
    ui.section(i18n.t("act_messages"), f"Target → {target}  ·  limit={limit}")
    ui.tip(ui.PLACEHOLDERS()["messages"])

    since_dt = datetime.fromisoformat(since) if since else None
    until_dt = datetime.fromisoformat(until) if until else None

    await utils.init_db()

    async def work(client):
        ui.step(1, 2, "Harvest messaggi")
        return await scrape_messages(
            client,
            target,
            keyword=keyword,
            since=since_dt,
            until=until_dt,
            limit=limit,
            join_invite=join_invite,
        )

    data = await _with_client(work)
    if not data:
        ui.err("Nessun messaggio raccolto.")
        return

    display_messages(target, data, preview=preview)
    clean = serializable_messages(data)
    ui.maybe_save_json(
        clean,
        f"output/messages_{safe_target_slug(target)}.json",
        output=output,
        force_save=force_save,
        no_save=no_save,
    )
    if db:
        await utils.save_messages_db(clean)


def _run_session_reclaim(*, verbose: bool = True) -> dict:
    """Manual / menu session disk+RAM reclaim (no Telegram connect required)."""
    from client import reclaim_session_storage, session_storage_bytes

    ui.banner()
    ui.section(i18n.t("act_session_reclaim"), i18n.t("session_reclaim_sub"))
    stats = reclaim_session_storage(compact=True, verbose=False)
    usage = session_storage_bytes()
    if verbose:
        ui.ok(
            i18n.t(
                "session_reclaim_ok",
                freed_kib=stats["freed_bytes"] / 1024,
                run=stats["run_removed"],
                orphans=stats["orphans_removed"],
                left=stats["run_files_left"],
            )
        )
        ui.info(
            i18n.t(
                "session_reclaim_usage",
                canon_kib=usage["canonical_bytes"] / 1024,
                run_kib=usage["run_bytes"] / 1024,
                files=usage["run_files"],
            )
        )
        compact = stats.get("canonical_compact") or {}
        if compact.get("ok"):
            ui.info(
                f"VACUUM canonical: {compact.get('before', 0) // 1024}→"
                f"{compact.get('after', 0) // 1024} KiB"
            )
        elif compact.get("reason"):
            ui.warn(f"VACUUM skipped: {compact['reason']}")
    return stats


async def _run_track_show(channel_id: int):
    from modules.channel_track import get_fingerprint, display_fingerprint

    ui.banner()
    await utils.init_db()
    fp = await get_fingerprint(channel_id)
    if not fp:
        ui.err(f"Nessun fingerprint per id={channel_id}")
        return
    display_fingerprint(fp)


async def _run_media(
    target,
    join_invite,
    limit,
    output_dir,
    no_exif,
    preview,
    output,
    force_save,
    no_save,
    max_mb=15,
    timeout_s=120,
):
    from modules.messages import scrape_messages
    from modules.media import download_media_from_messages, display_media
    from client import resolve_entity

    # Scan more messages than media-files wanted (many posts have no media)
    scan_limit = max(limit * 15, 40)

    ui.banner()
    ui.section(
        i18n.t("act_media"),
        f"Target → {target}  ·  max_files={limit}  ·  scan={scan_limit}  ·  "
        f"max_mb={max_mb}  ·  timeout={timeout_s}s",
    )
    ui.tip(ui.PLACEHOLDERS()["media"])
    ui.tip(
        "Video grandi su altro DC Telegram sembrano 'bloccati' senza progress — "
        "ora c'è barra + skip oltre max-mb + timeout."
    )

    await utils.init_db()

    async def work(client):
        ui.step(1, 3, "Resolve + scrape messaggi (cerca media)")
        entity = await resolve_entity(client, target, join_invite=join_invite)
        msgs = await scrape_messages(
            client, target, limit=scan_limit, join_invite=join_invite
        )
        ui.step(2, 3, "Download media / EXIF")
        return await download_media_from_messages(
            client,
            msgs,
            entity,
            output_dir=output_dir,
            analyze_exif=not no_exif,
            max_files=limit,
            max_bytes=int(max_mb * 1024 * 1024) if max_mb > 0 else 0,
            timeout_s=float(timeout_s),
        )

    results = await _with_client(work)
    if not results:
        ui.warn("Nessun media scaricato.")
        return

    display_media(target, results, preview=preview)
    ui.maybe_save_json(
        results,
        f"output/media_meta_{safe_target_slug(target)}.json",
        output=output,
        force_save=force_save,
        no_save=no_save,
    )

