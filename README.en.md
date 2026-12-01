# HelloGitHubTheme

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Website](https://img.shields.io/badge/Live_site-github.xygalaxy.com-2ea44f)](https://github.xygalaxy.com/)

**Live site: <https://github.xygalaxy.com/>** · [中文](README.md) | **English**

A browser for the HelloGitHub monthly issues: a **zero-dependency** single-file front end plus a Python standard-library server, with a built-in admin console and scheduler. Data comes from `content/*.md` in the official [521xueweihan/HelloGitHub](https://github.com/521xueweihan/HelloGitHub) repository. No seeded data is required — the server fetches and caches everything on first start.

## Pages

| Page | URL | Description |
|------|-----|-------------|
| Home | `/` | Single-file front end (`projects.html`) for browsing and searching every issue |
| Leaderboard | `/stars` | Local Star / Forks rankings plus GitHub-wide Trending daily/weekly/monthly boards |
| Issue detail | `/md?issue=128` | Full text of one issue with table-of-contents navigation |
| Admin | `/admin` | Overview / content stats / data management / scheduled tasks / logs |

## Features

### Home

- Search and filtering: rounded search box (press `/` to focus, one-click clear), category list, issue jumper (± / input / monthly calendar)
- Result summary line: total projects · projects in the current issue (updates with the selected issue) · shown count
- Sorting: default (issue order) / Star / Forks, applied instantly
- Project cards: title highlights on hover; meta row has “Details” (anchor into the issue page) and “Website” (from the repo's About → Website field); Star / Forks on the right; a star button in the card header saves the project
- **My favorites**: a favorites panel in the top bar, shared across home, leaderboard and issue pages (single `hg_favs` entry in `localStorage`). Supports searching favorites, showing category / issue / stars, relative times (just now / 2h ago / yesterday) and per-item removal; the header shows the total count or the number of search results
- **Mystery box**: draws a random project from the whole collection (optional “obscure only” filter for Star < 1000) with an opening animation, preferring projects not drawn recently
- **Category map**: a nebula-style bubble chart of project count and total stars per category; clicking a bubble filters by that category
- Right sidebar: data overview, leaderboard (Star Top 8 of projects added in the last 3 months, bars normalized to #1), quick links (Galaxy Nav / mystery box) and tips; card headers float into a sticky bar as you scroll
- Chinese/English UI, light/dark theme (remembered), SEO meta tags, back-to-top
- Server-side cache: local markdown loads instantly; if the cache is missing the front end falls back to GitHub online

### Leaderboard `/stars`

- Four tabs: **All repos** (every locally tracked repo, sortable by Star / Forks), **Daily / Weekly / Monthly** (GitHub-wide Trending, showing stars gained today / this week / this month)
- One-click Star / Forks sorting with the active column highlighted
- Added-time filters: presets (all time / last 3 months / last year / last 3 years) plus a custom month range; defaults to the last 3 months
- Instant filtering by repo name; card layout (top-3 accent color, thumbnail, category badge, two-line description, issue and month added); click through to GitHub; cards are also favoritable
- **Filters persist locally**: sort, time preset, custom range, search term and active tab are stored in `localStorage` and restored after refresh
- Top bar hides on scroll down and returns on scroll up; white toolbar stays pinned; back-to-top button

### Issue detail `/md`

- Full text of a single issue; the table of contents and tips stay fixed while scrolling; the top bar hides on scroll like the other pages
- `?lang=zh|en` switches language, `?dl=1` downloads the markdown
- “Back to home” navigates in place; back-to-top is instant

### Admin `/admin`

- **Overview**: KPI cards (issues / icons / snapshots / next sync), manual tasks, run status
- **Content stats**: total projects, issues, average per issue, total Stars / Forks, tracked repos, coverage bars for Star snapshots and icon index, and a Star leaderboard from the latest snapshot
- **Data management**: one table for all issues (zh/en markdown download, project count, WebP/SVG icon coverage, website count, icon and Star/Forks coverage bars, status, sync state, actions) with fluid columns and no horizontal scrolling. Delete markdown / icons / Star / website cache per issue (deleted website entries are refetched on the next sync), run per-issue sync (icons / Star / website), and batch operations
- **Scheduled tasks**: four jobs — markdown sync, Star/Forks fetch, project website sync and GitHub Trending. Each has an on/off switch, a visual cron editor (field tabs, wildcards/ranges/steps/lists, preview of the next 5 runs), and “Run now” / “Stop”. **Switch and cron changes are saved and applied immediately** (no save button), persisted in `data/admin_config.json` and preserved across restarts
- **Logs**: view `sync.log` / `stats.log` / `sites.log` / `trending.log` in the browser
- Auth: admin endpoints (`/admin/api/*` and login) require a password; public pages and the status endpoint stay open. Without `ADMIN_TOKEN`, a random strong password is generated into `data/admin_token.txt`

## Project layout

```
.
├── projects.html              # Single-file front end: home
├── admin.html                 # Single-file admin console
├── server.py                  # Server: page hosting + icon cache + built-in scheduler + admin API
├── assets/
│   ├── fav-widget.js          # Top-bar "My favorites" widget (shared by home / leaderboard / detail)
│   └── fav-widget.css         # Favorites widget styles
├── Dockerfile                 # Docker image (installs Pillow / curl)
├── docker-compose.yml         # Compose: ports / volumes / env vars / healthcheck
├── start-server.bat / stop-server.bat  # Windows start/stop scripts (auto-detect Python, 127.0.0.1:8888)
├── scripts/
│   ├── fetch_offline.py       # Incremental markdown sync, builds data/offline.js (jsdelivr mirror first)
│   ├── update_gh_stats.py     # Full Star/Forks fetch (curl subprocess); writes projects.html and data/gh_stats.json
│   ├── fetch_sites.py         # Project website fetch (GitHub About → Website), resumable
│   ├── fetch_trending.py      # GitHub-wide Trending daily/weekly/monthly, writes data/trending.json
│   ├── issue_stats.py         # Per-issue stats (projects / Star coverage / website count) for the admin table
│   ├── data_inventory.py      # Data directory inventory and per-issue deletion (md / icons / Star / website)
│   ├── repos.json             # Repo manifest (used by fetchers)
│   └── crontab.example        # External crontab example
└── data/                      # Generated at runtime, not committed (a Docker volume in containers)
    ├── offline.js             # Markdown snapshot (read first by the front end)
    ├── md/                    # Chinese markdown (md/en holds the English copies)
    ├── manifest.json          # File-tree SHAs and sync records
    ├── gh_stats.json          # Persisted Star/Forks snapshot (leaderboard survives container rebuilds)
    ├── stats_progress.json    # Star/Forks fetch checkpoint (persisted with the data volume)
    ├── trending.json          # GitHub Trending snapshot (daily/weekly/monthly, with fetch time)
    ├── sites.json / sites.js  # Website cache (sites.js exposes window.HG_SITES)
    ├── owner_avatars.json     # Owner avatar URL cache (icon fallback for repos without artwork)
    ├── admin_config.json      # Scheduler config (cron / switches)
    ├── icons/                 # Per-issue project icons (webp / svg + .index flat index)
    └── *.log                  # server / sync / stats / sites / trending logs
```

## Getting started

Requirements: Python 3 (standard library only — no pip installs; Pillow is recommended for WebP icon compression).

Repositories (mirrored; use Gitee for servers in mainland China):

- Gitee: `https://gitee.com/onlyzy/hello-git-hub-theme.git`
- GitHub: `https://github.com/xy-galaxy/HelloGitHubTheme.git`

### Windows

Double-click `start-server.bat` (listens on 127.0.0.1:8888); `stop-server.bat` stops it.

The start script locates a working Python automatically (tries `py -3`, `python.exe` on PATH, then WorkBuddy's bundled Python, skipping the Microsoft Store `WindowsApps` stub) and prints install guidance if none is found.

### Linux / macOS (run directly)

```bash
# 1. Clone (no data/ directory needed on first deploy; pick one)
git clone https://gitee.com/onlyzy/hello-git-hub-theme.git HelloGitHubTheme   # Gitee (recommended in China)
# git clone https://github.com/xy-galaxy/HelloGitHubTheme.git HelloGitHubTheme  # GitHub
cd HelloGitHubTheme

# 2. Start the server (listens on 0.0.0.0:8888 by default)
ADMIN_TOKEN=your-admin-password nohup python3 server.py >> data/server.log 2>&1 &

# 3. No crontab needed — the built-in scheduler defaults to:
#    markdown 09:00 / 18:00 daily · Star/Forks 03:00 / 12:00 daily
#    website sync every 2 hours (already-synced repos skipped) · Trending hourly
#    Edit times and switches on the /admin "Scheduled tasks" page (applied immediately)
```

### Docker (Linux / BaoTa panel)

The image already includes Pillow (WebP compression) and curl (used by fetchers), with Tencent Cloud mirrors for apt/pip so builds are fast in mainland China.

**Option 1: plain docker**

```bash
git clone https://gitee.com/onlyzy/hello-git-hub-theme.git HelloGitHubTheme
cd HelloGitHubTheme

docker build -t hellogithubtheme:latest .
docker run -d \
  --name hellogithubtheme \
  --restart unless-stopped \
  -p 8888:8888 \
  -e TZ=Asia/Shanghai \
  -e ADMIN_TOKEN=your-admin-password \
  -v $(pwd)/data:/app/data \
  hellogithubtheme:latest
```

**Option 2: Docker Compose (recommended; paste `docker-compose.yml` into BaoTa → Docker → Compose)**

```bash
git clone https://gitee.com/onlyzy/hello-git-hub-theme.git HelloGitHubTheme
cd HelloGitHubTheme
docker compose up -d          # builds and starts on first run
docker compose logs -f        # follow logs
docker compose down           # stop
docker compose up -d --build  # rebuild after updating code
```

Deployment notes:

- **Persistence**: `./data` is mounted at `/app/data`, so caches, icons, admin config, Star/Forks snapshots and Trending boards survive container rebuilds
- **Env vars**: `ADMIN_TOKEN` (admin password; if unset a random strong password is written to `data/admin_token.txt`), `SYNC_TOKEN` (optional token for remote manual refresh), `ICON_WORKERS` (icon download concurrency, default 32)
- **Non-root container**: the image runs as UID 1000, so the host directory must be writable: `chown -R 1000:1000 ./data` (run once when upgrading an older deployment)
- **GitHub rate limits**: set `GH_TOKEN` for the fetchers (used by both Star/Forks and website sync; authenticated quotas are much higher)
- **Healthcheck**: `/api/status` is used as a liveness probe; the first start fetches data in the background, so allow a few minutes to warm up
- **Reverse proxy**: create a BaoTa site proxying to `127.0.0.1:8888` with SSL, then bind the port as `127.0.0.1:8888:8888` to listen locally only
- **Updating**: `git push` locally → `git pull` on the server → `docker compose up -d --build`

If `data/offline.js` is missing on first start, the server immediately fetches all markdown in the background (Chinese and English for every issue). While fetching, pages fall back to GitHub online; refresh afterwards to use the local cache.

Server options:

```bash
python3 server.py --host 0.0.0.0 --port 8888
python3 server.py --no-autosync    # do not sync the cache on startup
python3 server.py --no-scheduler   # disable the built-in scheduler (use external cron, see scripts/crontab.example)
```

## Data sync

The built-in scheduler runs four jobs by default (times editable in the admin console, applied immediately):

| Job | Script | Default schedule | Description |
|-----|--------|------------------|-------------|
| Markdown sync | `fetch_offline.py --if-stale 2` | 09:00 / 18:00 daily | Refreshes the GitHub file tree to discover new issues, downloads only changed files by SHA and rebuilds `offline.js` |
| Star / Forks fetch | `update_gh_stats.py` | 03:00 / 12:00 daily | Full fetch takes ~25–40 minutes; writes the `GH_STATS` snapshot into `projects.html` and `data/gh_stats.json` |
| Website sync | `fetch_sites.py` | every 2 hours | Fills in missing project websites, skips already-fetched repos, stops on API limits and resumes next run |
| GitHub Trending | `fetch_trending.py` | hourly | Fetches the daily/weekly/monthly pages of github.com/trending (3 requests) into `data/trending.json` |

Every job can be **run now** or **stopped** from the admin “Scheduled tasks” page; the data management page also supports per-issue sync.

### Common script options

```bash
# Markdown sync
python3 scripts/fetch_offline.py                 # incremental
python3 scripts/fetch_offline.py --if-stale 5    # skip if synced less than 5 hours ago (idempotent cron)
python3 scripts/fetch_offline.py --force         # ignore SHAs and refetch everything
python3 scripts/fetch_offline.py --offline       # rebuild the snapshot from local markdown while offline

# Project websites (reads About → Website from each GitHub repo)
python3 scripts/fetch_sites.py --issues 126-128  # specific issues only
python3 scripts/fetch_sites.py --all             # fill in everything (60 req/hour without a token)
GH_TOKEN=ghp_xxx python3 scripts/fetch_sites.py --all   # with a token (5000 req/hour): ~1 hour for all
python3 scripts/fetch_sites.py --refresh-days 90 # refetch results older than 90 days

# Star / Forks (waits on rate limits, resumable)
python3 scripts/update_gh_stats.py               # resume unfinished repos
python3 scripts/update_gh_stats.py --force       # full refetch (used by cron)
GH_TOKEN=ghp_xxx python3 scripts/update_gh_stats.py --force   # with token: higher limits, faster
python3 scripts/update_gh_stats.py --issues 125-128   # repos from specific issues

# GitHub Trending (top 50 each of daily/weekly/monthly, no token needed)
python3 scripts/fetch_trending.py

# Icons (download and compress to WebP, jsdelivr mirror first)
ICON_WORKERS=48 python3 scripts/fetch_offline.py --icons-only --icon-issues 0   # all issues at once
```

Website sync behavior: issues are processed newest-first and already-fetched repos are skipped (including “no website” results); progress is saved every 10 repos and resumable; 404s are cached as “not found” while network errors are retried next time; `GH_TOKEN` / `GITHUB_TOKEN` are supported. Requests go through a curl subprocess, with no third-party HTTP library.

## Auth and operations API

The admin password is generated randomly on first start and written to `data/admin_token.txt` (mode 600); you can also set `ADMIN_TOKEN`. Login uses a **random in-memory session cookie** (cannot be derived offline from the password; a restart requires signing in again):

```bash
SYNC_TOKEN=your-token ADMIN_TOKEN=your-password python3 server.py
```

| Endpoint | Description |
|----------|-------------|
| `GET /api/status` | Cache status (exists, size, age, markdown count, last sync result) |
| `GET /api/refresh` | Trigger a markdown sync; local-only unless `SYNC_TOKEN` is set |
| `GET /api/refresh?force=1` | Force a full sync |
| `GET /api/refresh?token=xxx` | Remote call requires the token when `SYNC_TOKEN` is set |

## Notes

- **Favorites** are purely local: stored in `localStorage` under `hg_favs` (keyed by repo name), never sent to the server and not synced across devices. The top-bar panel and card stars always stay in sync.
- **Icons**: only the latest issue is prefetched by default (`--icon-issues`, 0 = all), downloaded and compressed to 256×256 WebP (first frame for GIFs), stored per issue at `data/icons/<issue>/webp|svg/<hash12>.ext`, with a hidden flat index in `data/icons/.index/` for fast hash lookups. Failed downloads fall back to an official-style SVG identicon (stable per project); if the repo owner has a GitHub avatar it is used first (cached in `data/owner_avatars.json`). `/api/icon` fills in gaps on demand. Sources include the `img5/main` migration variants. Clicking a card thumbnail goes through `/api/icon_raw`, which probes available sources and redirects to the original image.
- **GitHub Trending**: GitHub has no public API, so the script parses the three server-rendered pages at `github.com/trending`; only 3 requests per run, well under rate limits. Each window shows about 16 entries, i.e. everything GitHub displays.
- **API quotas**: Star/Forks and website sync depend on the GitHub API quota (60 req/hour unauthenticated). Default schedules are staggered; when possible, set `GH_TOKEN` / `GITHUB_TOKEN` for both fetchers.
- **Icon download speed**: candidate sources are ordered jsdelivr mirror first, `raw.githubusercontent.com` as fallback; concurrency defaults to 32 and can be tuned with `ICON_WORKERS`.
- **Front-end-only mode**: opening `projects.html` directly in a browser still works — it reads `data/offline.js` if present and otherwise falls back to GitHub online (favorites, mystery box and category map work as usual).

## License

The code in this repository is released under the [MIT License](LICENSE), Copyright (c) 2026 banTang.

The MIT license covers the code only (`server.py`, `projects.html`, `admin.html`, `assets/`, `scripts/` and the deployment configs). It does **not** cover:

- Issue text and project descriptions, which come from [HelloGitHub](https://github.com/521xueweihan/HelloGitHub) and remain the copyright of its authors and contributors.
- Project icons, logos and screenshots, which belong to their respective projects.
- Files under `data/`, which are caches of the above.

This is an unofficial third-party browser for HelloGitHub, not affiliated with or endorsed by the HelloGitHub project.
