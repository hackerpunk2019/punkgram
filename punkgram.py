#!/usr/bin/env python3
"""
PunkGram — HackerPunk Telegram OSINT Toolkit
============================================
Version : 0.5.2-test (session-only artifacts · deep identity · S+M+H+advanced)
Author  : @hackerpunk2019 — PhD Curzi Fernando L.
Lab     : HackerPunk Lab

Based on methodology from Hackers-Arise (Telegram OSINT toolkit article).
Authorized OSINT / lab use only.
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


from cli.common import _safe_run_investigation, resolve_target
from cli.menu import menu
from cli.runners import (
    _run_channel_intel,
    _run_cybercrime,
    _run_media,
    _run_members,
    _run_messages,
    _run_osint_chain,
    _run_people_hunt,
    _run_pivot,
    _run_profile,
    _run_session_reclaim,
    _run_test_connection,
    _run_track_add,
    _run_track_list,
    _run_track_purge,
    _run_track_resolve,
    _run_track_show,
    _run_watch_hunt,
    _with_client,
)


CREDITS = f"""{ui.TOOL_NAME} v{ui.TOOL_VERSION} ({ui.TOOL_STAGE})
{ui.TOOL_TAGLINE}
Author: {ui.AUTHOR}
Lab: {ui.LAB}
Blog: {ui.BLOG_URL}
GitHub: {ui.GITHUB_URL}
Slug: {ui.TOOL_SLUG}

Naming candidates:
""" + "\n".join(f"  • {n} — {why}" for n, why in ui.NAME_CANDIDATES) + """

Authorized OSINT / lab use only."""


# ---------------------------------------------------------------------------
# Shared option decorators
# ---------------------------------------------------------------------------

def target_option():
    return click.option(
        "--target",
        "-t",
        required=False,
        default=None,
        help="Target — @user | t.me/name | t.me/+INVITE | title",
    )


def join_option():
    return click.option(
        "--join-invite",
        is_flag=True,
        default=False,
        help="Auto-join private invite t.me/+INVITE",
    )


def save_options():
    def wrapper(fn):
        fn = click.option("--output", "-o", default=None, help="Save JSON here (skip prompt)")(fn)
        fn = click.option("--save", "force_save", is_flag=True, default=False, help="Save JSON without asking")(fn)
        fn = click.option("--no-save", is_flag=True, default=False, help="Never save JSON")(fn)
        return fn
    return wrapper


# ---------------------------------------------------------------------------
# CLI group
# ---------------------------------------------------------------------------

@click.group(
    invoke_without_command=True,
    context_settings={"help_option_names": ["-h", "--help"]},
    epilog=f"Credits: {ui.AUTHOR}",
)
@click.pass_context
def cli(ctx):
    """PunkGram v0.5.2-test — HackerPunk Telegram OSINT Toolkit.

    \b
    Avvio semplice:  python punkgram.py
    (logo + menu numerato — pipeline strutturali)

    Comandi diretti (opzionali):
      python punkgram.py profile  -t @username
      python punkgram.py members  -t @somepublicgroup --max-members 5
      python punkgram.py messages -t @somepublicgroup --limit 5
      python punkgram.py media    -t @somepublicgroup --limit 2
      python punkgram.py channel-intel -t 'https://t.me/+INVITE'
      python punkgram.py people-hunt   -t 'https://t.me/+INVITE'
      python punkgram.py cybercrime --pack fraud --deep
      python punkgram.py chain -p fraud --pick 2
      python punkgram.py watchlist list
      python punkgram.py watchlist hunt --pack fraud
      python punkgram.py track add -t @canale
      python punkgram.py track resolve -i CHANNEL_ID
      python punkgram.py pivot -u username --save
      python punkgram.py config
    """
    if ctx.invoked_subcommand is None:
        ctx.invoke(menu)


@cli.command("credits")
def show_credits():
    """Mostra autore e note d'uso."""
    ui.banner()
    click.echo(CREDITS)


