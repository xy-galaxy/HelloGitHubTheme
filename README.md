# HelloGitHubTheme

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](LICENSE)
[![Website](https://img.shields.io/badge/Website-github.xygalaxy.com-2ea44f)](https://github.xygalaxy.com/)

**一个更好逛的 HelloGitHub**：把官方月刊里的一百多期、四千多个开源项目，做成可搜索、可筛选、可收藏的卡片流。

**在线地址：<https://github.xygalaxy.com/>** · 中文 | [English](README.en.md)

![首页](docs/home.png)

## 为什么做它

官方月刊是 Markdown，按期发布，翻往期找项目基本靠 Ctrl+F。这个项目把全部期数抓下来重排成卡片流，支持按分类、期数、Star 筛选排序，并补上收藏、盲盒、趋势榜这些「逛」的功能。

- **前端** `projects.html`：单文件，无框架、无 CDN、无构建
- **后端** `server.py`：Python 3 标准库，零 pip 依赖（Pillow 可选，缺了图标会降级成占位图）
- **数据**：首次启动自动抓取官方仓库并缓存到 `data/`，无需预置

## 五个页面

| 页面 | 地址 | 能做什么 |
| --- | --- | --- |
| 首页 | `/` | 卡片流浏览全部项目；搜索、分类、期数筛选；收藏、盲盒、分类星图 |
| 排行榜 | `/stars` | 本地收录仓库按 Star / Forks 排序；GitHub 全网日 / 周 / 月趋势榜 |
| 发现宝藏 | `/discover` | 精选 GitHub 项目，按点击量排序；卡片左侧显示项目作者、右侧显示 Star / Forks / 官网；超管可提交、编辑、删除，并支持一键导出 / 批量导入 |
| 期数详情 | `/md?issue=128` | 单期月刊全文，右侧目录随滚动固定，支持下载原文 |
| 管理后台 | `/admin` | 数据概览、按期管理缓存、可视化配置定时任务、在线看日志 |

## 主要功能

- **一处搜索**：项目名、简介、链接、仓库名一起搜，中英双语都能命中
- **我的收藏**：首页 / 排行榜 / 详情页共用同一份，存在浏览器本地，可按分类和期数回看
- **开源盲盒**：从全部项目里随机抽一个，可只抽冷门（Star < 1000），带开盒动画
- **发现宝藏**：只收 GitHub 仓库链接，按点击量排行；提交时可自动抓取 Star / Forks / 官网 / README 首图当图标；支持导出全量 JSON 与批量导入（自动跳过已存在项目），删除走确认弹窗，防重复提交与刷点击，仅超管可提交、编辑、删除
- **分类星图**：星云气泡图展示各分类的项目数与累计 Star，点一下直接筛选
- **趋势榜**：GitHub 官方日 / 周 / 月榜，展示窗口内新增 Star
- **后台入口**：在任意页面连续点击左上角 logo 5 次即可进入 /admin（不占顶栏位置，普通单击仍是回首页）
- **明暗主题 + 中英切换**：偏好记在本地，刷新不闪、不跳

## 快速开始

环境：Python 3.7+（`python3 --version` 确认），不需要 `pip install` 任何东西。

仓库双端同步：Gitee（国内推荐）`https://gitee.com/onlyzy/hello-git-hub-theme.git` · GitHub `https://github.com/xy-galaxy/HelloGitHubTheme.git`。

### Windows

双击 `start-server.bat`，浏览器打开 <http://127.0.0.1:8888/>；`stop-server.bat` 停止。

### Linux / macOS

```bash
git clone https://gitee.com/onlyzy/hello-git-hub-theme.git HelloGitHubTheme
cd HelloGitHubTheme
ADMIN_TOKEN=你的后台密码 python3 server.py
```

默认监听 `0.0.0.0:8888`，后台在 `/admin`。

首次启动会在后台抓取全部 md，期间页面自动回退到 GitHub 在线数据，抓完刷新即走本地缓存。

### Docker

```bash
git clone https://gitee.com/onlyzy/hello-git-hub-theme.git HelloGitHubTheme
cd HelloGitHubTheme
docker compose up -d
```

`docker compose down` 停止，`git pull` 后 `docker compose up -d --build` 重建。也可以直接用 `docker build` + `docker run`，参数见 `docker-compose.yml`。

**部署配置都在 `.env`**（已随仓库提供，默认值可直接用，不建也能跑）。`docker-compose.yml` 是通用模板，不需要改，所以每次 `git pull` 都不会和本地修改冲突。

<details>
<summary>部署要点（数据卷 / 权限 / 反代）</summary>

- **数据持久化**：`./data` 挂到 `/app/data`，重建容器不丢缓存、图标与后台配置
- **非 root 运行**：镜像以 UID 1000 启动，挂载目录需可写：`chown -R 1000:1000 ./data`
- **反向代理**：可只映射 `127.0.0.1:8888:8888`，由 Nginx / 宝塔反代并配 SSL
- **健康检查**：内置 `/api/status`，首次启动要抓数据，给几分钟预热
- 镜像内已装 curl（抓取用）与 Pillow（WebP 压缩），apt / pip 走腾讯云镜像

</details>

## 配置

以下变量写进 `.env`（仓库已带一份默认值）；直接跑 Python 时用同名环境变量。

| 变量 | 说明 |
| --- | --- |
| `APP_PORT` | 宿主机访问端口，默认 8888（仅 Docker，容器内固定 8888） |
| `DATA_DIR` | 数据目录位置，默认 `./data`（仅 Docker） |
| `ADMIN_TOKEN` | 后台密码；不设则随机生成强密码写入 `data/admin_token.txt` |
| `SYNC_TOKEN` | 手动刷新令牌；不设则 `/api/refresh` 仅允许本机调用 |
| `GH_TOKEN` | GitHub API 令牌，Star / 官网 / 发现宝藏的元信息抓取配额从 60 次/小时放宽到 5000 |
| `ICON_WORKERS` | 图标下载并发数，默认 32 |

启动参数：`--host` / `--port`（默认 `0.0.0.0:8888`）、`--no-autosync`（启动不自动同步）、`--no-scheduler`（关闭内置调度器）。

常用接口：

| 接口 | 说明 |
| --- | --- |
| `/api/status` | 缓存是否存在、大小、时效与最近一次同步结果 |
| `/api/refresh` | 手动触发 md 同步；`?force=1` 强制全量，设了 `SYNC_TOKEN` 后远程调用要带 `?token=` |

## 定时任务

五项任务跑在内置调度器里，不需要外部 crontab。时间和开关都能在 `/admin`「定时任务」改，改完即时生效。

| 任务 | 默认时间 | 做什么 |
| --- | --- | --- |
| md 同步 | 每天 09:00 / 18:00 | 发现新一期，按 sha 只下变化的文件 |
| 图标补抓 | 每天 04:00 / 22:00 | 扫描各期图标缓存，只补抓不全的期；都齐全则秒退 |
| Star / Forks | 每天 03:00 / 12:00 | 全量抓取，约 25–40 分钟，断点续跑 |
| 项目官网 | 每 2 小时 | 增量补齐，已抓过的跳过 |
| GitHub 趋势 | 每小时 | 日 / 周 / 月三个页面，共 3 个请求 |

想改用系统 cron，加 `--no-scheduler` 并参考 `scripts/crontab.example`。

<details>
<summary>各脚本常用参数</summary>

```bash
# md 同步
python3 scripts/fetch_offline.py --if-stale 5   # 距上次不足 5 小时则跳过
python3 scripts/fetch_offline.py --force        # 忽略 sha，全量重抓
python3 scripts/fetch_offline.py --offline      # 断网时用本地 md 重建快照

# 项目官网（读 GitHub 仓库 About 里的 Website）
python3 scripts/fetch_sites.py --issues 126-128
GH_TOKEN=ghp_xxx python3 scripts/fetch_sites.py --all

# Star / Forks
python3 scripts/update_gh_stats.py              # 续抓未完成的仓库
python3 scripts/update_gh_stats.py --force      # 强制全量重抓

# GitHub 趋势榜
python3 scripts/fetch_trending.py

# 图标补齐（下载并压缩为 WebP，jsdelivr 优先）
ICON_WORKERS=48 python3 scripts/fetch_offline.py --icons-only --icon-issues 0
```

</details>

## 目录结构

```
projects.html           # 首页（单文件前端）
admin.html              # 管理后台（单文件）
server.py               # 服务端：页面 + 图标缓存 + 调度器 + 管理 API
assets/                 # 三页共用的顶栏、右栏、收藏组件
scripts/                # 抓取与统计脚本
data/                   # 运行时数据（不入库，Docker 挂持久卷）
docs/                   # README 配图
Dockerfile
docker-compose.yml
.env                    # 部署配置（端口、并发、密码等，默认值可直接用）
start-server.bat / stop-server.bat
```

`data/` 里的主要内容：`offline.js`（md 快照，页面优先读它）、`md/`（中英文原文）、`icons/`（按期归档的 WebP / SVG 图标）、`trending.json`（趋势榜）、`gh_stats.json`（Star 快照）、`admin_config.json`（调度配置）以及几个 `.log`。

## 说明

- 后台登录用内存随机会话 Cookie，无法由密码离线推算，服务重启后需重新登录
- 收藏只存在浏览器 `localStorage`，不跨设备同步
- 图标下载失败会用项目 owner 头像或 SVG identicon 兜底，点缩略图可看原图
- GitHub 没有趋势榜 API，脚本直接解析 `github.com/trending` 页面，每个窗口约 16 条
- `projects.html` 也能单独双击打开：有 `data/offline.js` 读本地，否则回退在线 GitHub

## 许可证

代码以 [MIT](LICENSE) 授权，Copyright (c) 2026 banTang。

月刊正文与项目介绍来自 [HelloGitHub](https://github.com/521xueweihan/HelloGitHub)，项目图标归各作者所有，`data/` 是对这些内容的缓存，均不在 MIT 覆盖范围内。本项目是非官方第三方站点，与 HelloGitHub 官方无隶属关系。
