"""Credits: @hackerpunk2019 — PhD Curzi Fernando L.

Interactive numbered menus for PunkGram.
"""
from __future__ import annotations

import asyncio
from pathlib import Path

import click

import i18n
import ui
import utils
from cli import runners
from cli.common import resolve_target, _safe_run_investigation
from cli.runners import run_async
from cli.slug import safe_target_slug

# Bind runner symbols used by menu helpers
_run_track_purge = runners._run_track_purge
_run_pivot = runners._run_pivot
_offer_monitor_pivot = runners._offer_monitor_pivot
_run_cybercrime = runners._run_cybercrime
_run_osint_chain = runners._run_osint_chain
_run_channel_intel = runners._run_channel_intel
_run_watch_hunt = runners._run_watch_hunt
_run_track_add = runners._run_track_add
_run_profile = runners._run_profile
_with_client = runners._with_client
_run_track_list = runners._run_track_list
_run_track_resolve = runners._run_track_resolve
_run_people_hunt = runners._run_people_hunt
_run_test_connection = runners._run_test_connection
_run_members = runners._run_members
_run_messages = runners._run_messages
_run_session_reclaim = runners._run_session_reclaim
_run_track_show = runners._run_track_show
_run_media = runners._run_media
_run_bulk_search = runners._run_bulk_search
_run_live_monitor = runners._run_live_monitor
_run_phone_osint = runners._run_phone_osint

def _menu_investigate_discovery():
    """Wizard: pack → chain → case."""
    from modules.research_guide import print_playbook

    ui.section(i18n.t("inv_disc_title"), i18n.t("inv_disc_sub"))
    print_playbook("discover")
    if not _ensure_session_before_investigation(default_name="discovery"):
        return
    from modules.cybercrime import print_packs_catalog

    print_packs_catalog()
    pack = ui.prompt_pack_gated(default="fraud")
    if not pack:
        return
    pick = ui.prompt_int_gated(
        i18n.t("chain_pick"), 2, minimum=1, maximum=10, field="pick"
    )
    if pick is None:
        return
    images_only = ui.prompt_yes_no(i18n.t("chain_images"), default=True)

    def _run():
        async def work(client):
            from modules.investigation import investigate_discovery

            await utils.init_db()
            return await investigate_discovery(
                client,
                pack=pack,
                pick=pick,
                deep=True,
                max_queries=6,
                images_only=images_only,
            )

        run_async(_with_client(work))

    _safe_run_investigation("discover", _run)


def _monitor_list() -> None:
    from modules.watchlist import display_watchlist, list_watchlist

    async def _wl():
        await utils.init_db()
        only_high = ui.prompt_yes_no(i18n.t("monitor_filter_high"), default=False)
        rows = await list_watchlist(
            min_confidence="medium" if only_high else "low"
        )
        if only_high:
            # medium filter still includes high/confirmed; tighten to high+confirmed
            rank = {"high": 0, "confirmed": 0, "medium": 1, "low": 2}
            rows = [r for r in rows if rank.get(r.get("confidence") or "low", 9) == 0]
        if not rows:
            ui.warn(i18n.t("monitor_empty"))
            return
        display_watchlist(rows)

    run_async(_wl())


async def _monitor_count() -> int:
    from modules.watchlist import list_watchlist

    await utils.init_db()
    return len(await list_watchlist())


def _system_menu_loop() -> bool | None:
    """Returns False if user wants full exit, True/None to return to main."""
    while True:
        ui.banner(compact=True)
        ui.show_system_menu()
        choice = ui.prompt_choice(
            i18n.t("choose_option"),
            choices=["0", "1", "2", "3", "4", "5"],
            default="0",
            guide_text=i18n.t("guide_system"),
        )
        if choice == "0":
            return True
        if choice == "4":
            ui.show_credits_panel()
            click.pause(info=i18n.t("press_enter"))
            continue
        if choice == "2":
            ui.configure_env_wizard()
            click.pause(info=i18n.t("press_enter"))
            continue
        if choice == "3":
            ui.configure_language_wizard()
            click.pause(info=i18n.t("press_enter"))
            continue
        if choice == "5":
            _run_session_reclaim(verbose=True)
            click.pause(info=i18n.t("press_enter"))
            continue
        if choice == "1":
            try:
                run_async(_run_test_connection())
            except Exception as e:
                ui.err(i18n.t("test_fail", e=e))
            click.pause(info=i18n.t("press_enter"))
            continue


def _menu_investigate_known(preset_target: str | None = None):
    """Wizard: known channel/group/user → case folder.

    ``preset_target``: seed pasted on the main menu (skip re-prompt).
    """
    from modules.research_guide import print_playbook

    ui.section(i18n.t("inv_known_title"), i18n.t("inv_known_sub"))
    print_playbook("known")
    if not _ensure_session_before_investigation():
        return
    if preset_target:
        try:
            target = resolve_target(preset_target)
        except click.ClickException:
            return
        ui.ok(i18n.t("input_target_ok", target=target))
    else:
        target = ui.prompt_target_gated(
            example="@channel | t.me/+INVITE | 'NoName057(16)'"
        )
    if not target:
        return
    join_invite = _invite_health_then_ask_join(target)

    def _run():
        async def work(client):
            import utils as _utils
            from modules.investigation import investigate_known_target

            await _utils.init_db()
            return await investigate_known_target(
                client, target, join_invite=join_invite, message_limit=60, media_files=4
            )

        run_async(_with_client(work))

    _safe_run_investigation("known", _run)


