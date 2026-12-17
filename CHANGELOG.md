# Changelog

Repo: [hackerpunk2019/punkgram](https://github.com/hackerpunk2019/punkgram)  
Author: [@hackerpunk2019](https://github.com/hackerpunk2019) — PhD Curzi Fernando L.

Format: newest first.

## v0.5.2-test — 2026-12-17

- **Session-only artifacts**: all recovered media/photos/stories/pivot/files/reports land under `output/session/<id>/` (run folders when a case is open). Loose `output/media|photos|pivot|osint_chain` migrated then removed; `maybe_save_json` always binds to an active session
- **Deep Telegram identity**: `modules/tg_identity.py` — FullUser deep fields, photo history, stories (+ EXIF/geo) into profile report; avatar mirrored into case `media/profile_<id>.jpg`
- **Geo intel**: `modules/geo_intel.py` — GPS from media/stories/business + optional `contacts.GetLocated` nearby peers
- **Channel admin log**: `channels.GetAdminLog` (best-effort) in channel-intel report
- **People-hunt advanced**: poll votes + read participants; Gephi forwards edgelist CSV
- **Phone OSINT**: `modules/phone_osint.py` — ResolvePhone / ImportContacts + dorks (+ optional ignorant)
- **Live / bulk**: `modules/live_monitor.py` — multi-channel keyword search + bounded live NewMessage monitor (Advanced **12–14**)
- **Pivot advanced**: `modules/pivot_advanced.py` — breach/domain/reverse-image dorks + Wayback CDX / GitHub / Gravatar footprint in unified S+M+H report
- **Soft-lead pivot**: if no high/medium `@`, offer pivot on contacts/homonym usernames (membership unproven) instead of empty “Nessun username”
- **Investigation UX**: optional keyword filter on messages step; HTML accordion reports; i18n EN/IT for new sections
- **Tests**: session artifact routing, cleanup/migrate legacy dirs, soft-pivot collection (50+ pytest)

## v0.5.1-test — 2026-12-15

- **Home UI**: compact header on loop; dual card (investigation session vs Telegram auth) with reports/next seq/last report
- **Boot UI**: slim identity under logo (no fat Tool/Version/Tagline panel); credits moved to System → 4; resume without duplicate ✔ line
- **Menus reorganized**: main `0–7` contiguous (System=7); advanced pivot=`11`; system `1–5`; sessions table menu
- **Persistent Telethon client** (menu): one connect for the menu lifetime; CLI stays ephemeral (connect/reclaim per command)
- **Sticky menu event loop**: `run_async()` reuses one loop — fixes Telethon `event loop must not change after connection` on menu 2 / chain
- **Pack relevance**: expanded lexicon + relaxed query match (ransomware/stealers/carding/documents); discovery shows channel table with clickable `t.me` links
- **Clickable graphs**: `ui.announce_graph` / `path_link` → OSC-8 `file://` links on all graph exports (chain, intel, people, save)
- **Members≈ column**: cybercrime / track / chain dossier show `participants_count` (GetFullChannel enrich when Search omits it)
- **Nazionalità≈ / Geo≈**: heuristic country/language from title/@/about/flags (`modules/channel_geo.py`); table col `CC` (ISO) + kv `Nazionalità≈` under cybercrime; also track / chain / intel / people-hunt
- **Atomic catalog seq**: `next_seq` + flock; `propose_report_path` peeks only; `allocate_report_path` consumes on real save
- **Session ZIP export**: menu **4 → 7** packs `reports/`, graphs, dossier, manifest
- **Invite health**: expired/invalid/already_member/valid table before join; no InviteHash traceback
- **Tests**: catalog seq + export zip + invite health + home UI

## v0.5.0-test — 2026-12-15

- **Report tables**: all `display_*` use ordered Rich tables (`ui.report_kv` / `report_notes` / `report_table`); no free-form scan chatter inside REPORT fences; fixed related-dialogs / soft-scanned print-in-loop bugs
- **Investigation sessions**: managed store under `output/session/` (`session.json` + `catalog.json` + `reports/`); menu **4** create/open/close/cleanup; guided runs attach to active session
- **Leftover cleanup**: migrate `output/cases/` → `output/session/`; delete unmanaged loose JSON/HTML under `output/`
- **UX SCAN/REPORT**: single Live Status line during collection; `report_begin`/`report_end` fences; module chatter → `ui.scan_log` (no scroll mix)
- **Investigation flow**: `scan_begin` → gather → `scan_end` → `display_*` per step (menu 1)
- **i18n**: `scan_working`, `scan_done`, `report_end_badge` (en/it)
- **Tests**: `tests/test_ui_phases.py` (phase transitions + scan_log quiet)
- **Git**: local repo repaired and synced to `hackerpunk2019/punkgram`
- **CI**: GitHub Actions (`py_compile` + pytest) + `requirements-dev.txt`
- **Unit tests**: `tests/` for input_gate, packs, confidence, PDF, forward-chain
- **CLI split**: `cli/` package (`slug`, `common`, `menu`, `runners`); thin `punkgram.py`
- **people_hunt package**: `modules/people_hunt/` (`engine`, `paths_filters`)
- **API paths**: Mentions / Recent / Contacts filters + channel `messages.Search` keywords (flood-skip)
- **Forward-chain**: bidirectional channel edges + counts in graph export
- **Pro export base**: `dossier.pdf` + `dossier_stix_lite.json` via `modules/pdf_export.py`

## v0.4.2-test — 2026-12-04

- **Monitor UX (menu 3) simplified**: numbered guided flow (`1 list / 2 save / 3 quick hunt / 4 deep hunt`) with default paths and empty-watchlist guard
- **Watchlist add hardened on FloodWait**: `watchlist add -t @user` now falls back to local DB resolution when Telegram username resolve is rate-limited
- **Watch-hunt FloodWait storm guard**: short-circuit related `@ref` resolution after first FloodWait; skip private invite refs not joined; prefer id/dialog candidates
- **Target resolve propagation**: `resolve_entity` re-raises FloodWait to callers so monitor/hunt can stop repeated failing lookups
- Docs updated for new Monitor flow in `README.md` and `docs/USAGE.md`
- **FloodWait abort**: `flood_sleep_threshold=0` — no silent sleep-loops on GetParticipants / hunt; skip and continue
- **Linked discussion → people-hunt**: merge discussion-group members/staff into aggregate identities (source `linked_discussion`, HIGH confidence when membership is confirmed)
- **Unicode title fold**: `ascii_fold_title` + dialog resolve (stylized titles such as SILENT TRACE / lookalikes)
- Smaller alphabet search (fewer GetParticipants storms)
- **Session reclaim**: after each investigation delete `sessions/.../run_*` clones, scrub journal, VACUUM canonical + `gc`; CLI `session-reclaim` / System menu **16**
- **Input gate**: validate target/pack/numbers before Telethon — bad input does not start a search; menu/CLI exception recovery
- **Local web UI**: `punkgram.py web` (Flask + Waitress) — jobs dashboard, cases, session reclaim, API `/api/run/*`
- Resolve: dialog `@username` fallback on FloodWait (no hang)
- Cybercrime anti-FP: drop “Cybersecurity News” channels on stealers/ransomware/… packs
- Docs + `requirements.txt` aligned with venv (Flask/Waitress)
- Chain pick: demote Telegram **monoforum** (`CHANNEL_MONOFORUM_UNSUPPORTED`)

## v0.4.1-test — 2026-12-03

- Menu **6 Guides** + `punkgram.py guides` — in-tool playbooks on how to proceed
- Automatic playbook at the start of investigations 1 / 2 / 3 (known, discover, monitor)
- **Guided investigation** menu (Known target / Discover / Monitor / My cases / Advanced / System)
- Case folders under `output/cases/` with `manifest.json`, `dossier.md`, HTML graph
- Plain-language reports (HIGH/MEDIUM/LOW confidence, membership, sources)
- Documented **aggregate identities** module (people-hunt on hidden lists)
- Interactive channel↔people graph export (`*_graph.html`)
- **Sherlock** pivot (`pivot`) + `sherlock-project` in requirements
- Usage guide: `docs/USAGE.md` (how to use the tool + how to read reports)
- GitHub nick / links updated to **hackerpunk2019**

## v0.4.0-test

- OSINT `chain` + Markdown dossier
- Operator watchlist + cross-channel `watchlist hunt`
- Structural pipeline menu

## v0.3.x

- People-hunt (alternate API paths on broadcasts)
- Channel-intel, cybercrime packs, channel track / fingerprint
- Profile / members / messages / media EXIF-GPS