@cli.command("guides")
@click.option(
    "--topic",
    "-t",
    default=None,
    help="overview|known|discover|hidden|monitor|reports|pivot (default: interactive)",
)
def guides_cmd(topic):
    """Playbook: come procedere nelle ricerche OSINT."""
    from modules.research_guide import PLAYBOOK_ORDER, print_playbook, show_guides_interactive

    ui.banner()
    if topic:
        key = topic.strip().lower()
        if key not in PLAYBOOK_ORDER:
            ui.err(f"Topic sconosciuto. Usa: {', '.join(PLAYBOOK_ORDER)}")
            return
        print_playbook(key)
    else:
        show_guides_interactive()


@cli.command("config")
def config_cmd():
    """Interactive wizard to configure the .env file."""
    ui.banner()
    ui.configure_env_wizard()


@cli.command("session-reclaim")
@click.option(
    "--no-compact",
    is_flag=True,
    default=False,
    help="Skip VACUUM on canonical .session",
)
def session_reclaim_cmd(no_compact):
    """Delete run session clones, scrub orphans, VACUUM auth DB (disk/RAM reclaim)."""
    from client import reclaim_session_storage, session_storage_bytes

    ui.banner()
    ui.section(i18n.t("act_session_reclaim"), i18n.t("session_reclaim_sub"))
    stats = reclaim_session_storage(compact=not no_compact, verbose=False)
    usage = session_storage_bytes()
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


@cli.command("web")
@click.option("--host", default="127.0.0.1", show_default=True, help="Bind address (lab: localhost)")
@click.option("--port", default=8787, show_default=True, type=int)
@click.option("--debug", is_flag=True, default=False, help="Flask debug server")
def web_cmd(host, port, debug):
    """Local web UI (Flask) — dashboard, jobs, cases, session reclaim."""
    ui.banner()
    ui.section("WEB UI", f"http://{host}:{port}/")
    ui.tip("Solo lab locale. Input gate attivo sulle API /api/run/*.")
    from web.app import main as web_main

    web_main(host=host, port=port, debug=debug)


@cli.command("lang")
@click.argument("code", required=False, default=None)
def lang_cmd(code):
    """Set UI language: en | it (persisted in .env)."""
    import config

    ui.banner()
    if code:
        code = code.lower()
        if code not in ("en", "it"):
            ui.err("Use: en | it")
            return
        i18n.set_lang(code)
        current = config.read_env_file()
        current["LANGUAGE"] = code
        if not current.get("SESSION_NAME"):
            current["SESSION_NAME"] = config.SESSION_NAME or "osint_session"
        config.write_env_file(current)
        ui.ok(i18n.t("lang_saved", lang=code))
    else:
        ui.configure_language_wizard()


# ---------------------------------------------------------------------------
# Async runners (shared by CLI flags + menu)
# ---------------------------------------------------------------------------


# ---------------------------------------------------------------------------
# Click commands
# ---------------------------------------------------------------------------

@cli.command()
@target_option()
@join_option()
@save_options()
@click.option("--db", is_flag=True, default=False, help="Salva anche su SQLite")
def profile(target, join_invite, output, force_save, no_save, db):
    """[1] Scheda profilo user/bot/canale/gruppo."""
    target = resolve_target(target)
    asyncio.run(
        _run_profile(target, join_invite, output, force_save, no_save, db)
    )