def _invite_health_then_ask_join(target: str) -> bool:
    """Invite health table first; only prompt join when link looks usable."""
    from client import _extract_invite_hash

    if not _extract_invite_hash(target):
        return False

    peek_box: dict = {}

    def _run():
        async def work(client):
            from modules.people_hunt.engine import (
                display_invite_health,
                hunt_invite_peek,
            )

            peek = await hunt_invite_peek(client, target)
            peek_box.update(peek)
            display_invite_health(peek, target=target)
            return peek

        run_async(_with_client(work))

    _safe_run_investigation("invite-health", _run)
    health = peek_box.get("health") or peek_box.get("status")
    if health in ("expired", "invalid", "error", "no_invite_hash"):
        ui.warn(i18n.t("invite_health_skip_join", health=health))
        return False
    if health == "already_member":
        ui.tip(i18n.t("invite_health_already"))
        return False
    return ui.ask_join_if_needed(target)

def _advanced_menu_loop() -> bool | None:
    """Raw modules submenu. Returns False to quit app, True to main menu."""

    while True:
        ui.banner(compact=True)
        ui.show_advanced_menu()
        choice = ui.prompt_choice(
            i18n.t("choose_option"),
            choices=[
                "0", "1", "2", "3", "4", "5", "6", "7", "8", "9",
                "10", "11", "12", "13", "14",
            ],
            default="6",
            guide_text=i18n.t("guide_advanced"),
        )
        if choice == "0":
            return True

        # --- 7 CYBERCRIME ---
        if choice == "7":
            from modules.cybercrime import KEYWORD_PACKS, print_packs_catalog

            ph = ui.PLACEHOLDERS()
            ui.section(i18n.t("act_cybercrime"), i18n.t("cyber_sub"))
            print_packs_catalog()
            ui.tip(ph["cybercrime"])
            ui.tip(i18n.t("cyber_packs", packs=", ".join(KEYWORD_PACKS.keys()) + ", all"))
            pack = ui.prompt_pack_gated(default="fraud")
            if not pack:
                continue
            extra = ui.prompt_str(
                i18n.t("cyber_extra"),
                default="",
                empty_hint=ui.guide(i18n.t("empty_none")),
            )
            extra_list = [x.strip() for x in extra.split(",") if x.strip()]
            max_q = ui.prompt_int_gated(
                i18n.t("cyber_max_q"), 8, minimum=1, maximum=40, field="max_queries"
            )
            if max_q is None:
                continue
            do_fp = ui.prompt_yes_no(i18n.t("cyber_fp"), default=True)
            do_deep = ui.prompt_yes_no(i18n.t("cyber_deep"), default=True)

            def _cyber():
                run_async(
                    _run_cybercrime(
                        pack=pack,
                        extra=extra_list,
                        max_queries=max_q,
                        fingerprint=do_fp,
                        use_global=True,
                        output=None,
                        force_save=False,
                        no_save=False,
                        deep=do_deep,
                    )
                )

            _safe_run_investigation("cybercrime", _cyber)
            click.echo("")
            if not ui.prompt_yes_no(i18n.t("return_menu"), default=True):
                return True
            continue

        # --- 8 CHAIN ---
        if choice == "8":
            from modules.input_gate import validate_target

            ph = ui.PLACEHOLDERS()
            ui.section(i18n.t("act_chain"), i18n.t("chain_sub"))
            ui.tip(ph["chain"])
            pack = ui.prompt_pack_gated(default="fraud")
            if not pack:
                continue
            single_raw = ui.prompt_str(
                i18n.t("chain_target_opt"),
                default="",
                empty_hint=ui.guide(i18n.t("empty_none")),
            )
            single = None
            if single_raw:
                tr = validate_target(single_raw)
                if not tr.ok:
                    ui.err(tr.error or i18n.t("input_abort_search"))
                    continue
                single = str(tr.value)
            pick = (
                1
                if single
                else ui.prompt_int_gated(
                    i18n.t("chain_pick"), 2, minimum=1, maximum=10, field="pick"
                )
            )
            if pick is None:
                continue
            images_only = ui.prompt_yes_no(i18n.t("chain_images"), default=True)

            def _chain():
                from modules.investigation import new_case_dir

                case_dir = new_case_dir(single or pack, kind="chain")
                run_async(
                    _run_osint_chain(
                        pack=pack,
                        max_queries=6,
                        deep=True,
                        pick=pick,
                        target=single,
                        message_limit=80,
                        max_members=200,
                        media_files=8,
                        images_only=images_only,
                        out_dir=str(case_dir),
                    )
                )

            _safe_run_investigation("chain", _chain)
            click.echo("")
            if not ui.prompt_yes_no(i18n.t("return_menu"), default=True):
                return True
            continue

        # --- 9 WATCHLIST ---
        if choice == "9":
            ph = ui.PLACEHOLDERS()
            ui.section(i18n.t("act_watchlist"), i18n.t("watch_sub"))
            ui.tip(ph["watch"])
            action = ui.prompt_str(
                i18n.t("watch_action"),
                default="hunt",
                show_default=True,
                empty_hint=ui.guide("[list|add|hunt]"),
            ).lower()
            if action not in ("list", "add", "hunt"):
                action = "hunt"
            try:
                if action == "list":
                    from modules.watchlist import display_watchlist, list_watchlist

                    async def _wl():
                        await utils.init_db()
                        rows = await list_watchlist()
                        display_watchlist(rows)

                    run_async(_wl())
                elif action == "add":
                    target = ui.prompt_target_gated(example="@BlgFat | 5489297224")
                    if not target:
                        continue
                    labels = ui.prompt_str(
                        i18n.t("watch_labels"),
                        default="operator",
                        show_default=True,
                    )
                    note = ui.prompt_str(
                        i18n.t("watch_note"),
                        default="",
                        empty_hint=ui.guide(i18n.t("empty_none")),
                    ) or None
                    from modules.input_gate import validate_confidence

                    conf_r = validate_confidence(
                        ui.prompt_str(
                            i18n.t("watch_confidence"),
                            default="high",
                            show_default=True,
                        )
                    )
                    if not conf_r.ok:
                        ui.err(conf_r.error or i18n.t("input_abort_search"))
                        continue
                    conf = str(conf_r.value)
                    label_list = [x.strip() for x in labels.split(",") if x.strip()]

                    async def _add():
                        from modules.watchlist import (
                            WatchResolveError,
                            display_watchlist,
                            list_watchlist,
                            resolve_watch_person,
                            upsert_watch_user,
                        )

                        await utils.init_db()

                        async def work(client):
                            try:
                                person = await resolve_watch_person(
                                    client, target, confidence=conf
                                )
                            except WatchResolveError as e:
                                ui.err(str(e))
                                return None
                            via = person.pop("via", None)
                            if via and str(via).startswith("local"):
                                ui.warn(
                                    f"Resolved via {via} "
                                    "(Telegram resolve skipped/blocked)"
                                )
                            return await upsert_watch_user(
                                person,
                                source="menu_add",
                                labels=label_list or ["operator"],
                                note=note,
                            )

                        row = await _with_client(work)
                        if row:
                            ui.ok(
                                f"Watchlist ← id={row['user_id']} "
                                f"@{row.get('username') or '-'}"
                            )
                            display_watchlist(await list_watchlist())

                    run_async(_add())
                else:  # hunt
                    pack = ui.prompt_str(
                        i18n.t("watch_hunt_pack"),
                        default="fraud",
                        show_default=True,
                        empty_hint=ui.guide(i18n.t("empty_none")),
                    ) or None
                    extra = ui.prompt_str(
                        i18n.t("watch_hunt_targets"),
                        default="",
                        empty_hint=ui.guide(i18n.t("empty_none")),
                    )
                    extras = [x.strip() for x in extra.split(",") if x.strip()]
                    max_soft = ui.prompt_int(i18n.t("watch_max_soft"), 20)
                    run_async(
                        _run_watch_hunt(
                            extra_targets=extras,
                            pack=pack,
                            max_soft=max_soft,
                            message_limit=80,
                            min_confidence="low",
                            use_common_chats=True,
                            use_dialogs=True,
                            use_fingerprints=True,
                            output=None,
                            force_save=False,
                            no_save=False,
                        )
                    )
            except Exception as e:
                ui.err(i18n.t("error", e=e))
            click.echo("")
            if not ui.prompt_yes_no(i18n.t("return_menu"), default=True):
                return True
            continue

        # --- 10 TRACK ---
        if choice == "10":
            ph = ui.PLACEHOLDERS()
            ui.section(i18n.t("act_track"), i18n.t("track_sub"))
            ui.tip(ph["track"])
            action = ui.prompt_str(
                i18n.t("track_action"),
                default="list",
                show_default=True,
                empty_hint=ui.guide("[add|list|resolve|show|purge]"),
            ).lower()
            if action not in ("add", "list", "resolve", "show", "purge"):
                action = "list"
            try:
                if action == "list":
                    run_async(_run_track_list(label=None))
                elif action == "purge":
                    run_async(_run_track_purge())
                elif action == "add":
                    target = ui.prompt_target_gated(example=i18n.t("track_example"))
                    if not target:
                        continue
                    join_invite = _invite_health_then_ask_join(target)
                    labels = ui.prompt_str(
                        i18n.t("track_labels"),
                        default="watched",
                        show_default=True,
                    )
                    label_list = [x.strip() for x in labels.split(",") if x.strip()]
                    run_async(
                        _run_track_add(
                            target=target,
                            join_invite=join_invite,
                            labels=label_list,
                            output=None,
                            force_save=True,
                            no_save=False,
                        )
                    )
                elif action in ("resolve", "show"):
                    cid = ui.prompt_int(i18n.t("track_id"), 0)
                    if not cid:
                        ui.err(i18n.t("track_id_req"))
                    elif action == "show":
                        run_async(_run_track_show(cid))
                    else:
                        run_async(_run_track_resolve(cid))
            except Exception as e:
                ui.err(i18n.t("error", e=e))
            click.echo("")
            if not ui.prompt_yes_no(i18n.t("return_menu"), default=True):
                return True
            continue

        # --- 11 PIVOT (Sherlock) ---
        if choice == "11":
            ph = ui.PLACEHOLDERS()
            ui.section(i18n.t("act_pivot_sherlock"), i18n.t("pivot_sub"))
            ui.tip(ph["pivot"])
            mode = ui.prompt_str(
                i18n.t("pivot_mode"),
                default="db",
                show_default=True,
                empty_hint=ui.guide("[db|user|json]"),
            ).lower()
            usernames_cli: list[str] = []
            json_paths: list[str] = []
            source = None
            if mode.startswith("u"):
                raw = ui.prompt_str(
                    i18n.t("pivot_usernames"),
                    default="",
                    empty_hint=ui.guide("user1,user2"),
                )
                usernames_cli = [x.strip() for x in raw.replace(";", ",").split(",") if x.strip()]
            elif mode.startswith("j"):
                jp = ui.prompt_str(
                    i18n.t("pivot_json"),
                    default="",
                    empty_hint=ui.guide("session/reports/…people_hunt….json"),
                )
                if jp:
                    json_paths = [jp]
            else:
                source = ui.prompt_str(
                    i18n.t("pivot_source"),
                    default="",
                    empty_hint=ui.guide("@group (optional filter)"),
                ) or None
            limit = ui.prompt_int(i18n.t("pivot_limit"), 3)
            try:
                run_async(
                    _run_pivot(
                        tool="all",
                        source=source,
                        usernames=usernames_cli,
                        json_paths=json_paths,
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
                )
            except Exception as e:
                ui.err(i18n.t("error", e=e))
            click.echo("")
            if not ui.prompt_yes_no(i18n.t("return_menu"), default=True):
                return True
            continue

        # --- 12 BULK KEYWORD SEARCH ---
        if choice == "12":
            ui.section(i18n.t("act_bulk_search"), i18n.t("menu_bulk"))
            raw_t = ui.prompt_str(i18n.t("bulk_targets_prompt"), default="",
                                  empty_hint=ui.guide("@a,@b,t.me/c"))
            targets = [x.strip() for x in raw_t.replace(";", ",").split(",") if x.strip()]
            raw_k = ui.prompt_str(i18n.t("bulk_keywords_prompt"), default="",
                                  empty_hint=ui.guide("cc,fraud,drop"))
            keywords = [x.strip() for x in raw_k.replace(";", ",").split(",") if x.strip()]
            if not targets or not keywords:
                ui.warn(i18n.t("input_target_bad"))
                continue
            per = ui.prompt_int(i18n.t("bulk_limit_prompt"), 30)

            def _bulk():
                run_async(
                    _run_bulk_search(
                        targets=targets, keywords=keywords, per_query_limit=per,
                        join_invite=False, output=None, force_save=False, no_save=False,
                    )
                )

            _safe_run_investigation("bulk_search", _bulk)
            click.echo("")
            if not ui.prompt_yes_no(i18n.t("return_menu"), default=True):
                return True
            continue

        # --- 13 LIVE MONITOR ---
        if choice == "13":
            ui.section(i18n.t("act_live_monitor"), i18n.t("menu_live"))
            raw_t = ui.prompt_str(i18n.t("bulk_targets_prompt"), default="",
                                  empty_hint=ui.guide("@a,@b,t.me/c"))
            targets = [x.strip() for x in raw_t.replace(";", ",").split(",") if x.strip()]
            raw_k = ui.prompt_str(i18n.t("bulk_keywords_prompt"), default="",
                                  empty_hint=ui.guide("cc,fraud (empty=all)"))
            keywords = [x.strip() for x in raw_k.replace(";", ",").split(",") if x.strip()]
            if not targets:
                ui.warn(i18n.t("input_target_bad"))
                continue
            dur = ui.prompt_int(i18n.t("live_duration_prompt"), 120)

            def _live():
                run_async(
                    _run_live_monitor(
                        targets=targets, keywords=keywords, duration_s=dur,
                        join_invite=False, output=None, force_save=False, no_save=False,
                    )
                )

            _safe_run_investigation("live_monitor", _live)
            click.echo("")
            if not ui.prompt_yes_no(i18n.t("return_menu"), default=True):
                return True
            continue

        # --- 14 PHONE OSINT ---
        if choice == "14":
            ui.section(i18n.t("act_phone_osint"), i18n.t("menu_phone"))
            phone = ui.prompt_str(i18n.t("phone_prompt_num"), default="",
                                  empty_hint=ui.guide("+39..."))
            if not phone.strip():
                ui.warn(i18n.t("input_target_bad"))
                continue

            def _phone():
                run_async(
                    _run_phone_osint(
                        phone=phone.strip(), use_import=True, use_ignorant=True,
                        output=None, force_save=False, no_save=False,
                    )
                )

            _safe_run_investigation("phone_osint", _phone)
            click.echo("")
            if not ui.prompt_yes_no(i18n.t("return_menu"), default=True):
                return True
            continue

        # --- 1-6 modules that need a target ---
        ph = ui.PLACEHOLDERS()
        examples = {
            "1": ph["profile"],
            "2": ph["members"],
            "3": ph["messages"],
            "4": ph["media"],
            "5": ph["intel"],
            "6": ph["people"],
        }
        titles = {
            "1": i18n.t("act_profile"),
            "2": i18n.t("act_members"),
            "3": i18n.t("act_messages"),
            "4": i18n.t("act_media"),
            "5": i18n.t("act_intel"),
            "6": i18n.t("act_people"),
        }

        ui.section(titles[choice], i18n.t("enter_target"))
        target = ui.prompt_target_gated(example=examples[choice])
        if not target:
            continue
        join_invite = _invite_health_then_ask_join(target)

        try:
            if choice == "1":
                run_async(
                    _run_profile(
                        target=target,
                        join_invite=join_invite,
                        output=None,
                        force_save=False,
                        no_save=False,
                        db=False,
                    )
                )
            elif choice == "2":
                max_members = ui.prompt_int(i18n.t("max_members"), 5)
                run_async(
                    _run_members(
                        target=target,
                        join_invite=join_invite,
                        max_members=max_members,
                        preview=50,
                        skip_intel=False,
                        force_intel=False,
                        intel_limit=200,
                        output=None,
                        force_save=False,
                        no_save=False,
                        db=False,
                    )
                )
            elif choice == "3":
                limit = ui.prompt_int(i18n.t("msg_limit"), 5)
                keyword = ui.prompt_str(
                    i18n.t("msg_keyword"),
                    default="",
                    empty_hint=ui.guide(i18n.t("empty_none")),
                ) or None
                run_async(
                    _run_messages(
                        target=target,
                        join_invite=join_invite,
                        limit=limit,
                        keyword=keyword,
                        since=None,
                        until=None,
                        preview=30,
                        output=None,
                        force_save=False,
                        no_save=False,
                        db=False,
                    )
                )
            elif choice == "4":
                limit = ui.prompt_int(i18n.t("media_limit"), 2)
                from modules import inv_session

                default_media = str(inv_session.artifact_dir("media"))
                output_dir = ui.prompt_str(
                    i18n.t("media_dir"),
                    default=default_media,
                    show_default=True,
                )
                run_async(
                    _run_media(
                        target=target,
                        join_invite=join_invite,
                        limit=limit,
                        output_dir=output_dir,
                        no_exif=False,
                        preview=30,
                        output=None,
                        force_save=False,
                        no_save=False,
                    )
                )
            elif choice == "5":
                limit = ui.prompt_int(i18n.t("intel_posts"), 200)
                run_async(
                    _run_channel_intel(
                        target=target,
                        join_invite=join_invite,
                        limit=limit,
                        linked_members=200,
                        output=None,
                        force_save=False,
                        no_save=False,
                    )
                )
            elif choice == "6":
                limit = ui.prompt_int(i18n.t("people_posts"), 150)
                alphabet = ui.prompt_yes_no(i18n.t("people_alphabet"), default=True)
                run_async(
                    _run_people_hunt(
                        target=target,
                        join_invite=join_invite,
                        limit=limit,
                        alphabet=alphabet,
                        enrich=True,
                        output=None,
                        force_save=False,
                        no_save=False,
                    )
                )
        except Exception as e:
            ui.err(i18n.t("error", e=e))

        click.echo("")
        if not ui.prompt_yes_no(i18n.t("return_menu"), default=True):
            return True


def _monitor_add_loop() -> bool:
    """Guided add — only @/id required. Returns True if at least one saved."""
    from modules.watchlist import (
        WatchResolveError,
        display_watchlist,
        list_watchlist,
        resolve_watch_person,
        upsert_watch_user,
    )

    saved_any = False
    while True:
        ui.tip(i18n.t("monitor_add_prompt"))
        target = ui.prompt_target_gated(example="@SomeOp | 217556109")
        if not target:
            return saved_any

        async def _add_one():
            await utils.init_db()

            async def work(client):
                try:
                    person = await resolve_watch_person(
                        client, target, confidence="high"
                    )
                except WatchResolveError as e:
                    ui.err(str(e))
                    return None
                via = person.pop("via", None)
                if via and str(via).startswith("local"):
                    ui.warn(
                        f"Resolved via {via} "
                        "(Telegram resolve skipped/blocked)"
                    )
                return await upsert_watch_user(
                    person,
                    source="menu_monitor",
                    labels=["operator"],
                    note=None,
                )

            return await _with_client(work)

        row = run_async(_add_one())
        if row:
            saved_any = True
            ui.ok(
                i18n.t(
                    "monitor_add_ok",
                    id=row["user_id"],
                    user=row.get("username") or "-",
                )
            )
        if not ui.prompt_yes_no(i18n.t("monitor_add_another"), default=False):
            break
    if saved_any:
        async def _show():
            await utils.init_db()
            display_watchlist(await list_watchlist(min_confidence="high"))

        run_async(_show())
    return saved_any


def _monitor_show_submenu(count: int) -> None:
    """Numbered Monitor submenu — plain language, not list|add|hunt jargon."""
    from rich.table import Table
    from rich import box as rbox

    ui.tip(i18n.t("monitor_status", n=count))
    if count == 0:
        ui.warn(i18n.t("monitor_empty"))
    else:
        ui.tip(i18n.t("monitor_howto"))

    t = Table(
        box=rbox.ROUNDED,
        show_header=True,
        header_style="bold cyan",
        border_style="cyan",
        title=f"[bold cyan]{i18n.t('act_monitor')}[/bold cyan]",
        expand=True,
        pad_edge=True,
        padding=(0, 1),
    )
    t.add_column("#", style="bold cyan", justify="right", width=3)
    t.add_column(i18n.t("monitor_action"), style="bold white", min_width=22)
    t.add_column(i18n.t("col_desc"), style="white", ratio=1, overflow="fold")
    rows = (
        ("1", "monitor_opt_1", "monitor_desc_1", count > 0),
        ("2", "monitor_opt_2", "monitor_desc_2", True),
        ("3", "monitor_opt_3", "monitor_desc_3", count > 0),
        ("4", "monitor_opt_4", "monitor_desc_4", count > 0),
        ("0", "monitor_opt_0", "menu_back", True),
    )
    for num, name_k, desc_k, enabled in rows:
        if enabled:
            style_num = (
                f"[bold bright_green]{num}[/bold bright_green]"
                if num in ("2", "3")
                else num
            )
            t.add_row(style_num, i18n.t(name_k), i18n.t(desc_k))
        else:
            t.add_row(
                f"[dim]{num}[/dim]",
                f"[dim]{i18n.t(name_k)}[/dim]",
                f"[dim]—[/dim]",
            )
    ui.console.print(t)


def _menu_monitor_operators():
    """Guided Monitor (menu 3): see list · save · find again."""
    from modules.research_guide import print_brief

    ui.section(i18n.t("act_monitor"), i18n.t("monitor_sub"))
    try:
        print_brief("monitor")
    except Exception:
        pass

    try:
        while True:
            count = run_async(_monitor_count())
            _monitor_show_submenu(count)
            if count == 0:
                choice = ui.prompt_choice(
                    i18n.t("choose_option"),
                    choices=["0", "2"],
                    default="2",
                    guide_text="[0·2 · default 2]",
                )
            else:
                choice = ui.prompt_choice(
                    i18n.t("choose_option"),
                    choices=["0", "1", "2", "3", "4"],
                    default="3",
                    guide_text=i18n.t("monitor_guide"),
                )
            if choice == "0":
                return
            if choice == "1":
                if count == 0:
                    ui.warn(i18n.t("monitor_empty"))
                else:
                    _monitor_list()
            elif choice == "2":
                saved = _monitor_add_loop()
                if saved and ui.prompt_yes_no(
                    i18n.t("monitor_offer_hunt"), default=True
                ):
                    _monitor_run_hunt(deep=False)
            elif choice == "3":
                if count == 0:
                    ui.warn(i18n.t("monitor_empty"))
                    if ui.prompt_yes_no(
                        i18n.t("monitor_need_save_first"), default=True
                    ):
                        saved = _monitor_add_loop()
                        if saved:
                            _monitor_run_hunt(deep=False)
                else:
                    _monitor_run_hunt(deep=False)
            elif choice == "4":
                if count == 0:
                    ui.warn(i18n.t("monitor_empty"))
                else:
                    _monitor_run_hunt(deep=True)
            # Loop back to Monitor submenu until user picks 0
    except Exception as e:
        ui.err(i18n.t("error", e=e))


def _monitor_run_hunt(*, deep: bool = False) -> None:
    """Quick = dialogs only; deep = optional pack + extras + fingerprints."""
    if deep:
        ui.tip(i18n.t("monitor_hunt_deep_tip"))
        pack = (
            ui.prompt_str(
                i18n.t("monitor_hunt_pack"),
                default="",
                empty_hint=ui.guide(i18n.t("empty_none")),
            )
            or None
        )
        extra = ui.prompt_str(
            i18n.t("monitor_hunt_extra"),
            default="",
            empty_hint=ui.guide(i18n.t("empty_none")),
        )
        extras = [x.strip() for x in extra.split(",") if x.strip()]
        max_soft = ui.prompt_int(i18n.t("monitor_hunt_max"), 15)
        use_fp = True
        use_common = True
        min_conf = "medium"
        msg_limit = 60
    else:
        max_soft = 8
        ui.tip(i18n.t("monitor_hunt_quick_tip", n=max_soft))
        pack = None
        extras = []
        use_fp = False
        use_common = True
        min_conf = "high"
        msg_limit = 40

    run_async(
        _run_watch_hunt(
            extra_targets=extras,
            pack=pack,
            max_soft=max_soft,
            message_limit=msg_limit,
            min_confidence=min_conf,
            use_common_chats=use_common,
            use_dialogs=True,
            use_fingerprints=use_fp,
            output=None,
            force_save=True,
            no_save=False,
        )
    )
    ui.ok(i18n.t("monitor_hunt_done"))
    # Pivot offer: pull @ from watchlist; fall back to DB extract (incl. soft/low).
    run_async(
        _offer_monitor_pivot(limit=3)
    )


def _menu_sessions():
    """Create / open / catalog investigation sessions under output/session/."""
    import config
    from modules import inv_session
    from modules.investigation import display_cases, list_cases, show_case_detail

    inv_session.ensure_root()
    while True:
        ui.banner(compact=True)
        ui.show_session_panel(inv_session.get_active(), cfg=config.reload_config())
        table = ui._menu_table("sess_title")
        table.add_column("#", style="bold cyan", justify="right", width=3, no_wrap=True)
        table.add_column(i18n.t("col_module"), style="bold white", min_width=18, no_wrap=True)
        table.add_column(i18n.t("col_desc"), style="white", ratio=1, overflow="fold")
        ui._menu_cat(table, "sess_cat_manage", "sess_cat_manage_tip", first=True)
        table.add_row("1", i18n.t("sess_act_create"), i18n.t("sess_desc_create"))
        table.add_row("2", i18n.t("sess_act_list"), i18n.t("sess_desc_list"))
        table.add_row("3", i18n.t("sess_act_open"), i18n.t("sess_desc_open"))
        table.add_row("4", i18n.t("sess_act_close"), i18n.t("sess_desc_close"))
        ui._menu_cat(table, "sess_cat_maintain", "sess_cat_maintain_tip")
        table.add_row("5", i18n.t("sess_act_cleanup"), i18n.t("sess_desc_cleanup"))
        table.add_row("6", i18n.t("sess_act_delete_all"), i18n.t("sess_desc_delete_all"))
        table.add_row("7", i18n.t("sess_act_export"), i18n.t("sess_desc_export"))
        ui._menu_sep(table)
        table.add_row("0", i18n.t("sess_act_back"), i18n.t("menu_back"))
        ui.console.print(table)
        choice = ui.prompt_choice(
            i18n.t("choose_option"),
            choices=["0", "1", "2", "3", "4", "5", "6", "7"],
            default="2",
            guide_text=i18n.t("guide_sessions"),
        )
        if choice == "0":
            return
        if choice == "1":
            name = ui.prompt_str(
                i18n.t("sess_prompt_name"),
                default="",
                empty_hint=ui.guide(i18n.t("sess_name_hint")),
            ).strip()
            if not name:
                ui.warn(i18n.t("sess_name_required"))
                continue
            target = ui.prompt_str(
                i18n.t("sess_prompt_target"),
                default="",
                empty_hint=ui.guide(i18n.t("empty_optional")),
            ).strip()
            meta = inv_session.create_session(name, target=target or None, activate=True)
            ui.ok(i18n.t("sess_created", name=meta["name"], path=meta["path"]))
            continue
        if choice == "2":
            rows = list_cases()
            display_cases(rows)
            if rows:
                idx = ui.prompt_int("#", 1)
                if 1 <= idx <= len(rows):
                    show_case_detail(rows[idx - 1])
                    if ui.prompt_yes_no(i18n.t("sess_set_active_ask"), default=True):
                        inv_session.set_active(rows[idx - 1]["id"])
                        ui.ok(i18n.t("sess_activated", name=rows[idx - 1].get("name")))
            click.pause(info=i18n.t("press_enter"))
            continue
        if choice == "3":
            rows = list_cases()
            display_cases(rows)
            if not rows:
                continue
            idx = ui.prompt_int("#", 1)
            if 1 <= idx <= len(rows):
                inv_session.set_active(rows[idx - 1]["id"])
                show_case_detail(rows[idx - 1])
                ui.ok(i18n.t("sess_activated", name=rows[idx - 1].get("name")))
            continue
        if choice == "4":
            prev = inv_session.close_active()
            if prev:
                ui.ok(i18n.t("sess_closed", id=prev))
            else:
                ui.warn(i18n.t("sess_none"))
            continue
        if choice == "5":
            preview = inv_session.cleanup_orphans(dry_run=True)
            ui.warn(
                i18n.t(
                    "sess_cleanup_preview",
                    n=len(preview.get("orphans_found") or []),
                    m=len(preview.get("migrated_cases") or []),
                )
            )
            for p in (preview.get("orphans_found") or [])[:25]:
                ui.console.print(f"  [dim]·[/dim] {p}")
            if (preview.get("orphans_found") or preview.get("migrated_cases")) and ui.prompt_yes_no(
                i18n.t("sess_cleanup_confirm"), default=False
            ):
                result = inv_session.cleanup_orphans(dry_run=False)
                ui.ok(
                    i18n.t(
                        "sess_cleanup_done",
                        deleted=len(result.get("orphans_deleted") or []),
                        migrated=len(result.get("migrated_cases") or []),
                    )
                )
            else:
                ui.tip(i18n.t("sess_cleanup_skipped"))
            continue
        if choice == "6":
            n = len(inv_session.list_sessions(limit=500))
            if n == 0:
                ui.warn(i18n.t("cases_empty"))
                continue
            ui.warn(i18n.t("sess_delete_all_warn", n=n, path=str(inv_session.SESSIONS_ROOT)))
            if not ui.prompt_yes_no(i18n.t("sess_delete_all_confirm"), default=False):
                ui.tip(i18n.t("sess_cleanup_skipped"))
                continue
            if not ui.prompt_yes_no(i18n.t("sess_delete_all_confirm2"), default=False):
                ui.tip(i18n.t("sess_cleanup_skipped"))
                continue
            result = inv_session.delete_all_sessions()
            ui.ok(i18n.t("sess_delete_all_done", n=result.get("count") or 0))
            continue
        if choice == "7":
            rows = list_cases()
            display_cases(rows)
            sid = None
            if rows:
                idx = ui.prompt_int("#", 1)
                if 1 <= idx <= len(rows):
                    sid = rows[idx - 1]["id"]
            if not sid:
                active = inv_session.get_active()
                sid = active["id"] if active else None
            if not sid:
                ui.warn(i18n.t("sess_none"))
                continue
            try:
                zpath = inv_session.export_session_zip(sid)
                ui.ok(i18n.t("sess_export_done", path=str(zpath)))
            except Exception as e:
                ui.err(i18n.t("sess_export_fail", e=e))
            click.pause(info=i18n.t("press_enter"))
            continue


def _bootstrap_investigation_session(*, force_prompt: bool = False) -> dict:
    """
    Startup gate: use active investigation session, or create one.

    Always leaves an active session under output/session/.
    Quiet on resume — home session panel shows the details.
    """
    from modules import inv_session
    from rich.table import Table
    from rich import box

    inv_session.ensure_root()
    active = inv_session.get_active()
    if active and not force_prompt:
        # No duplicate ✔ line — panel below is the resume UX
        return active

    ui.console.print(
        f"[bold]{i18n.t('sess_boot_title')}[/bold]  "
        f"[dim]{i18n.t('sess_boot_sub')}[/dim]"
    )
    rows = inv_session.list_sessions(limit=12)
    if rows and not active:
        pick = Table(
            box=box.SIMPLE,
            show_header=True,
            header_style="bold cyan",
            expand=True,
            padding=(0, 1),
        )
        pick.add_column("#", style="bold cyan", justify="right", width=3)
        pick.add_column(i18n.t("home_inv_name"), style="bold white", min_width=14)
        pick.add_column(i18n.t("home_inv_target"), style="white", min_width=10)
        pick.add_column(i18n.t("th_reports"), justify="right", width=7)
        pick.add_column(i18n.t("home_inv_updated"), style="dim", min_width=12)
        for i, r in enumerate(rows[:8], 1):
            mark = "● " if r.get("active") else ""
            pick.add_row(
                str(i),
                f"{mark}{r.get('name') or r.get('id')}",
                str(r.get("target") or "—"),
                str(r.get("reports") or 0),
                str(r.get("updated_at") or "—")[:19],
            )
        pick.add_row("0", i18n.t("sess_act_create"), "—", "—", "—")
        ui.console.print(pick)
        ui.tip(i18n.t("sess_boot_pick_or_create"))
        choice = ui.prompt_str(
            i18n.t("sess_boot_choice"),
            default="0",
            empty_hint=ui.guide("[0=new | #=open]"),
        ).strip()
        if choice.isdigit() and choice != "0":
            idx = int(choice)
            if 1 <= idx <= min(8, len(rows)):
                return inv_session.set_active(rows[idx - 1]["id"])

    name = ui.prompt_str(
        i18n.t("sess_prompt_name"),
        default="",
        empty_hint=ui.guide(i18n.t("sess_name_hint")),
    ).strip()
    if not name:
        name = f"indagine_{inv_session._stamp()}"
    target = ui.prompt_str(
        i18n.t("sess_prompt_target"),
        default="",
        empty_hint=ui.guide(i18n.t("empty_optional")),
    ).strip()
    return inv_session.create_session(name, target=target or None, activate=True)


def _ensure_session_before_investigation(default_name: str | None = None) -> bool:
    """Guarantee an active session before an investigation wizard."""
    from modules import inv_session

    inv_session.ensure_root()
    active = inv_session.get_active()
    if active:
        ui.tip(
            i18n.t(
                "sess_using_active",
                name=active.get("name") or active.get("id"),
                path=active.get("path"),
            )
        )
        return True
    # Should not happen after bootstrap — create immediately
    name = default_name or f"indagine_{inv_session._stamp()}"
    meta = inv_session.create_session(name, activate=True)
    ui.ok(i18n.t("sess_created", name=meta["name"], path=meta["path"]))
    return True


def _show_home_status(cfg: dict) -> None:
    """Compact home: investigation workspace + Telethon auth side by side."""
    from modules import inv_session

    ui.show_session_panel(inv_session.get_active(), cfg=cfg)


def menu():
    """Investigation-first menu — guided cases + advanced tools."""
    import config
    from client import shutdown_shared_client
    from cli.runners import set_client_keepalive
    from modules import inv_session

    set_client_keepalive(True)
    try:
        cfg = config.reload_config()
        if not cfg["configured"]:
            ui.banner()
            ui.warn(i18n.t("env_missing"))
            ui.show_env_status()
            if ui.prompt_yes_no(i18n.t("env_setup_now"), default=True):
                ui.configure_env_wizard()

        # Gate: always start with an investigation session (create or resume)
        ui.banner()
        _bootstrap_investigation_session()

        while True:
            ui.banner(compact=True)
            cfg = config.reload_config()
            _show_home_status(cfg)
            # If closed from menu 4, force recreate before continuing
            if not inv_session.get_active_id():
                _bootstrap_investigation_session()
                continue
            ui.show_main_menu()

            choice = ui.prompt_choice(
                i18n.t("choose_option"),
                choices=["0", "1", "2", "3", "4", "5", "6", "7"],
                default="1",
                guide_text=i18n.t("guide_menu"),
            )

            if choice == "0":
                ui.ok(i18n.t("goodbye"))
                return

            if choice == "1":
                _menu_investigate_known()
                if not ui.prompt_yes_no(i18n.t("return_menu"), default=True):
                    ui.ok(i18n.t("goodbye"))
                    return
                continue

            if choice == "2":
                _menu_investigate_discovery()
                if not ui.prompt_yes_no(i18n.t("return_menu"), default=True):
                    ui.ok(i18n.t("goodbye"))
                    return
                continue

            if choice == "3":
                _menu_monitor_operators()
                if not ui.prompt_yes_no(i18n.t("return_menu"), default=True):
                    ui.ok(i18n.t("goodbye"))
                    return
                continue

            if choice == "4":
                _menu_sessions()
                continue

            if choice == "5":
                stay = _advanced_menu_loop()
                if stay is False:
                    ui.ok(i18n.t("goodbye"))
                    return
                continue

            if choice == "6":
                from modules.research_guide import show_guides_interactive

                show_guides_interactive()
                continue

            if choice == "7":
                stay = _system_menu_loop()
                if stay is False:
                    ui.ok(i18n.t("goodbye"))
                    return
                continue
    finally:
        # Shutdown on the same sticky loop that connected Telethon
        try:
            run_async(shutdown_shared_client(reclaim=True, verbose=True))
        except Exception:
            pass
        set_client_keepalive(False)
        runners.close_menu_loop()

