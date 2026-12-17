# PunkGram

**HackerPunk Telegram OSINT Toolkit** — CLI (and local web UI) for profiling, member enum, message/media harvest, broadcast intel, cybercrime discovery, **automated OSINT chains**, and **operator watchlists** (cross-channel hunt).

![PunkGram menu](docs/screenshots/01-menu.png)

| | |
|---|---|
| **Version** | `v0.5.2-test` |
| **Author** | [@hackerpunk2019](https://github.com/hackerpunk2019) — PhD Curzi Fernando L. |
| **Lab** | HackerPunk Lab |
| **Blog** | [hackerpunk.it](https://hackerpunk.it) |
| **GitHub** | [hackerpunk2019/punkgram](https://github.com/hackerpunk2019/punkgram) |
| **License** | [MIT](LICENSE) |
| **Stack** | Python 3.10+, Telethon, Click, Rich, Flask |

> Authorized / lab OSINT use only. Do not use against targets without permission.

---

## How it works

PunkGram is a **Telegram OSINT** toolkit (authorized / lab use). It does **not** “download every subscriber”: on many channels the member list is hidden. Instead it **rebuilds leads** (people, bots, links, reappearances) from multiple APIs and stores them in a readable **case** folder.

It logs in with **your** Telegram account (Telethon) and runs **locally**.

1. **Resolve** the target (`@user`, `t.me/…`, invite `t.me/+…`, dialog title, or numeric id).
2. **Collect** with modules (profile, members if visible, intel, people-hunt, messages/media…).
3. **Aggregate** people by `user_id` with **confidence** and **sources**.
4. **Save** under `output/session/<id>/` (active investigation session) → `reports/`, `media/`, `photos/`, `stories/`, `pivot/`, `dossier.md` + HTML graph + JSON. Guided runs also create `runs/<target>_<stamp>/`.
5. **Follow** HIGH / confirmed users → watchlist → hunt / Sherlock+Maigret+Holehe pivot (+ advanced OSINT footprint).

**Input gate:** bad target/pack → error, **no** Telegram search starts.  
**FloodWait:** no silent sleep loops — skip the step and continue.  
**Investigation sessions:** menu **4** — create/open/export; all artifacts stay under `output/session/` (no loose `output/media` trees).  
**Telegram login sessions:** after each run, temporary Telethon clones are deleted; only the login `.session` remains.

Full guide (reports, confidence, CLI flags): **[`docs/USAGE.md`](docs/USAGE.md)**.

---

## How to use

### One-time setup

```bash
git clone https://github.com/hackerpunk2019/punkgram.git
cd punkgram
python3 -m venv venv
source venv/bin/activate
pip install -r requirements.txt
# Telethon, Rich, Pillow/piexif, aiosqlite, sherlock-project,
# Flask + Waitress (local UI: python punkgram.py web)

python punkgram.py config          # API_ID, API_HASH, PHONE
python punkgram.py                 # menu → 7 System → 1 TEST (login check)
```

Create an app at [my.telegram.org/apps](https://my.telegram.org/apps), then configure `.env`:

```env
API_ID=12345678
API_HASH=xxxxxxxxxxxxxxxxxxxxxxxxxxxxxxxx
PHONE=+391234567890
SESSION_NAME=punkgram-session
LANGUAGE=en
```

### Three ways to work

| Mode | Command | When |
|------|---------|------|
| **Guided menu** | `python punkgram.py` | Daily use |
| **CLI** | `python punkgram.py people-hunt -t @channel --save` | Scripts / precision |
| **Local web UI** | `python punkgram.py web` → http://127.0.0.1:8787/ | Browser dashboard |

### Main menu

| # | Item | Use when |
|---|------|----------|
| **1** Known target | You already have a channel/group/user → full case |
| **2** Discover | No seed → keyword pack (fraud, hacktivism…) → chain |
| **3** Monitor | Watch operators — **1** list · **2** save · **3** find again · **4** deep hunt |
| **4** Sessions | Create / open / export investigation sessions under `output/session/` |
| **5** Advanced | Raw modules — profile, hunt, pivot, bulk/live/phone (**12–14**) |
| **6** Guides | In-tool playbooks (“where do I start?”) |
| **7** System | test, config, language, session cleanup |

**Typical flow:** `1` → enter `@channel` or invite → optional message keyword → follow prompts → open `output/session/…/runs/…/dossier.md` and accordion/graph HTML.

Press Enter at the menu for **1 Known target**. Artifacts land in the **active session** (`reports/`, `media/` including profile avatar, JSON, `dossier.md`). On start of 1/2/3 a playbook is shown; catalog: menu **6** or `python punkgram.py guides`.

### Quick path

1. (Optional) menu **6 Guides** if you are unsure where to start.
2. `python punkgram.py` → **1 Known target** (or **2 Discover** with no seed).
3. Enter `@` / invite `t.me/+…` / title / id.
4. Open **`dossier.md`** / accordion HTML under `output/session/…`.
5. Add only **HIGH** (or confirmed membership) users to the **watchlist**, then **3 Monitor**.

---

## Reading reports (aggregate identities)

On broadcast channels with a hidden member list you see **aggregate identities**, not an official roster:

| Confidence | Meaning | Action |
|------------|---------|--------|
| **HIGH** | Admin/creator or **confirmed** membership (e.g. linked discussion) | Priority → watchlist |
| **MEDIUM** | Mention, peek, forward, reaction… | Lead to develop |
| **LOW** | Weak / lookalike matches | Verify — often noise |

**Sources** explain *how* we found them — not that they are staff.

PunkGram merges admin lists, **linked discussion** roster, invite peek, mentions, forwards, reactions, and related paths into one row per `user_id`.

---

## Video demo

Two-part demo (1080p):

### Part 1
[![PunkGram demo — Part 1](docs/video/punkgram-demo-parte1.gif)](docs/video/punkgram-demo-parte1.mp4)

📥 [Download Part 1](docs/video/punkgram-demo-parte1.mp4)

### Part 2
[![PunkGram demo — Part 2](docs/video/punkgram-demo-parte2.gif)](docs/video/punkgram-demo-parte2.mp4)

📥 [Download Part 2](docs/video/punkgram-demo-parte2.mp4)

📖 [Video notes](docs/VIDEO.md)

---

## Screenshots

### Main menu
![Menu](docs/screenshots/01-menu.png)

### People-hunt (broadcast / NoName-style)
![People-hunt](docs/screenshots/02-people-hunt.png)

### Quick setup
![Setup](docs/screenshots/03-setup.png)

### Modules overview
![Modules](docs/screenshots/04-modules.png)

---

## Modules (CLI / Advanced menu)

| Command | Description |
|---------|-------------|
| `profile` | Lookup user / bot / channel / group (+ common chats) |
| `members` | Enum members + admins (megagroup) |
| `messages` | Download / filter messages |
| `media` | Download media + EXIF / GPS |
| `channel-intel` | Broadcast pivots: linked chat, bots, signatures, related dialogs |
| `people-hunt` | Alternate API paths (linked discussion, reactions, forwards, peek, GetParticipant) |
| `cybercrime` | Threat-intel channel discovery (keyword packs) |
| `chain` | Automated chain → dossier + graph (+ case folder) |
| `watchlist` | Operator watchlist — `list` / `add` / **`hunt`** |
| `track` | Channel fingerprint + re-resolve |
| `pivot` | Username → **Sherlock** (cross-platform) |
| `guides` | Research playbooks (interactive or `-t overview\|known\|…`) |
| `web` | Local Flask UI (`http://127.0.0.1:8787/`) — jobs, cases, reclaim |
| `session-reclaim` | Free `sessions/run_*` clones + VACUUM |
| `config` / `lang` / `credits` | System |

CLI flags: [`docs/USAGE.md`](docs/USAGE.md) · Changelog: [`CHANGELOG.md`](CHANGELOG.md) · Business: [`BUSINESS_PLAN.md`](BUSINESS_PLAN.md) · API: [`ROADMAP_API.txt`](ROADMAP_API.txt)

### Example commands

```bash
# Lookup & content
python punkgram.py profile  -t @username --save
python punkgram.py members  -t @somegroup --max-members 50 --preview 20 --save
python punkgram.py messages -t @channel -l 50 -k keyword --since 2024-01-01 --save
python punkgram.py media    -t @channel -l 5 --max-mb 15 --timeout 120 --save

# Broadcast / closed lists
python punkgram.py channel-intel -t 'https://t.me/+INVITE' --join-invite -l 200 --save
python punkgram.py people-hunt   -t 'https://t.me/+INVITE' --join-invite --save
python punkgram.py people-hunt -t 'NoName057(16)' --invite-link 'https://t.me/+HASH' --peek-session other-session --save

# Structural pipeline
python punkgram.py cybercrime --pack fraud --deep --max-queries 8 --save
python punkgram.py chain -p fraud --pick 2
python punkgram.py watchlist add -t @SomeOp --label operator
python punkgram.py watchlist hunt --pack fraud --save
python punkgram.py watchlist list

# Fingerprint / re-resolve
python punkgram.py track add -t @channel -L watched --save
python punkgram.py track resolve -i CHANNEL_ID

# Sherlock pivot
python punkgram.py pivot -u some_user --save
python punkgram.py pivot --from-json output/people_hunt_….json --limit 3 --save

# System
python punkgram.py lang en
python punkgram.py session-reclaim
python punkgram.py web
```

### Common flags

| Flag | Effect |
|------|--------|
| `-t` / `--target` | `@user` · `t.me/…` · `t.me/+INVITE` · dialog title · id |
| `--join-invite` | Auto-join private invite |
| `--save` / `--no-save` / `-o PATH` | JSON save control |
| `--db` | Also SQLite (profile / members / messages) |

### Target formats

- `@username`
- `https://t.me/name`
- `https://t.me/+INVITE` (use `--join-invite` if not a member yet)
- Channel title (if already in dialogs)
- Numeric user/channel id

### Isolated sessions

Each run clones `SESSION_NAME.session` into `sessions/<name>/run_<pid>_*.session`. Parallel processes do not share Telethon’s SQLite; auth is synced back to the canonical file on exit, then the clone is removed.

---

## Output layout

```
output/cases/<kind>_<slug>_<timestamp>/
  manifest.json      # index
  dossier.md         # human summary
  *_graph.html       # channel↔people graph (browser)
  *.json             # machine-readable data
  media/             # photos + EXIF/GPS when present
```

Also: ad-hoc JSON under `output/`, Sherlock under `output/pivot/`, SQLite `output/telegram_osint.db`.  
`output/`, `logs/`, `sessions/`, `*.session`, `.env` are gitignored.

---

## Project layout

```
punkgram/
├── punkgram.py              # CLI + guided menu (entry point)
├── ui.py / i18n.py          # Branding, menus, EN/IT UI strings
├── client.py                # Telethon + isolated sessions + resolve
├── config.py / utils.py
├── modules/                 # profile, people_hunt, cybercrime, chain, …
├── web/                     # Local Flask UI
├── docs/
│   ├── USAGE.md             # Full English usage guide
│   ├── VIDEO.md
│   ├── screenshots/
│   └── video/
├── ROADMAP_API.txt
├── BUSINESS_PLAN.md
├── LICENSE
└── requirements.txt
```

---

## Versions

| Tag | Notes |
|-----|-------|
| `v0.1.0-test` | Baseline: profile, members, messages, media, channel-intel |
| `v0.2.0-test` | People-hunt + API roadmap |
| `v0.3.0-test` | Cybercrime discovery + channel fingerprints |
| `v0.4.0-test` | CHAIN + watchlist hunt + structural pipeline menu |
| `v0.4.1-test` | Guided investigations, case folders, HTML graph, Sherlock, report UX |
| `v0.5.2-test` | Session-only artifacts, deep identity/stories, soft pivot, live/bulk/phone OSINT |
| `v0.5.1-test` | Persistent menu client, atomic catalog seq, session ZIP, invite health |
| `v0.5.0-test` | CLI split, Mentions/Recent/Contacts + msg Search, forward-chain, PDF/STIX, CI |
| `v0.4.2-test` | FloodWait abort, linked→people, input gate, session reclaim, **web UI** |

See [`CHANGELOG.md`](CHANGELOG.md).

---

## Disclaimer

Built for **authorized OSINT exercises** and hardening. The operator is responsible for laws, Telegram ToS, and authorized scope.

---

## Credits

**PunkGram** — HackerPunk Lab  
Author: **@hackerpunk2019 — PhD Curzi Fernando L.**  
Blog: [https://hackerpunk.it](https://hackerpunk.it)  
GitHub: [https://github.com/hackerpunk2019/punkgram](https://github.com/hackerpunk2019/punkgram)

Reference methodology: Telegram OSINT toolkit articles (Hackers-Arise).
