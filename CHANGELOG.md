# Changelog

Repo: [hackerpunk2019/punkgram](https://github.com/hackerpunk2019/punkgram)  
Author: [@hackerpunk2019](https://github.com/hackerpunk2019) — PhD Curzi Fernando L.

Format: newest first.

## v0.5.0-test — 2026-12-15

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
