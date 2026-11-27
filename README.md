# HelloGitHubPro

一个 HelloGitHub 月刊项目浏览页：单文件前端 + 服务端自动同步缓存。数据来自官方仓库 [521xueweihan/HelloGitHub](https://github.com/521xueweihan/HelloGitHub) 的 `content/*.md`，首次部署无需预置数据，服务端启动后会自动抓取并缓存到本地。

## 功能特性

- 检索与筛选：关键词搜索、项目分类、期数跳转（± / 输入 / 期数 chip）、往期月刊日历
- 排序：默认 / Star / Forks（按期数倒序后按指标倒序）
- Star / Forks 快照：定时全量抓取并写回页面
- 中英文双语、明暗主题、SEO 元信息
- 服务端缓存：本地 md 秒开，缓存缺失时前端自动回退在线 GitHub
- 增量同步：只下载新增或内容变化的 md，自动发现新一期

## 项目结构

```
.
├── projects.html              # 单文件前端页面（唯一页面）
├── server.py                  # 服务端入口，零第三方依赖
├── scripts/
│   ├── fetch_offline.py       # md 增量同步，生成 data/offline.js
│   ├── update_gh_stats.py     # Star/Forks 全量抓取，写回 projects.html
│   ├── repos.json             # 4305 个仓库清单（抓取依赖）
│   └── crontab.example        # 服务器定时任务配置示例
└── data/                      # 运行时生成，不入库
    ├── offline.js             # md 快照（页面优先读取）
    ├── manifest.json          # 文件树 sha 与同步记录
    └── sync.log               # 同步日志
```

## 快速开始

环境要求：Python 3（仅标准库，无需 pip 安装依赖）。

```bash
# 1. 克隆仓库（首次部署不需要 data/ 目录）
git clone https://gitee.com/onlyzy/hello-git-hub-theme.git
cd hello-git-hub-theme

# 2. 启动服务（默认监听 0.0.0.0:8080）
nohup python3 server.py >> data/server.log 2>&1 &

# 3. 配置定时任务
crontab -e
# 参考 scripts/crontab.example，把 /path/to 换成实际项目路径
```

首次启动时若 `data/offline.js` 不存在，服务会在后台立即抓取 256 个 md（128 期中英双份）。抓取期间页面通过前端在线回退加载 GitHub 数据，抓完后刷新即走本地缓存。

## 数据同步机制

| 任务 | 脚本 | 频率 | 说明 |
|------|------|------|------|
| md 同步 | `fetch_offline.py` | 每 6 小时 | 刷新 GitHub 文件树发现新一期，按 sha 只下变化文件，重建 `offline.js` |
| Star/Forks | `update_gh_stats.py --force` | 每天 03:00 | 全量抓取约 25～40 分钟，写回 `projects.html` 的 `GH_STATS` 快照 |

`fetch_offline.py` 常用参数：

```bash
python3 scripts/fetch_offline.py                 # 增量同步
python3 scripts/fetch_offline.py --if-stale 5    # 距上次同步不足 5 小时则跳过（定时任务幂等）
python3 scripts/fetch_offline.py --force         # 忽略 sha 强制重抓全部 md
python3 scripts/fetch_offline.py --offline       # 断网：用本地已有 md 重建快照
```

## 运维接口

| 接口 | 说明 |
|------|------|
| `GET /api/status` | 查看缓存状态（是否存在、大小、时效、md 数量、同步结果） |
| `GET /api/refresh` | 手动触发同步；未设 `SYNC_TOKEN` 时仅允许本机调用 |
| `GET /api/refresh?force=1` | 强制全量同步 |
| `GET /api/refresh?token=xxx` | 设置 `SYNC_TOKEN` 环境变量后远程调用需带令牌 |

```bash
# 启动时开启令牌校验
SYNC_TOKEN=your-token python3 server.py

# 带令牌远程触发
curl 'http://服务器:8080/api/refresh?token=your-token'
```

服务参数：`python3 server.py --host 0.0.0.0 --port 8080`，`--no-autosync` 可关闭启动时的自动同步。建议用 systemd 守护进程，或在 crontab 配置 `@reboot`（见示例文件）。

## 说明

- `data/` 目录不入库，由服务端首次启动自动生成；项目图标使用 md 中的原始在线图片地址，不做本地缓存。
- Star/Forks 抓取依赖 GitHub API 配额，定时任务已避开 md 同步时间。
- 页面单独用浏览器打开 `projects.html` 也能工作：有 `data/offline.js` 时读本地缓存，否则回退在线 GitHub。
