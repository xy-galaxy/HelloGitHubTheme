# HelloGitHubTheme

一个 HelloGitHub 月刊项目浏览站：**零第三方依赖**的单文件前端 + Python 标准库服务端，自带管理后台与内置调度器。数据来自官方仓库 [521xueweihan/HelloGitHub](https://github.com/521xueweihan/HelloGitHub) 的 `content/*.md`，首次部署无需预置数据，服务端启动后会自动抓取并缓存到本地。

## 页面一览

| 页面 | 地址 | 说明 |
|------|------|------|
| 项目首页 | `/` | 单文件前端 `projects.html`，浏览与检索全部期数 |
| 排行榜 | `/stars` | Star / Forks 榜单，支持收录时间筛选 |
| 期数详情 | `/md?issue=128` | 单期月刊全文，带目录导航 |
| 管理后台 | `/admin` | 状态 / 数据管理 / 定时任务 / 运行日志 |

## 功能特性

### 项目首页

- 检索与筛选：顶部圆角搜索框（按 `/` 聚焦、一键清除）、项目分类、期数跳转（± / 输入 / 往期月刊日历）
- 结果统计行：共 N 个项目 · 本期 N 个（跟随当前选中期数实时变化）· 已显示 N
- 项目卡片：悬停标题变主色，meta 行含「详情」（跳转单期页锚点）与「官网」（跳转项目官方网站，来自 GitHub 仓库 About 的 Website 字段），右端展示 Star / Forks
- 右侧栏：数据概览、排行榜（最近 3 个月收录项目的 Star Top 8，进度条以第一名为基准）、小贴士
- 中英文双语、明暗主题（记忆偏好）、SEO 元信息、返回顶部
- 服务端缓存：本地 md 秒开，缓存缺失时前端自动回退在线 GitHub

### 排行榜页 `/stars`

- Star / Forks 一键切换排序，当前排序列高亮
- 收录时间筛选：快捷项（不限 / 最近 3 个月 / 最近 1 年 / 最近 3 年）+ 自定义起止月份
- 按仓库名即时过滤；卡片式榜单（序号前三主色、缩略图、分类徽标、两行简介、收录期数与月份），点击直达 GitHub
- 顶栏随滚动自动隐藏（向下滚收起、向上滚展开），白色工具条吸顶，返回顶部按钮

### 期数详情页 `/md`

- 单期月刊全文渲染，右侧目录 + 小贴士随滚动固定，顶栏同样随滚动自动隐藏
- 「返回首页」同页跳转，返回顶部即时到达

### 管理后台 `/admin`

- **概览**：KPI 卡片（期数 / 图标 / 快照 / 下次同步）、手动任务、运行状态
- **数据管理**：全部期数一张表（中/英 md 下载、项目数、WebP/SVG 图标覆盖、官网数量、图标与 Star/Forks 覆盖率进度条、状态、同步状态、操作），列宽自适应无横向滚动；支持按期删除 md / 图标 / Star 缓存、按期一键同步（图标 / Star / 官网）、批量操作
- **定时任务**：md 数据同步、Star/Forks 抓取、项目官网同步三项，每项带开关、cron 可视化配置器（字段 tab + 通配符/区间/步长/指定 + 最近 5 次运行预览）、「立即执行」「终止执行」按钮；配置持久化于 `data/admin_config.json`
- **运行日志**：在线查看 `sync.log` / `stats.log` / `sites.log`
- 认证：所有访问（含本机）都需密码登录，默认密码 `888`，通过 `ADMIN_TOKEN` 环境变量覆盖

## 项目结构

```
.
├── projects.html              # 单文件前端：项目首页
├── admin.html                 # 单文件管理后台
├── server.py                  # 服务端入口：页面托管 + 图标缓存 + 内置调度器 + 管理 API
├── 启动服务.bat / 停止服务.bat  # Windows 一键启动 / 停止（127.0.0.1:8080）
├── scripts/
│   ├── fetch_offline.py       # md 增量同步，生成 data/offline.js
│   ├── update_gh_stats.py     # Star/Forks 全量抓取（curl 子进程），写回 projects.html
│   ├── fetch_sites.py         # 项目官网抓取（GitHub About → Website），断点续跑
│   ├── issue_stats.py         # 每期统计（项目数 / Star 覆盖 / 官网数量等），供后台表格使用
│   ├── data_inventory.py      # data 目录盘点
│   ├── repos.json             # 仓库清单（抓取依赖）
│   └── crontab.example        # 外部 crontab 配置示例
└── data/                      # 运行时生成，不入库
    ├── offline.js             # md 快照（页面优先读取）
    ├── manifest.json          # 文件树 sha 与同步记录
    ├── sites.json / sites.js  # 官网缓存（sites.js 供前端 window.HG_SITES 读取）
    ├── admin_config.json      # 调度器配置（cron / 开关）
    ├── icons/                 # 按期归档的项目图标（webp / svg + .index 扁平索引）
    └── *.log                  # sync / stats / sites 运行日志
```

## 快速开始

环境要求：Python 3（仅标准库，无需 pip 安装依赖）。

### Windows

双击 `启动服务.bat`（监听 127.0.0.1:8080），`停止服务.bat` 停止。

### Linux / macOS

```bash
# 1. 克隆仓库（首次部署不需要 data/ 目录）
git clone https://gitee.com/onlyzy/hello-git-hub-theme.git
cd hello-git-hub-theme

# 2. 启动服务（默认监听 0.0.0.0:8080）
ADMIN_TOKEN=你的后台密码 nohup python3 server.py >> data/server.log 2>&1 &

# 3. 定时任务无需 crontab：内置调度器默认
#    md 每天 09:00 · Star/Forks 每天 03:00 · 官网同步每天 02:00
#    时间与开关可在 /admin「定时任务」页修改
```

首次启动时若 `data/offline.js` 不存在，服务会在后台立即抓取全部 md（各期中英双份）。抓取期间页面通过前端在线回退加载 GitHub 数据，抓完后刷新即走本地缓存。

服务参数：

```bash
python3 server.py --host 0.0.0.0 --port 8080
python3 server.py --no-autosync    # 启动时不自动同步缓存
python3 server.py --no-scheduler   # 关闭内置调度器（改用外部 crontab，见 scripts/crontab.example）
```

## 数据同步机制

内置调度器默认三项任务（时间可在后台修改）：

| 任务 | 脚本 | 默认时间 | 说明 |
|------|------|----------|------|
| md 数据同步 | `fetch_offline.py --if-stale 20` | 每天 09:00 | 刷新 GitHub 文件树发现新一期，按 sha 只下变化文件，重建 `offline.js` |
| Star / Forks 抓取 | `update_gh_stats.py` | 每天 03:00 | 全量抓取约 25~40 分钟，写回 `projects.html` 的 `GH_STATS` 快照 |
| 项目官网同步 | `fetch_sites.py` | 每天 02:00 | 增量补齐还没抓到官网的项目，命中 API 限额自动停，下次续跑 |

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
```

官网抓取特性：按期数从新到旧、已抓过的跳过（无官网也缓存结果）；每 10 个落盘可断点续跑；仓库 404 缓存为「不存在」，网络类失败不缓存下次自动重试；支持 `GH_TOKEN` / `GITHUB_TOKEN`。请求走 curl 子进程，不依赖第三方 HTTP 库。

## 认证与运维接口

后台默认密码 `888`，务必通过 `ADMIN_TOKEN` 覆盖：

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

- **图标**：默认只预抓最新一期（`--icon-issues`，0=全部），下载压缩为 256x256 WebP（GIF 取首帧），按期存 `data/icons/<期号>/webp|svg/<hash12>.ext`，隐藏扁平索引 `.index/` 供按 hash 快速查找；下载失败的 URL 生成官方风 SVG identicon 兜底（同一项目恒定），由 `/api/icon` 按需补齐遗漏。下载源含 `img5/main` 迁移变体。点击卡片缩略图经 `/api/icon_raw` 自动探测可用源后跳转查看原图。
- **API 配额**：Star/Forks 与官网抓取依赖 GitHub API 配额（未认证 60 次/小时），三项任务的默认时间已互相错开；配额充足时建议为官网抓取配置 `GH_TOKEN`。
- **纯前端模式**：页面单独用浏览器打开 `projects.html` 也能工作——有 `data/offline.js` 时读本地缓存，否则回退在线 GitHub。
