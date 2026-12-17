# PunkGram — Usage guide

**Version:** `v0.5.2-test` — session-only artifacts · deep identity · pivot S+M+H+advanced · live/bulk/phone  

**Repo:** [github.com/hackerpunk2019/punkgram](https://github.com/hackerpunk2019/punkgram) · **Author:** [@hackerpunk2019](https://github.com/hackerpunk2019)  
**Changelog:** [`../CHANGELOG.md`](../CHANGELOG.md)

---

## What PunkGram is

A **Telegram OSINT** toolkit for authorized / lab use. It does **not** dump every subscriber: on many threat channels the member list is hidden. PunkGram **rebuilds leads** (people, bots, links, reappearances) from multiple APIs and stores them in a readable **case** folder.

It uses **your** Telegram account via Telethon and runs **locally**.

---

## How it works

1. **Resolve** the target (`@user`, `t.me/…`, invite `t.me/+…`, dialog title, or numeric id).
2. **Collect** with modules (profile, members if visible, intel, people-hunt, messages/media…).
3. **Aggregate** people by `user_id` with **confidence** and **sources**.
4. **Save** under `output/session/<id>/` (or `…/runs/<run>/` for guided cases) → `reports/`, `media/`, `photos/`, `stories/`, `pivot/`, `dossier.md` + HTML.
5. **Follow** HIGH / confirmed users → watchlist → hunt / Sherlock+Maigret+Holehe (+ advanced OSINT footprint). Soft `@` (contacts/homonym) can still be offered for pivot when no high/medium handles exist.

| Safeguard | Behavior |
|-----------|----------|
| **Input gate** | Invalid target/pack/number → error; **no** Telegram search starts |
| **FloodWait** | No silent sleep loops — skip the step and continue |
| **Investigation sessions** | All recovered files under `output/session/` only (`telegram_osint.db` + `web_jobs/` stay at `output/` root) |
| **Telethon sessions** | After each run, delete `sessions/.../run_*` clones; keep canonical login `.session` |

---

## Getting started

```bash
cd punkgram
source venv/bin/activate
python punkgram.py          # guided menu (default → 1 Known target)
python punkgram.py --help
python punkgram.py <cmd> -h
python punkgram.py session-reclaim
python punkgram.py web               # http://127.0.0.1:8787/
```

### Local web UI

```bash
python punkgram.py web
python punkgram.py web --port 8787
```

Dashboard: run profile / members / channel-intel / people-hunt / cybercrime; list jobs and cases; reclaim sessions.  
API: `GET /api/health`, `POST /api/run/<kind>`, `POST /api/session/reclaim`. Input gate applies (bad input → HTTP 400).

### Three ways to work

| Mode | Command | When |
|------|---------|------|
| Guided menu | `python punkgram.py` | Daily use |
| CLI | `python punkgram.py people-hunt -t @channel --save` | Scripts |
| Web UI | `python punkgram.py web` | Browser |

### Main menu

| # | Item | Use when |
|---|------|----------|
| **1** Known target | You already have `@` / invite / title / id |
| **2** Discover | Unknown surface → keyword pack → chain |
| **3** Monitor | Watch operators — numbered: see list · save · find again |
| **4** Sessions | Create / open / export `output/session/` workspaces |
| **5** Advanced | Single modules (+ **12** bulk search · **13** live monitor · **14** phone OSINT) |
| **6** Guides | Playbooks: how to proceed |
| **7** System | test / config / language / session cleanup |

**Messages keyword:** Advanced → Messages, and guided Known-target step 5, accept an optional keyword filter (empty = recent posts). Profile avatar is stored under `photos/` and mirrored into `media/profile_<id>.jpg`.

**Typical paths**

1. Known seed → **1** (end-to-end case)
2. Hidden members → **1** (auto intel + people-hunt)
3. Unknown surface → **2 Discover**
4. Tracking → **3 Monitor** → optional pivot
5. Unsure → **6 Guides**

```bash
python punkgram.py guides
python punkgram.py guides -t overview
python punkgram.py guides -t hidden
```

### Case folder (`output/cases/`)

Investigations **1** / **2** (and `chain` without `--out-dir`) create:

```
output/cases/<kind>_<slug>_<timestamp>/
├── manifest.json
├── dossier.md
├── 01_profile.json …
├── *_graph.html
└── media/
```

Menu **4 My cases** lists manifests and paths.

---

## Quick start (4 steps)

| Step | You do | You get |
|-----:|--------|---------|
| **0** | (Optional) menu **6** or `guides` | Playbooks |
| **1** | `python punkgram.py` → **1 Known target** | Wizard → profile → people → graph |
| **2** | Enter `@channel`, `t.me/+…`, title, or id | Resolve even if public `@` is gone / FloodWait |
| **3** | Follow prompts | Folder `output/cases/…` |
| **4** | Open `dossier.md` and `*_graph.html` | Summary + channel↔people graph |

No seed yet → menu **2 Discover**. Operators already known → menu **3 Monitor**.

---

## Reading reports — aggregate identities

The **Aggregate identities (N)** table is **not** “all official subscribers.”

On closed broadcasts Telegram often hides the member list. PunkGram:

1. Collects signals from **many API paths** (admins, invite peek, mentions, forwards, reactions, participant search, **linked discussion**, …);
2. **Merges** hits for the same `user_id`;
3. Shows the result as **aggregate identities**.

These are **leads tied to the channel**, not a full roster. Not everyone is staff; not everyone is necessarily a member.

### Confidence (HIGH / MEDIUM / LOW)

| Level | Meaning | Action |
|-------|---------|--------|
| **HIGH** | Admin/creator **or** membership **confirmed** on this target | Priority: watchlist, profile, track |
| **MEDIUM** | Useful lead: mention, invite peek, forward, reaction, GetParticipant, linked discussion (non-staff) | Develop further |
| **LOW** | Weak brand / lookalike search | Verify first — often noise |

On broadcasts with a **linked discussion megagroup**, scraped members appear as source `linked_discussion` and rise to **HIGH** when membership is confirmed.

Practical rule: start with **HIGH + confirmed**. Leave LOWs until confirmed.

### “In channel” (membership)

| Mark | Meaning |
|------|---------|
| **✔ confirmed** | Verified present on *this* target |
| **? unverified** | Found via other paths; no membership proof |
| **✖ not in this channel** | Checked and excluded |
| **unknown** | Could not verify |

### Sources

Sources explain *how* we found the person — **not** “is admin” or “is subscribed.”

| Typical source | Plain meaning |
|----------------|---------------|
| listed as admin/owner | Staff exposed by the API |
| linked discussion | Roster (or staff) from the linked megagroup |
| invite preview | Seen in pre-join invite sample |
| mentioned in posts/about | Cited in channel content |
| forward / reaction | Forward origin or reacted to a post |
| participant search | Found via participant search (when allowed) |
| similar name in Telegram search | Weak name/brand match |

### Report artifacts

| File | Purpose |
|------|---------|
| Terminal tables | Numbered **REPORT #n** blocks with “what you are reading” |
| `dossier.md` | Markdown case summary |
| `*.json` | Machine-readable archive |
| `*_graph.html` | Interactive channel↔people graph |
| `manifest.json` | Case index (steps, counts, paths) |

### Suggested workflow on a report

1. Read the legend / “how to read” panel.
2. Filter mentally: **HIGH + ✔** first.
3. Save those ids to **watchlist**.
4. Open the **HTML graph**.
5. Optional: **pivot** Sherlock on useful `@` handles.
6. **Monitor / hunt** for reappearances on soft groups.

---

## `.env` configuration

```bash
python punkgram.py config
python punkgram.py lang en          # or: it
```

| Key | Example | Notes |
|-----|---------|-------|
| `API_ID` | `12345678` | Numeric, from my.telegram.org |
| `API_HASH` | `abc...` | 32-char hex |
| `PHONE` | `+39333...` | International format |
| `SESSION_NAME` | `punkgram-session` | Canonical `.session` file |
| `LANGUAGE` | `en` \| `it` | UI language |

**Isolated sessions:** each process clones `SESSION_NAME.session` into `sessions/<name>/run_<pid>_*.session`, works on the clone, syncs auth back on exit, then deletes the clone.

Login check: menu **7 System → 1 TEST**. Config: **7 → 2**.

![Setup](screenshots/03-setup.png)

---

## Allowed targets (`-t` / `--target`)

```
@username
https://t.me/username
https://t.me/+INVITEHASH
'Channel title already in dialogs'
-100xxxxxxxxxx
```

For private invites not yet accepted, add `--join-invite`.

Invalid input is rejected by the **input gate** before any Telethon call.

---

## Common save flags

| Flag | Effect |
|------|--------|
| `--save` | Save JSON without prompting |
| `--no-save` | Never save |
| `-o`, `--output PATH` | Explicit JSON path |
| `--db` | Also SQLite (profile, members, messages) |
| `--join-invite` | Auto-join `t.me/+HASH` |

Without flags, the tool asks whether to save under `output/`.

---

## CLI commands and flags

### 1 — `profile`

User / bot / channel / group card.

```bash
python punkgram.py profile -t @username
python punkgram.py profile -t 'https://t.me/+HASH' --join-invite --save
python punkgram.py profile -t @channel -o output/profile.json --db
```

| Flag | Default | Description |
|------|---------|-------------|
| `-t`, `--target` | (prompt) | Target |
| `--join-invite` | off | Join private invite |
| `--save` / `--no-save` / `-o` | ask | JSON save |
| `--db` | off | SQLite persist |

---

### 2 — `members`

Enum members/admins (megagroup). On closed broadcasts, offers channel-intel.

```bash
python punkgram.py members -t @group --max-members 50 --preview 20 --save
python punkgram.py members -t @channel --no-intel --no-save
```

| Flag | Default | Description |
|------|---------|-------------|
| `--max-members` | `5000` | Cap |
| `--preview` | `50` | Rows on screen |
| `--no-intel` / `--intel` | | Channel-intel offer |
| `--intel-limit` | `200` | Posts for intel |

Monoforum / “Messages” peers are skipped (`CHANNEL_MONOFORUM_UNSUPPORTED`).

---

### 3 — `messages`

Message harvest with filters.

```bash
python punkgram.py messages -t @channel -l 50
python punkgram.py messages -t @channel -k ransomware --since 2024-01-01 --until 2025-12-31 --save
```

| Flag | Default | Description |
|------|---------|-------------|
| `-l`, `--limit` | `100` | Max messages |
| `-k`, `--keyword` | — | Text filter |
| `--since` / `--until` | — | `YYYY-MM-DD` |

---

### 4 — `media`

Download media + EXIF/GPS.

```bash
python punkgram.py media -t @channel -l 5 --output-dir output/media --save
python punkgram.py media -t @channel -l 10 --max-mb 20 --timeout 180 --no-exif
```

| Flag | Default | Description |
|------|---------|-------------|
| `-l`, `--limit` | `5` | Max **media files** |
| `--output-dir` | `output/media` | Download folder |
| `--no-exif` | off | Skip EXIF/GPS |
| `--max-mb` | `15.0` | Skip larger files (`0` = unlimited) |
| `--timeout` | `120` | Per-file timeout (seconds) |

---

### 5 — `channel-intel`

Broadcast pivots: linked chat, bots, signatures, URLs, related dialogs.

```bash
python punkgram.py channel-intel -t 'https://t.me/+INVITE' --join-invite -l 200 --save
python punkgram.py channel-intel -t @channel --linked-members 100 -o output/intel.json
```

| Flag | Default | Description |
|------|---------|-------------|
| `-l`, `--limit` | `200` | Recent posts to analyze |
| `--linked-members` | `200` | Max members from discussion group |

---

### 6 — `people-hunt`

Alternate API paths on broadcast / NoName-style channels. With a linked discussion group, step **2b** merges that roster into aggregate identities (often the richest source).

```bash
python punkgram.py people-hunt -t 'https://t.me/+HASH' --join-invite --save
python punkgram.py people-hunt -t @channel -l 150 --no-alphabet --no-enrich -o output/people.json
python punkgram.py people-hunt -t 'SILENT TRACE' --no-advanced --save
python punkgram.py people-hunt -t 'NoName057(16)' \
  --invite-link 'https://t.me/+HASH' \
  --peek-session second-osint-session \
  --save
```

| Flag | Default | Description |
|------|---------|-------------|
| `-l`, `--limit` | `150` | Posts to scan |
| `--no-alphabet` | off | Skip alphabet search |
| `--no-enrich` | off | Skip `GetFullUser` |
| `--no-advanced` | off | Skip reactions/forwards/homonym/2nd-session peek |
| `--peek-session` | — | Second Telethon session **not** joined |
| `--invite-link` | — | `t.me/+HASH` when `-t` is title/id |

![People-hunt](screenshots/02-people-hunt.png)

> **Invite peek:** the member sample appears only if the account is **not** already in the channel. Use `--peek-session` with a fresh account, or leave the channel first, then run with `t.me/+HASH`.  
> **FloodWait:** `flood_sleep_threshold=0` — on rate-limit, people-hunt/members **skip** the step and keep what was already collected.

---

### 7 — `cybercrime`

Threat-intel channel discovery via keyword packs (+ optional fingerprint).

**Free APIs (always):** `contacts.Search` + `messages.SearchGlobal` (+ hashtag + web `site:t.me`).  
**Optional Premium:** `channels.SearchPosts` — disabled for the run if the account is not Premium.

```bash
python punkgram.py cybercrime --pack hacktivism --max-queries 10 --save
python punkgram.py cybercrime --pack fraud --deep --max-queries 6 --save
python punkgram.py cybercrime --pack ransomware -q lockbit -q cl0p --save
python punkgram.py cybercrime --pack custom -q 'NoName057' -q killnet --max-queries 5
```

| Flag | Default | Description |
|------|---------|-------------|
| `-p`, `--pack` | `hacktivism` | Pack name, `all`, or `custom` |
| `-q`, `--query` | — | Extra queries (repeatable) |
| `--max-queries` | `10` | Query cap |
| `--no-global` / `--no-posts` / `--no-hashtag` / `--no-web` / `--no-about` | | Disable sources |
| `--no-fingerprint` | off | Do not save TRACK fingerprints |
| `--deep` | off | Query variants, username probe, dialog scan, pivot |

Hit ranking prefers **enumerable megagroups**; Telegram **monoforum** peers are demoted. Cybersecurity-news false positives are filtered.

**Note:** Telegram suppresses many classic drug/terror search terms; packs use terms that still surface. Public search may still return 0 kept hits after relevance filtering.

---

### 8 — `chain`

Non-interactive OSINT chain: discovery (or fixed target) → members / people-hunt / channel-intel → operator profiles → media → Markdown dossier + watchlist seed.

```bash
python punkgram.py chain -p fraud --pick 2
python punkgram.py chain -t '@some_channel' --images-only
python punkgram.py chain -p hacktivism --pick 3 --out-dir output/cases/my_run
```

| Flag | Default | Description |
|------|---------|-------------|
| `-p`, `--pack` | `fraud` | Discovery pack |
| `--max-queries` | `6` | Discovery queries |
| `--deep` / `--no-deep` | deep on | Deep discovery |
| `--pick` | `2` | Top soft targets |
| `-t`, `--target` | — | Skip discovery |
| `--message-limit` | `80` | Posts for intel/people |
| `--max-members` | `200` | Members cap |
| `--media-files` | `8` | Media downloads |
| `--images-only` / `--all-media` | images-only | Prefer photos for EXIF/GPS |
| `--out-dir` | `output/cases/chain_<stamp>/` | Case folder |

---

### 9 — `watchlist`

Persist **user id** (even without `@`) + cross-channel hunt on soft surfaces.

```bash
python punkgram.py watchlist list --min-confidence medium
python punkgram.py watchlist add -t @SomeOp -L operator --confidence high
python punkgram.py watchlist hunt --pack fraud --save
python punkgram.py watchlist hunt -t @publicmegagroup --max-soft 20 --save
```

**Hunt** probes: GetCommonChats · soft dialogs · fingerprint DB · optional pack discovery · GetParticipant · ParticipantsSearch · message sender/mention/forward → updates `user_watchlist_sightings`.

---

### 10 — `track`

Multi-signal channel fingerprint + re-resolve after rename/migration.

```bash
python punkgram.py track add -t @channel -L watched --save
python punkgram.py track list -L cybercrime
python punkgram.py track show -i CHANNEL_ID
python punkgram.py track resolve -i CHANNEL_ID
python punkgram.py track purge
```

`resolve` tries: entity id → username history → strict `contacts.Search` → `SearchGlobal` snippets (title overlap required).

---

### 15 — `pivot` (Sherlock)

Cross-platform pivot of Telegram `@` handles via **Sherlock**.

```bash
python punkgram.py pivot -u user1 -u user2 --save
python punkgram.py pivot -s @publicgroup --limit 5 --save
python punkgram.py pivot --from-json output/people_hunt_….json --limit 3 --save
python punkgram.py pivot --extract-only -s @group --limit 50
```

Output: `output/pivot/usernames_*.txt` · `pivot_results_*.json` · `pivot_results_*.csv`.  
Requires `sherlock` on PATH (`pip install -r requirements.txt` includes `sherlock-project`).

---

### System

```bash
python punkgram.py config
python punkgram.py lang en
python punkgram.py credits
python punkgram.py session-reclaim
python punkgram.py web
python punkgram.py menu
```

Connection test = System → **1** (also shows isolated `run_id`). Session cleanup = System → **5**.

---

## Recommended workflows

### A — Structural hunt (fraud / OTP / phishing)

```bash
python punkgram.py cybercrime --pack fraud --deep --max-queries 8 --save
python punkgram.py chain -p fraud --pick 2
python punkgram.py watchlist hunt --pack fraud --save
python punkgram.py watchlist list
```

### B — Closed broadcast (NoName-style)

1. `profile` → metadata  
2. `messages` → recent posts  
3. `channel-intel` → bots / URLs / linked discussion  
4. `people-hunt` → alternate identity paths  
5. `watchlist add` → creator/admin ids  
6. `track add` → fingerprint for re-resolve  
7. `pivot` → Sherlock on found `@` handles  

```bash
python punkgram.py profile -t 'NoName057(16)' --save
python punkgram.py people-hunt -t 'https://t.me/+HASH' --join-invite --save
python punkgram.py track add -t 'NoName057(16)' -L noname
```

### C — Known operator

```bash
python punkgram.py profile -t @SomeOp --save
python punkgram.py watchlist add -t @SomeOp -L vendor
python punkgram.py watchlist hunt -t @RelatedChannel --pack fraud --save
```

---

## Telegram limitations

| Scenario | What happens |
|----------|----------------|
| Megagroup with visible members | `members` enumerates admins + members |
| Broadcast + hidden participants | Use people-hunt (+ linked discussion if present) |
| Broadcast with linked megagroup | people-hunt merges discussion roster → `linked_discussion` |
| FloodWait on GetParticipants / search | Abort/skip step (no 14–30s hang loops) |
| Already a member via invite | `CheckChatInvite` no longer returns the peek sample |
| Public username removed | Resolve via dialog title (unicode-fold) / invite / `track resolve` |
| Stylized title (SILENT TRACE, lookalikes) | `ascii_fold_title` + dialog match |
| Phone / GPS | Often privacy-hidden / EXIF stripped |
| Classic narcotics keywords | Public search often **0 hits** (TG suppression) |
| `SearchPosts` without Premium | Skipped; free APIs remain |
| Ambiguous title (flag variants) | Ask for exact title or numeric id |
| Monoforum / channel “Messages” | Not enumerable — pick remaps to parent broadcast |

See also [`../ROADMAP_API.txt`](../ROADMAP_API.txt).

---

## Video demo

### Part 1
[![PunkGram demo — Part 1](video/punkgram-demo-parte1.gif)](video/punkgram-demo-parte1.mp4)

### Part 2
[![PunkGram demo — Part 2](video/punkgram-demo-parte2.gif)](video/punkgram-demo-parte2.mp4)

See [VIDEO.md](VIDEO.md).
