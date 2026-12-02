# HelloGitHubTheme

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Website](https://img.shields.io/badge/Website-github.xygalaxy.com-2ea44f)](https://github.xygalaxy.com/)

**A nicer way to browse HelloGitHub** — every project from the official monthly magazine, turned into a searchable, filterable, favoritable card feed.

**Live: <https://github.xygalaxy.com/>** · [中文](README.md) | English

![Home](docs/home.png)

## Why it exists

The official magazine is Markdown, published per issue — digging through back issues means Ctrl+F. This project fetches every issue, reshapes it into a card feed you can filter by category, issue and stars, and adds the browsing features it never had: favorites, a random-project box, and trending boards.

- **Front end** `projects.html`: one file, no framework, no CDN, no build step
- **Back end** `server.py`: Python 3 standard library only, nothing to `pip install` (Pillow is optional — without it icons fall back to placeholders)
- **Data**: fetched and cached into `data/` on first start — no seeded data needed

## Pages

| Page | URL | What it does |
| --- | --- | --- |
| Home | `/` | Browse every project as cards; search, category and issue filters; favorites, mystery box, category map |
| Leaderboard | `/stars` | Local repos ranked by Star / Forks; GitHub-wide daily / weekly / monthly trending |
| Hidden Gems | `/discover` | Curated GitHub repos ranked by clicks; cards show the repo owner on the left and stars / forks / homepage on the right; admins can add, edit, delete and export / bulk-import |
| Issue detail | `/md?issue=128` | Full text of one issue with a sticky table of contents; download the raw Markdown |
| Admin | `/admin` | Overview, per-issue cache management, visual cron editor, live logs |

## Highlights

- **One search box**: matches project name, description, links and repo name, in both languages
- **Favorites**: one shared list across home, leaderboard and issue pages, stored in the browser and browsable by category and issue
- **Hidden Gems**: a board that only accepts GitHub repo links, ranked by clicks; stars / forks / homepage and the first README image (used as icon) can be auto-filled; the board can be exported as JSON and bulk-imported (existing repos are skipped); deleting asks for confirmation in a dialog, with dedupe and click throttling; only admins can add, edit or delete
- **Mystery box**: draws a random project, optionally obscure-only (Star < 1000), with an opening animation
- **Category map**: a nebula-style bubble chart of project count and total stars per category — click to filter
- **Trending boards**: GitHub's own daily / weekly / monthly lists with stars gained in that window
- **Admin entry**: click the logo in the top-left corner 5 times on any page to open /admin (a single click still goes home)
- **Light / dark theme and zh / en switch**: preferences remembered, no flash and no scroll jump on reload

## Quick start

Requires Python 3.7+ (`python3 --version`). No dependencies to install.

Mirrored on both platforms: GitHub `https://github.com/xy-galaxy/HelloGitHubTheme.git` · Gitee (faster in mainland China) `https://gitee.com/onlyzy/hello-git-hub-theme.git`.

### Windows

Double-click `start-server.bat`, then open <http://127.0.0.1:8888/>. Use `stop-server.bat` to stop.

### Linux / macOS

```bash
git clone https://gitee.com/onlyzy/hello-git-hub-theme.git HelloGitHubTheme
cd HelloGitHubTheme
ADMIN_TOKEN=your-password python3 server.py
```

Listens on `0.0.0.0:8888`; the admin console is at `/admin`.

On first start the server fetches all Markdown in the background. During that window the front end falls back to live GitHub data; refresh once it finishes and everything loads from the local cache.

### Docker

```bash
git clone https://gitee.com/onlyzy/hello-git-hub-theme.git HelloGitHubTheme
cd HelloGitHubTheme
docker compose up -d
```

`docker compose down` to stop; `git pull` then `docker compose up -d --build` to rebuild. Plain `docker build` + `docker run` works too — see `docker-compose.yml` for the flags.

**All deployment settings live in `.env`** (shipped with the repo; the defaults work as-is, and it is optional). `docker-compose.yml` is a generic template that never needs editing, so `git pull` will not conflict with your local changes.

<details>
<summary>Deployment notes (volume / permissions / reverse proxy)</summary>

- **Persistence**: mount `./data` at `/app/data` so caches, icons and admin config survive rebuilds
- **Non-root**: the image runs as UID 1000, so the mounted directory must be writable: `chown -R 1000:1000 ./data`
- **Reverse proxy**: map only `127.0.0.1:8888:8888` and put Nginx or Baota in front with SSL
- **Health check**: `/api/status`; the first start fetches data, so allow a few minutes to warm up
- The image ships curl (for fetchers) and Pillow (WebP compression); apt / pip use Tencent Cloud mirrors

</details>

## Configuration

Set these in `.env` (a default copy ships with the repo); when running Python directly, use environment variables of the same name.

| Variable | Description |
| --- | --- |
| `APP_PORT` | Host port, default 8888 (Docker only; the container always listens on 8888) |
| `DATA_DIR` | Data directory, default `./data` (Docker only) |
| `ADMIN_TOKEN` | Admin password. If unset, a random strong password is generated into `data/admin_token.txt` |
| `SYNC_TOKEN` | Token for manual refreshes. If unset, `/api/refresh` only accepts local calls |
| `GH_TOKEN` | GitHub API token — raises Star / website fetching from 60 to 5000 requests per hour |
| `ICON_WORKERS` | Icon download concurrency, default 32 |

Startup flags: `--host` / `--port` (default `0.0.0.0:8888`), `--no-autosync` (skip the startup sync), `--no-scheduler` (disable the built-in scheduler).

Endpoints:

| Endpoint | Description |
| --- | --- |
| `/api/status` | Cache presence, size, age and the result of the last sync |
| `/api/refresh` | Trigger a Markdown sync; `?force=1` for a full refetch, `?token=` required remotely once `SYNC_TOKEN` is set |

## Scheduled tasks

Five jobs run inside the built-in scheduler — no external crontab needed. Times and switches are editable in `/admin` → Scheduled tasks, applied immediately.

| Job | Default schedule | What it does |
| --- | --- | --- |
| Markdown sync | Daily 09:00 / 18:00 | Detects new issues, downloads only files whose sha changed |
| Icon backfill | Daily 04:00 / 22:00 | Scans per-issue icon caches, refetches only incomplete issues, exits at once when all are complete |
| Star / Forks | Daily 03:00 / 12:00 | Full refresh, roughly 25–40 minutes, resumable |
| Project websites | Every 2 hours | Incremental top-up, skips what is already cached |
| GitHub trending | Hourly | Three pages (daily / weekly / monthly), three requests total |

To use system cron instead, add `--no-scheduler` and start from `scripts/crontab.example`.

<details>
<summary>Useful script flags</summary>

```bash
# Markdown sync
python3 scripts/fetch_offline.py --if-stale 5   # skip if synced within 5 hours
python3 scripts/fetch_offline.py --force        # ignore sha, refetch everything
python3 scripts/fetch_offline.py --offline      # rebuild the snapshot from local files

# Project websites (from each repo's About → Website)
python3 scripts/fetch_sites.py --issues 126-128
GH_TOKEN=ghp_xxx python3 scripts/fetch_sites.py --all

# Star / Forks
python3 scripts/update_gh_stats.py              # resume an unfinished run
python3 scripts/update_gh_stats.py --force      # full refetch

# GitHub trending
python3 scripts/fetch_trending.py

# Backfill icons (downloaded and compressed to WebP, jsdelivr first)
ICON_WORKERS=48 python3 scripts/fetch_offline.py --icons-only --icon-issues 0
```

</details>

## Project layout

```
projects.html           # Home page (single-file front end)
admin.html              # Admin console (single file)
server.py               # Server: pages + icon cache + scheduler + admin API
assets/                 # Shared top bar, sidebar and favorites widget
scripts/                # Fetching and statistics scripts
data/                   # Runtime data (git-ignored, mounted as a volume in Docker)
docs/                   # README images
Dockerfile
docker-compose.yml
.env                    # Deployment config (port, concurrency, password; defaults work as-is)
start-server.bat / stop-server.bat
```

Inside `data/`: `offline.js` (Markdown snapshot, read first by the page), `md/` (zh and en sources), `icons/` (WebP / SVG icons per issue), `trending.json`, `gh_stats.json`, `admin_config.json` and the `.log` files.

## Notes

- Admin login uses an in-memory random session cookie — it cannot be derived from the password offline, and you need to log in again after a restart
- Favorites live in `localStorage` only — no cross-device sync
- Failed icon downloads fall back to the owner's avatar or a generated SVG identicon; click a thumbnail to view the original
- GitHub has no trending API, so the script parses `github.com/trending` directly — about 16 entries per window
- `projects.html` also works when opened straight from disk: it reads `data/offline.js` if present, otherwise falls back to live GitHub

## License

Code is [MIT](LICENSE) licensed, Copyright (c) 2026 banTang.

Issue text and project descriptions come from [HelloGitHub](https://github.com/521xueweihan/HelloGitHub); icons belong to their respective authors. The `data/` directory caches that content and is not covered by the MIT license. This is an unofficial third-party site, not affiliated with or endorsed by HelloGitHub.