@cli.command()
@target_option()
@join_option()
@click.option("--max-members", default=5000, show_default=True, help="Limite iscritti da raccogliere")
@click.option("--preview", default=50, show_default=True, help="Righe mostrate a video")
@click.option("--no-intel", "skip_intel", is_flag=True, default=False, help="Non offrire channel-intel a fine run")
@click.option("--intel", "force_intel", is_flag=True, default=False, help="Offri channel-intel con default Sì")
@click.option("--intel-limit", default=200, show_default=True, help="Post da analizzare in channel-intel")
@save_options()
@click.option("--db", is_flag=True, default=False, help="Salva members anche su SQLite")
def members(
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
    """[2] Enumera members/admin, poi chiede se avanzare con channel-intel."""
    target = resolve_target(target)
    asyncio.run(
        _run_members(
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
        )
    )


@cli.command("channel-intel")
@target_option()
@join_option()
@click.option("--limit", "-l", default=200, show_default=True, help="Post recenti da analizzare")
@click.option("--linked-members", default=200, show_default=True, help="Max members dal gruppo discussion")
@save_options()
def channel_intel(target, join_invite, limit, linked_members, output, force_save, no_save):
    """[5] Intel avanzata: linked chat, bot, pivot, firme, dialog correlati."""
    target = resolve_target(target)
    asyncio.run(
        _run_channel_intel(
            target, join_invite, limit, linked_members, output, force_save, no_save
        )
    )


@cli.command("people-hunt")
@target_option()
@join_option()
@click.option("--limit", "-l", default=150, show_default=True, help="Post da scansionare per mention")
@click.option("--no-alphabet", is_flag=True, default=False, help="Salta alphabet search")
@click.option("--no-enrich", is_flag=True, default=False, help="Salta GetFullUser")
@click.option(
    "--no-advanced",
    is_flag=True,
    default=False,
    help="Salta reactions / forwards / homonym+replies / peek avanzato",
)
@click.option(
    "--peek-session",
    default=None,
    help=(
        "Seconda sessione Telethon NON joinata al canale (per invite peek sample). "
        "In alternativa: esci dal canale su questo account prima del peek."
    ),
)
@click.option(
    "--invite-link",
    default=None,
    help="Link t.me/+HASH per invite peek (se -t è solo titolo/id)",
)
@save_options()
def people_hunt(
    target,
    join_invite,
    limit,
    no_alphabet,
    no_enrich,
    no_advanced,
    peek_session,
    invite_link,
    output,
    force_save,
    no_save,
):
    """[6] Admin/user/bot hunt via API alternate (broadcast / invite / NoName)."""
    target = resolve_target(target)
    asyncio.run(
        _run_people_hunt(
            target,
            join_invite,
            limit,
            alphabet=not no_alphabet,
            enrich=not no_enrich,
            output=output,
            force_save=force_save,
            no_save=no_save,
            advanced=not no_advanced,
            peek_session=peek_session,
            invite_link=invite_link,
        )
    )


@cli.command()
@target_option()
@join_option()
@click.option("--limit", "-l", default=100, show_default=True)
@click.option("--keyword", "-k", default=None, help="Filtro testo opzionale")
@click.option("--since", default=None, help="Data minima YYYY-MM-DD")
@click.option("--until", default=None, help="Data massima YYYY-MM-DD")
@click.option("--preview", default=30, show_default=True)
@save_options()
@click.option("--db", is_flag=True, default=False)
def messages(target, join_invite, limit, keyword, since, until, preview, output, force_save, no_save, db):
    """[3] Harvest messaggi con filtri opzionali."""
    target = resolve_target(target)
    asyncio.run(
        _run_messages(
            target, join_invite, limit, keyword, since, until, preview, output, force_save, no_save, db
        )
    )


@cli.command()
@target_option()
@join_option()
@click.option(
    "--limit",
    "-l",
    default=5,
    show_default=True,
    help="Max file media da scaricare (non n. messaggi)",
)
@click.option(
    "--output-dir",
    default=None,
    help="Cartella download (default: media/ della sessione attiva)",
)
@click.option("--no-exif", is_flag=True, default=False, help="Salta analisi EXIF/GPS")
@click.option(
    "--max-mb",
    default=15.0,
    show_default=True,
    help="Skip file più grandi (MiB). 0 = nessun limite",
)
@click.option(
    "--timeout",
    default=120,
    show_default=True,
    help="Timeout secondi per singolo download",
)
@click.option("--preview", default=30, show_default=True)
@save_options()
def media(
    target,
    join_invite,
    limit,
    output_dir,
    no_exif,
    max_mb,
    timeout,
    preview,
    output,
    force_save,
    no_save,
):
    """[4] Download media + EXIF/GPS."""
    target = resolve_target(target)
    asyncio.run(
        _run_media(
            target,
            join_invite,
            limit,
            output_dir,
            no_exif,
            preview,
            output,
            force_save,
            no_save,
            max_mb=max_mb,
            timeout_s=timeout,
        )
    )


@cli.command("chain")
@click.option("--pack", "-p", default="fraud", show_default=True, help="Pack cybercrime di partenza")
@click.option("--max-queries", default=6, show_default=True)
@click.option("--deep/--no-deep", default=True, show_default=True, help="Deep discovery")
@click.option("--pick", default=2, show_default=True, help="Quanti target top (megagroup-first)")
@click.option("--target", "-t", default=None, help="Salta discovery: usa questo target")
@click.option("--message-limit", default=80, show_default=True)
@click.option("--max-members", default=200, show_default=True)
@click.option("--media-files", default=8, show_default=True)
@click.option(
    "--images-only/--all-media",
    default=True,
    show_default=True,
    help="Scarica solo foto/image/* per EXIF/GPS (default on)",
)
@click.option(
    "--out-dir",
    default=None,
    help="Cartella dossier (default: sessione attiva / runs/chain_…)",
)
def chain_cmd(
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
    """[8] Catena OSINT: discovery → members/people/intel → profile → media → dossier."""
    from modules.input_gate import InputRejected, require_int, require_pack, require_target

    try:
        pack = require_pack(pack)
        max_queries = require_int(max_queries, field="max_queries", minimum=1, maximum=40)
        pick = require_int(pick, field="pick", minimum=1, maximum=10)
        if target:
            target = require_target(target)
    except InputRejected as e:
        ui.err(str(e))
        raise click.ClickException(i18n.t("input_abort_search")) from e

    if not out_dir:
        from modules.investigation import new_case_dir

        out_dir = str(new_case_dir(target or pack, kind="chain"))
    asyncio.run(
        _run_osint_chain(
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
    )


@cli.group(invoke_without_command=True)
@click.pass_context
@click.option(
    "--min-confidence",
    default="low",
    show_default=True,
    type=click.Choice(["low", "medium", "high"]),
    help="Filtra per confidence minima (list)",
)
def watchlist(ctx, min_confidence):
    """[9] Operator watchlist — list / add / hunt cross-canale.

    \b
      python punkgram.py watchlist
      python punkgram.py watchlist list
      python punkgram.py watchlist hunt --pack fraud
      python punkgram.py watchlist hunt -t @publicmegagroup
      python punkgram.py watchlist add -t @BlgFat --label operator
    """
    if ctx.invoked_subcommand is None:
        ctx.invoke(watchlist_list, min_confidence=min_confidence)


@watchlist.command("list")
@click.option(
    "--min-confidence",
    default="low",
    show_default=True,
    type=click.Choice(["low", "medium", "high"]),
)
def watchlist_list(min_confidence):
    """Mostra user id / @ da rintracciare."""

    async def _run():
        from modules.watchlist import display_watchlist, list_watchlist

        ui.banner()
        await utils.init_db()
        rows = await list_watchlist(min_confidence=min_confidence)
        display_watchlist(rows)

    asyncio.run(_run())


@watchlist.command("add")
@target_option()
@click.option("--label", "-L", multiple=True, default=["operator"], help="Label watch")
@click.option("--note", default=None, help="Nota operativa")
@click.option(
    "--confidence",
    default="high",
    show_default=True,
    type=click.Choice(["low", "medium", "high"]),
)
def watchlist_add(target, label, note, confidence):
    """Add @user / numeric id to the watchlist."""
    target = resolve_target(target)

    async def _run():
        from modules.watchlist import (
            WatchResolveError,
            display_watchlist,
            list_watchlist,
            resolve_watch_person,
            upsert_watch_user,
        )

        ui.banner()
        await utils.init_db()

        async def work(client):
            try:
                person = await resolve_watch_person(
                    client, target, confidence=confidence
                )
            except WatchResolveError as e:
                ui.err(str(e))
                return None
            via = person.pop("via", None)
            if via and str(via).startswith("local"):
                ui.warn(f"Resolved via {via} (Telegram resolve skipped/blocked)")
            return await upsert_watch_user(
                person,
                source="cli_add",
                labels=list(label) or ["operator"],
                note=note,
            )

        row = await _with_client(work)
        if not row:
            raise click.ClickException(i18n.t("input_abort_search"))
        ui.ok(
            f"Watchlist ← id={row['user_id']} "
            f"@{row.get('username') or '-'} reappeared={row.get('reappeared')}"
        )
        display_watchlist(await list_watchlist())

    asyncio.run(_run())


@watchlist.command("hunt")
@click.option(
    "--target",
    "-t",
    multiple=True,
    help=(
        "Extra soft CHANNEL da scansionare (ripetibile). "
        "Se passi un @user, viene auto-aggiunto alla watchlist e cacciato."
    ),
)
@click.option(
    "--pack",
    "-p",
    default=None,
    help="Pack cybercrime per discovery soft (es. fraud)",
)
@click.option("--max-soft", default=25, show_default=True, help="Max soft target da probe")
@click.option("--message-limit", default=80, show_default=True)
@click.option(
    "--min-confidence",
    default="low",
    show_default=True,
    type=click.Choice(["low", "medium", "high"]),
)
@click.option("--no-common", is_flag=True, default=False, help="Salta GetCommonChats")
@click.option("--no-dialogs", is_flag=True, default=False, help="Salta dialog soft")
@click.option("--no-fingerprints", is_flag=True, default=False, help="Salta fingerprint DB")
@save_options()
def watchlist_hunt(
    target,
    pack,
    max_soft,
    message_limit,
    min_confidence,
    no_common,
    no_dialogs,
    no_fingerprints,
    output,
    force_save,
    no_save,
):
    """Cerca watched id/@ in canali/gruppi meno protetti (common chats, megagroup, msg)."""
    asyncio.run(
        _run_watch_hunt(
            extra_targets=list(target),
            pack=pack,
            max_soft=max_soft,
            message_limit=message_limit,
            min_confidence=min_confidence,
            use_common_chats=not no_common,
            use_dialogs=not no_dialogs,
            use_fingerprints=not no_fingerprints,
            output=output,
            force_save=force_save,
            no_save=no_save,
        )
    )


@cli.command("cybercrime")
@click.option(
    "--pack",
    "-p",
    default="hacktivism",
    show_default=True,
    help=(
        "ransomware|stealers|access|carding|ddos|leaks|malware|hacktivism|"
        "crypto|drugs|weapons|documents|terrorism|fraud|counterfeit|all|custom"
    ),
)
@click.option("--query", "-q", multiple=True, help="Query extra (ripetibile)")
@click.option("--max-queries", default=10, show_default=True)
@click.option("--no-global", is_flag=True, default=False, help="Solo contacts.Search")
@click.option("--no-posts", is_flag=True, default=False, help="Disabilita channels.SearchPosts (Premium)")
@click.option("--no-hashtag", is_flag=True, default=False, help="Disabilita SearchGlobal #hashtag")
@click.option("--no-web", is_flag=True, default=False, help="Disabilita web site:t.me (DuckDuckGo)")
@click.option("--no-about", is_flag=True, default=False, help="Disabilita GetFullChannel about enrich")
@click.option("--no-fingerprint", is_flag=True, default=False, help="Non salvare firme")
@click.option(
    "--deep",
    is_flag=True,
    default=False,
    help="Ricerca approfondita: varianti query, username probe, dialog scan, pivot",
)
@save_options()
def cybercrime(
    pack,
    query,
    max_queries,
    no_global,
    no_posts,
    no_hashtag,
    no_web,
    no_about,
    no_fingerprint,
    deep,
    output,
    force_save,
    no_save,
):
    """[7] Discovery canali cybercrime / threat-intel + fingerprint opzionale."""
    from modules.input_gate import InputRejected, require_int, require_pack

    try:
        pack = require_pack(pack)
        max_queries = require_int(
            max_queries, field="max_queries", minimum=1, maximum=40
        )
    except InputRejected as e:
        ui.err(str(e))
        raise click.ClickException(i18n.t("input_abort_search")) from e

    asyncio.run(
        _run_cybercrime(
            pack=pack,
            extra=list(query),
            max_queries=max_queries,
            fingerprint=not no_fingerprint,
            use_global=not no_global,
            output=output,
            force_save=force_save,
            no_save=no_save,
            use_posts=not no_posts,
            use_hashtag=not no_hashtag,
            use_web=not no_web,
            use_about=not no_about,
            deep=deep,
        )
    )


@cli.command("pivot")
@click.option(
    "--tool",
    default="all",
    show_default=True,
    type=click.Choice(["all", "sherlock"], case_sensitive=False),
    help="all = Sherlock+Maigret+Holehe (default); sherlock = Sherlock only",
)
@click.option(
    "--source",
    "-s",
    default=None,
    help="Filter DB usernames by group/target substring (e.g. @publicgroup)",
)
@click.option(
    "--username",
    "-u",
    "usernames",
    multiple=True,
    help="Username esplicito (ripetibile) — salta extract DB",
)
@click.option(
    "--from-json",
    "json_paths",
    multiple=True,
    help="JSON report PunkGram (people-hunt / dossier / chain)",
)
@click.option("--limit", "-l", default=10, show_default=True, help="Max usernames to pivot")
@click.option(
    "--min-confidence",
    default="low",
    show_default=True,
    type=click.Choice(["low", "medium", "high"], case_sensitive=False),
)
@click.option("--include-bots", is_flag=True, default=False, help="Includi @ bot")
@click.option("--concurrency", default=1, show_default=True, help="Sherlock paralleli")
@click.option("--delay", default=1.0, show_default=True, help="Pausa secondi tra run")
@click.option("--timeout", default=60, show_default=True, help="Timeout HTTP Sherlock (s)")
@click.option("--nsfw", is_flag=True, default=False, help="Includi siti NSFW Sherlock")
@click.option(
    "--extract-only",
    is_flag=True,
    default=False,
    help="Solo export usernames.txt (no Sherlock)",
)
@save_options()
def pivot_cmd(
    tool,
    source,
    usernames,
    json_paths,
    limit,
    min_confidence,
    include_bots,
    concurrency,
    delay,
    timeout,
    nsfw,
    extract_only,
    output,
    force_save,
    no_save,
):
    """[15] Pivot username → Sherlock + Maigret + Holehe (cross-platform)."""
    asyncio.run(
        _run_pivot(
            tool=tool,
            source=source,
            usernames=list(usernames),
            json_paths=list(json_paths),
            limit=limit,
            min_confidence=min_confidence,
            include_bots=include_bots,
            concurrency=concurrency,
            delay=delay,
            timeout=timeout,
            nsfw=nsfw,
            output=output,
            force_save=force_save,
            no_save=no_save,
            extract_only=extract_only,
        )
    )


@cli.group()
def track():
    """[10] Fingerprint canali + ri-resolve (stile TGStat)."""


@track.command("add")
@target_option()
@join_option()
@click.option("--label", "-L", multiple=True, default=["watched"], help="Label firma")
@save_options()
def track_add(target, join_invite, label, output, force_save, no_save):
    """Registra fingerprint di un canale."""
    target = resolve_target(target)
    asyncio.run(
        _run_track_add(
            target,
            join_invite,
            list(label) or ["watched"],
            output,
            force_save if force_save or output else True,
            no_save,
        )
    )


@track.command("list")
@click.option("--label", "-L", default=None, help="Filtra per label")
def track_list(label):
    """Elenca fingerprint salvati (auto-purge noise cybercrime)."""
    asyncio.run(_run_track_list(label=label))


@track.command("show")
@click.option("--id", "-i", "channel_id", required=True, type=int)
def track_show(channel_id):
    """Mostra fingerprint per channel_id."""
    asyncio.run(_run_track_show(channel_id))


@track.command("resolve")
@click.option("--id", "-i", "channel_id", required=True, type=int)
def track_resolve(channel_id):
    """Ri-trova un canale dalla firma salvata."""
    asyncio.run(_run_track_resolve(channel_id))


@track.command("purge")
def track_purge():
    """Rimuove fingerprint spurii (cybersec news etichettati drugs/weapons)."""
    asyncio.run(_run_track_purge())


if __name__ == "__main__":
    cli()
