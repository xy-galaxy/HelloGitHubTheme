# HelloGitHubTheme

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Website](https://img.shields.io/badge/%E5%9C%A8%E7%BA%BF%E7%AB%99%E7%82%B9-github.xygalaxy.com-2ea44f)](https://github.xygalaxy.com/)

**在线站点：<https://github.xygalaxy.com/>** · **中文** | [English](README.en.md)

一个 HelloGitHub 月刊项目浏览站：**零第三方依赖**的单文件前端 + Python 标准库服务端，自带管理后台与内置调度器。数据来自官方仓库 [521xueweihan/HelloGitHub](https://github.com/521xueweihan/HelloGitHub) 的 `content/*.md`，首次部署无需预置数据，服务端启动后会自动抓取并缓存到本地。

## 页面一览

| 页面 | 地址 | 说明 |
|------|------|------|
| 项目首页 | `/` | 单文件前端 `projects.html`，浏览与检索全部期数 |
| 排行榜 | `/stars` | 本地仓库 Star / Forks 榜单 + GitHub 全网 Trending 日/周/月榜 |
| 期数详情 | `/md?issue=128` | 单期月刊全文，带目录导航 |
| 管理后台 | `/admin` | 概览 / 内容统计 / 数据管理 / 定时任务 / 运行日志 |

## 功能特性

### 项目首页

- 检索与筛选：顶部圆角搜索框（按 `/` 聚焦、一键清除）、项目分类、期数跳转（± / 输入 / 往期月刊日历）
- 结果统计行：共 N 个项目 · 本期 N 个（跟随当前选中期数实时变化）· 已显示 N
- 排序切换：默认（月刊顺序）/ Star / Forks，选择即时生效
- 项目卡片：悬停标题变主色，meta 行含「详情」（跳转单期页锚点）与「官网」（跳转项目官方网站，来自 GitHub 仓库 About 的 Website 字段），右端展示 Star / Forks；标题栏右侧星标可一键收藏
- **我的收藏**：顶栏收藏面板，首页 / 排行榜 / 详情页三页共用同一份数据（`localStorage` 的 `hg_favs`），支持搜索收藏、显示分类 / 期数 / Star、相对时间（刚刚 / 2 小时前 / 昨天）、单条移除；头部实时显示收藏总数或搜索结果数
- **开源盲盒**：从全部项目中随机抽取一个（可勾选「只看冷门」筛选 Star < 1000），带开盒动画，优先避开最近抽过的项目
- **分类星图**：以星云气泡图展示各分类的项目数量与累计 Star，点击气泡直接按该分类筛选
- 右侧栏：数据概览、排行榜（最近 3 个月收录项目的 Star Top 8，进度条以第一名为基准）、快捷入口（星云导航 / 开源盲盒）、小贴士；卡片标题滚到顶部自动浮成吸顶条
- 中英文双语、明暗主题（记忆偏好）、SEO 元信息、返回顶部
- 服务端缓存：本地 md 秒开，缓存缺失时前端自动回退在线 GitHub

### 排行榜页 `/stars`

- 顶部四个 tab：**所有仓库**（本地收录全部仓库，可按 Star / Forks 排序）、**日榜 / 周榜 / 月榜**（GitHub 全网 Trending，展示今日 / 本周 / 本月新增 Star）
- Star / Forks 一键切换排序，当前排序列高亮
- 收录时间筛选：快捷项（不限 / 最近 3 个月 / 最近 1 年 / 最近 3 年）+ 自定义起止月份，默认最近 3 个月
- 按仓库名即时过滤；卡片式榜单（序号前三主色、缩略图、分类徽标、两行简介、收录期数与月份），点击直达 GitHub，卡片同样支持收藏
- **筛选条件本地持久化**：排序、时间预设、自定义区间、搜索词与当前 tab 记在 `localStorage`，刷新后原样恢复
- 顶栏随滚动自动隐藏（向下滚收起、向上滚展开），白色工具条吸顶，返回顶部按钮

### 期数详情页 `/md`

- 单期月刊全文渲染，右侧目录 + 小贴士随滚动固定，顶栏同样随滚动自动隐藏
- 支持 `?lang=zh|en` 切换中英文版本、`?dl=1` 直接下载 md
- 「返回首页」同页跳转，返回顶部即时到达

### 管理后台 `/admin`

- **概览**：KPI 卡片（期数 / 图标 / 快照 / 下次同步）、手动任务、运行状态
- **内容统计**：开源项目总数、月刊期数、平均每期、Star / Forks 累计、已统计仓库，Star 抓取与图标索引覆盖率进度条，以及按快照排序的 Star 排行
- **数据管理**：全部期数一张表（中/英 md 下载、项目数、WebP/SVG 图标覆盖、官网数量、图标与 Star/Forks 覆盖率进度条、状态、同步状态、操作），列宽自适应无横向滚动；支持按期删除 md / 图标 / Star / 官网缓存（清掉后下次官网同步会重抓）、按期一键同步（图标 / Star / 官网）、批量操作
- **定时任务**：md 数据同步、Star/Forks 抓取、项目官网同步、GitHub Trending 榜单四项，每项带开关、cron 可视化配置器（字段 tab + 通配符/区间/步长/指定 + 最近 5 次运行预览）、「立即执行」「终止执行」按钮；**开关与 cron 改动即时保存生效**（无需点保存），配置持久化于 `data/admin_config.json`，重启不丢
- **运行日志**：在线查看 `sync.log` / `stats.log` / `sites.log` / `trending.log`
- 认证：管理接口（`/admin/api/*` 与登录）需密码登录，前台页面与状态接口公开；未设置 `ADMIN_TOKEN` 时自动生成随机强密码并写入 `data/admin_token.txt`

## 项目结构

```
.
├── projects.html              # 单文件前端：项目首页
├── admin.html                 # 单文件管理后台
├── server.py                  # 服务端入口：页面托管 + 图标缓存 + 内置调度器 + 管理 API
├── assets/
│   ├── fav-widget.js          # 顶栏「我的收藏」组件（首页 / 排行榜 / 详情页共用）
│   └── fav-widget.css         # 收藏组件样式
├── Dockerfile                 # Docker 镜像构建文件（内置安装 Pillow / curl）
├── docker-compose.yml         # Docker 编排：端口 / 挂载 / 环境变量 / 健康检查
├── start-server.bat / stop-server.bat  # Windows 一键启动 / 停止（自动定位 Python，127.0.0.1:8888）
├── scripts/
│   ├── fetch_offline.py       # md 增量同步，生成 data/offline.js（jsdelivr 镜像优先）
│   ├── update_gh_stats.py     # Star/Forks 全量抓取（curl 子进程），写回 projects.html 与 data/gh_stats.json
│   ├── fetch_sites.py         # 项目官网抓取（GitHub About → Website），断点续跑
│   ├── fetch_trending.py      # GitHub 全网 Trending 日/周/月榜，写入 data/trending.json
│   ├── issue_stats.py         # 每期统计（项目数 / Star 覆盖 / 官网数量等），供后台表格使用
│   ├── data_inventory.py      # data 目录盘点与按期删除（md / 图标 / Star / 官网）
│   ├── repos.json             # 仓库清单（抓取依赖）
│   └── crontab.example        # 外部 crontab 配置示例
└── data/                      # 运行时生成，不入库（Docker 中挂载为持久卷）
    ├── offline.js             # md 快照（页面优先读取）
    ├── md/                    # 中/英 md 原文（md/en 为英文）
    ├── manifest.json          # 文件树 sha 与同步记录
    ├── gh_stats.json          # Star/Forks 快照持久化副本（容器重建后排行榜不丢）
    ├── stats_progress.json    # Star/Forks 抓取断点（随 data/ 卷持久化）
    ├── trending.json          # GitHub Trending 日/周/月榜快照（含抓取时间）
    ├── sites.json / sites.js  # 官网缓存（sites.js 供前端 window.HG_SITES 读取）
    ├── owner_avatars.json     # owner 头像地址缓存（无配图项目的图标兜底）
    ├── admin_config.json      # 调度器配置（cron / 开关）
    ├── icons/                 # 按期归档的项目图标（webp / svg + .index 扁平索引）
    └── *.log                  # server / sync / stats / sites / trending 运行日志
```

## 快速开始

环境要求：Python 3（仅标准库，无需 pip 安装依赖；WebP 图标压缩建议装 Pillow）。

仓库地址（双端同步，国内服务器拉取建议用 Gitee）：

- Gitee：`https://gitee.com/onlyzy/hello-git-hub-theme.git`
- GitHub：`https://github.com/xy-galaxy/HelloGitHubTheme.git`

### Windows

双击 `start-server.bat`（监听 127.0.0.1:8888），`stop-server.bat` 停止。

启动脚本会自动定位可用的 Python（依次尝试 `py -3`、PATH 中的 `python.exe`、WorkBuddy 内置 Python，并跳过 Microsoft Store 的 `WindowsApps` 占位符）；找不到时给出安装提示。

### Linux / macOS（直接跑）

```bash
# 1. 克隆仓库（首次部署不需要 data/ 目录，二选一）
git clone https://gitee.com/onlyzy/hello-git-hub-theme.git HelloGitHubTheme   # Gitee（国内推荐）
# git clone https://github.com/xy-galaxy/HelloGitHubTheme.git HelloGitHubTheme  # GitHub
cd HelloGitHubTheme

# 2. 启动服务（默认监听 0.0.0.0:8888）
ADMIN_TOKEN=你的后台密码 nohup python3 server.py >> data/server.log 2>&1 &

# 3. 定时任务无需 crontab：内置调度器默认
#    md 每天 09:00 / 18:00 · Star/Forks 每天 03:00 / 12:00
#    官网同步每 2 小时（已同步过的跳过）· Trending 每小时
#    时间与开关可在 /admin「定时任务」页修改（改动即时生效）
```

### Docker 部署（Linux / 宝塔）

镜像内已装好 Pillow（WebP 图标压缩）与 curl（抓取子进程），apt/pip 源走腾讯云镜像，国内服务器构建快。

**方式一：直接 docker 命令**

```bash
git clone https://gitee.com/onlyzy/hello-git-hub-theme.git HelloGitHubTheme
cd HelloGitHubTheme

docker build -t hellogithubtheme:latest .
docker run -d \
  --name hellogithubtheme \
  --restart unless-stopped \
  -p 8888:8888 \
  -e TZ=Asia/Shanghai \
  -e ADMIN_TOKEN=你的后台密码 \
  -v $(pwd)/data:/app/data \
  hellogithubtheme:latest
```

**方式二：Docker Compose 编排（推荐，宝塔 Docker → 编排 可直接粘贴 `docker-compose.yml` 内容）**

```bash
git clone https://gitee.com/onlyzy/hello-git-hub-theme.git HelloGitHubTheme
cd HelloGitHubTheme
docker compose up -d          # 首次自动构建并启动
docker compose logs -f        # 看日志
docker compose down           # 停止
docker compose up -d --build  # 更新代码后重建
```

部署要点：

- **数据持久化**：`./data` 挂载为 `/app/data`，重建容器不丢缓存、图标、后台配置、Star/Forks 快照与 Trending 榜单
- **环境变量**：`ADMIN_TOKEN`（后台密码，不设则自动生成随机强密码写入 `data/admin_token.txt`）、`SYNC_TOKEN`（可选，远程手动刷新令牌）、`ICON_WORKERS`（图标下载并发，默认 32）
- **非 root 容器**：镜像以 UID 1000 运行，宿主机挂载目录需确保可写：`chown -R 1000:1000 ./data`（升级旧部署时执行一次）
- **GitHub 加速**：抓取类任务可配 `GH_TOKEN`（Star/Forks 与官网抓取都支持，认证后配额大幅放宽）
- **健康检查**：内置 `/api/status` 探活，首次启动自动抓数据，给几分钟预热
- **反向代理**：建议宝塔建站反代到 `127.0.0.1:8888` 并配 SSL，之后可把端口映射改成 `127.0.0.1:8888:8888` 只监听本机
- **代码更新**：本地 `git push` → 服务器 `git pull` → `docker compose up -d --build`

首次启动时若 `data/offline.js` 不存在，服务会在后台立即抓取全部 md（各期中英双份）。抓取期间页面通过前端在线回退加载 GitHub 数据，抓完后刷新即走本地缓存。

服务参数：

```bash
python3 server.py --host 0.0.0.0 --port 8888
python3 server.py --no-autosync    # 启动时不自动同步缓存
python3 server.py --no-scheduler   # 关闭内置调度器（改用外部 crontab，见 scripts/crontab.example）
```

## 数据同步机制

内置调度器默认四项任务（时间可在后台修改，改动即时生效）：

| 任务 | 脚本 | 默认时间 | 说明 |
|------|------|----------|------|
| md 数据同步 | `fetch_offline.py --if-stale 2` | 每天 09:00 / 18:00 | 刷新 GitHub 文件树发现新一期，按 sha 只下变化文件，重建 `offline.js` |
| Star / Forks 抓取 | `update_gh_stats.py` | 每天 03:00 / 12:00 | 全量抓取约 25~40 分钟，写回 `projects.html` 的 `GH_STATS` 快照并同步落盘 `data/gh_stats.json` |
| 项目官网同步 | `fetch_sites.py` | 每 2 小时 | 增量补齐还没抓到官网的项目，已抓过的跳过，命中 API 限额自动停、下次续跑 |
| GitHub Trending 榜单 | `fetch_trending.py` | 每小时 | 抓 github.com/trending 日/周/月三个页面（3 次请求），写入 `data/trending.json` |

每个任务都可在后台「定时任务」页**立即执行**或**终止执行**；数据管理页还支持按期同步。

### 脚本常用参数

```bash
# md 同步
python3 scripts/fetch_offline.py                 # 增量同步
python3 scripts/fetch_offline.py --if-stale 5    # 距上次同步不足 5 小时则跳过（定时任务幂等）
python3 scripts/fetch_offline.py --force         # 忽略 sha 强制重抓全部 md
python3 scripts/fetch_offline.py --offline       # 断网：用本地已有 md 重建快照

# 项目官网抓取（读取 GitHub 仓库 About 里的 Website 字段）
python3 scripts/fetch_sites.py --issues 126-128  # 只抓指定期
python3 scripts/fetch_sites.py --all             # 补齐全部（无 token 时受 60 次/小时限额）
GH_TOKEN=ghp_xxx python3 scripts/fetch_sites.py --all   # 带 token（5000 次/小时）约 1 小时全量完成
python3 scripts/fetch_sites.py --refresh-days 90 # 超过 90 天的结果重抓

# Star / Forks 抓取（限流时自动等待，断点续跑）
python3 scripts/update_gh_stats.py               # 续抓未完成的仓库
python3 scripts/update_gh_stats.py --force       # 强制全量重抓（定时任务用）
GH_TOKEN=ghp_xxx python3 scripts/update_gh_stats.py --force   # 带 token，限流放宽、更快
python3 scripts/update_gh_stats.py --issues 125-128   # 只抓指定期数的仓库

# GitHub Trending 榜单（日/周/月各前 50 条，无需 token）
python3 scripts/fetch_trending.py

# 图标补抓（下载压缩为 WebP，jsdelivr 镜像优先）
ICON_WORKERS=48 python3 scripts/fetch_offline.py --icons-only --icon-issues 0   # 全部期数一次补齐
```

官网抓取特性：按期数从新到旧、已抓过的跳过（无官网也缓存结果）；每 10 个落盘可断点续跑；仓库 404 缓存为「不存在」，网络类失败不缓存下次自动重试；支持 `GH_TOKEN` / `GITHUB_TOKEN`。请求走 curl 子进程，不依赖第三方 HTTP 库。

## 认证与运维接口

后台密码默认由服务端随机生成并写入 `data/admin_token.txt`（权限 600），也可通过 `ADMIN_TOKEN` 环境变量指定。登录采用**内存随机会话 Cookie**（无法由密码离线推算，服务重启后需重新登录）：

```bash
SYNC_TOKEN=your-token ADMIN_TOKEN=your-password python3 server.py
```

| 接口 | 说明 |
|------|------|
| `GET /api/status` | 查看缓存状态（是否存在、大小、时效、md 数量、同步结果） |
| `GET /api/refresh` | 手动触发 md 同步；未设 `SYNC_TOKEN` 时仅允许本机调用 |
| `GET /api/refresh?force=1` | 强制全量同步 |
| `GET /api/refresh?token=xxx` | 设置 `SYNC_TOKEN` 后远程调用需带令牌 |

## 说明

- **收藏**：纯前端本地数据，存 `localStorage` 的 `hg_favs`（键为仓库名），不经过服务端、不跨设备同步；顶栏面板与卡片星标始终双向同步。
- **图标**：默认只预抓最新一期（`--icon-issues`，0=全部），下载压缩为 256x256 WebP（GIF 取首帧），按期存 `data/icons/<期号>/webp|svg/<hash12>.ext`，隐藏扁平索引 `data/icons/.index/` 供按 hash 快速查找；下载失败的 URL 生成官方风 SVG identicon 兜底（同一项目恒定），若项目作者有 GitHub 头像则优先用 owner 头像（地址缓存于 `data/owner_avatars.json`），由 `/api/icon` 按需补齐遗漏。下载源含 `img5/main` 迁移变体。点击卡片缩略图经 `/api/icon_raw` 自动探测可用源后跳转查看原图。
- **GitHub Trending**：官方未提供 API，脚本直接解析 `github.com/trending` 三个服务端渲染页面；每次仅 3 个请求，不会触发限流。页面每窗口固定约 16 条，即官方展示的全部条目。
- **API 配额**：Star/Forks 与官网抓取依赖 GitHub API 配额（未认证 60 次/小时），各项任务的默认时间已互相错开；配额充足时建议为两类抓取都配置 `GH_TOKEN` / `GITHUB_TOKEN`。
- **图标下载提速**：多源候选按 jsdelivr 镜像优先、`raw.githubusercontent.com` 兜底排列，并发数默认 32，可用 `ICON_WORKERS` 环境变量调整。
- **纯前端模式**：页面单独用浏览器打开 `projects.html` 也能工作——有 `data/offline.js` 时读本地缓存，否则回退在线 GitHub（收藏、盲盒、星图等本地功能照常可用）。

## 许可证

本项目代码以 [MIT License](LICENSE) 授权，Copyright (c) 2026 banTang。

MIT 许可证仅覆盖本仓库的代码（`server.py`、`projects.html`、`admin.html`、`assets/`、`scripts/` 及部署配置文件），**不覆盖**以下内容：

- 月刊正文与项目介绍文本来自 [HelloGitHub](https://github.com/521xueweihan/HelloGitHub)，版权归原作者及各期贡献者所有
- 项目图标、Logo、截图归各对应项目作者所有
- `data/` 目录下的抓取结果是对上述内容的缓存

本项目是非官方的第三方浏览站，与 HelloGitHub 官方无隶属关系，也未获得其背书。
