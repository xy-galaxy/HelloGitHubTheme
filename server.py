#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HelloGitHubTheme 服务端入口（零第三方依赖，仅用 Python 标准库）。

职责:
    1. 托管 projects.html 与 data/offline.js（服务器本地缓存，秒开）。
    2. 图标按需缓存：/api/icon?url=... 即时下载压缩为 64x64 WebP 落盘 data/icons/ 并返回；
       抓取脚本全量预抓，遗漏 URL 浏览到时自动补齐；下载失败生成 identicon 兜底。
    3. 启动时若缓存不存在则后台自动抓 GitHub 生成；首次部署无需预置 data/。
    4. 提供 /api/status 查看缓存状态、/api/refresh 手动触发同步。

用法:
    python3 server.py                      # 监听 0.0.0.0:8080
    python3 server.py --host 127.0.0.1 --port 8000
    SYNC_TOKEN=xxx python3 server.py       # 开启带令牌的远程手动刷新

说明:
    - 页面首次部署没有 data/offline.js 时会自动回退在线 GitHub 加载（前端已有逻辑），
      本服务在后台抓完后，浏览器刷新即走本地缓存。
    - 日常数据更新交给 crontab（见 scripts/crontab.example），本服务的手动接口用于临时触发。
"""
import argparse
import hashlib
import html
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, quote, urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, 'data')
HTML = os.path.join(ROOT, 'projects.html')
ADMIN_HTML = os.path.join(ROOT, 'admin.html')
OFFLINE_JS = os.path.join(DATA, 'offline.js')
MANIFEST = os.path.join(DATA, 'manifest.json')
SYNC_LOG = os.path.join(DATA, 'sync.log')
STATS_LOG = os.path.join(DATA, 'stats.log')
SITES_LOG = os.path.join(DATA, 'sites.log')
TRENDING_JSON = os.path.join(DATA, 'trending.json')
TRENDING_LOG = os.path.join(DATA, 'trending.log')
TRENDING_SCRIPT = os.path.join(ROOT, 'scripts', 'fetch_trending.py')
ADMIN_CFG_FILE = os.path.join(DATA, 'admin_config.json')
ICONS_DIR = os.path.join(DATA, 'icons')
MD_DIR = os.path.join(DATA, 'md')
ICON_FILE_RE = re.compile(r'^[0-9a-f]{12}\.(svg|webp|png|jpe?g)$')   # 防目录穿越：只放行哈希文件名
MD_FILE_RE = re.compile(r'^HelloGitHub\d{1,4}\.md$')                   # 防目录穿越：只放行固定命名
ICON_MIME = {'svg': 'image/svg+xml', 'webp': 'image/webp', 'png': 'image/png', 'jpg': 'image/jpeg', 'jpeg': 'image/jpeg'}
# webp/svg 分目录存放（fetch_offline.ICON_WEBP_DIR / ICON_SVG_DIR）
FETCH_SCRIPT = os.path.join(ROOT, 'scripts', 'fetch_offline.py')
REPOS_JSON = os.path.join(ROOT, 'scripts', 'repos.json')
STATS_SCRIPT = os.path.join(ROOT, 'scripts', 'update_gh_stats.py')
SITES_SCRIPT = os.path.join(ROOT, 'scripts', 'fetch_sites.py')
PY = sys.executable or 'python3'
SYNC_TOKEN = os.environ.get('SYNC_TOKEN', '')

# 顶栏「我的收藏」按钮骨架：服务端随首屏 HTML 一起输出，
# 不再等 assets/fav-widget.js 执行时才插入（那会让顶栏整排先少一格再左移 45px）。
FAV_STAR_SVG = ('<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" '
                'stroke-linejoin="round" aria-hidden="true">'
                '<path d="M10 2.4l2.4 4.9 5.4.8-3.9 3.8.9 5.4L10 14.7l-4.8 2.6.9-5.4L2.2 8.1l5.4-.8z"/></svg>')
FAV_MAG_SVG = ('<svg class="fw-mag" viewBox="0 0 16 16" fill="none" stroke="currentColor" '
               'stroke-width="1.5" stroke-linecap="round" aria-hidden="true">'
               '<circle cx="7" cy="7" r="4.6"/><path d="M10.4 10.4L14 14"/></svg>')


def fav_wrap_html(label, ph=None):
    """预渲染收藏组件骨架；js 检测到已存在则直接复用，避免重复插入与重排。

    结构与 assets/fav-widget.js 的 mount() 严格对应：
    头部是「搜索框 + 计数」，没有底栏与清空。任一处对不上，js 会判定骨架残缺并整块重建。
    """
    lab = html.escape(label or '')
    p = html.escape(ph or '搜索收藏')
    return ('<div class="fw-wrap">'
            '<button class="fw-btn" type="button" aria-haspopup="true" aria-expanded="false"'
            ' title="' + lab + '" aria-label="' + lab + '">' + FAV_STAR_SVG + '</button>'
            '<div class="fw-pop" hidden><div class="fw-head">'
            '<label class="fw-search">' + FAV_MAG_SVG
            + '<input class="fw-input" type="search" placeholder="' + p + '"'
            ' aria-label="' + p + '" autocomplete="off" spellcheck="false"></label>'
            '<span class="fw-sub"></span>'
            '</div><div class="fw-list"></div></div></div>')


def _admin_token():
    """环境变量优先；未设置时生成强密码并写入 data/admin_token.txt，杜绝弱默认口令。"""
    t = os.environ.get('ADMIN_TOKEN', '').strip()
    if t:
        return t
    p = os.path.join(DATA, 'admin_token.txt')
    try:
        if os.path.exists(p):
            old = open(p, encoding='utf-8').read().strip()
            if old:
                return old
    except Exception:
        pass
    t = secrets.token_urlsafe(18)
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(p, 'w', encoding='utf-8') as f:
            f.write(t + '\n')
        os.chmod(p, 0o600)
    except Exception as e:
        print('[启动] 随机管理密码写入失败（data/ 不可写？）: %r' % (e,), flush=True)
        print('[启动] 本次管理密码: %s  —— 请修复 data/ 权限后重启以持久化' % t, flush=True)
    return t


ADMIN_TOKEN = _admin_token()   # 管理界面密码：环境变量覆盖，否则 data/admin_token.txt 中的随机强密码

# 全局偏好引导：主题统一用 hg-theme（dark/light），语言统一用 hg-lang（zh/en）
# 服务端渲染页（/stars、/md）无 lang 参数时跟随已保存语言；URL 显式 lang 优先并回写，保证跨页面一致
PREFS_BOOT_JS = '''<script>
try{if(localStorage.getItem('hg-theme')==='dark')document.documentElement.classList.add('dark')}catch(e){}
try{var l=localStorage.getItem('hg-lang'),p=new URLSearchParams(location.search),c=p.get('lang'),ck=(document.cookie.match(/(?:^|; )hg-lang=(zh|en)/)||[])[1];
function put(v){localStorage.setItem('hg-lang',v);document.cookie='hg-lang='+v+'; Path=/; Max-Age=31536000; SameSite=Lax'}
if(c==='zh'||c==='en'){if(c!==l||c!==ck)put(c)}
else if(ck==='zh'||ck==='en'){if(ck!==l)put(ck)}
else if(l==='en'){put('en');p.set('lang','en');location.replace(location.pathname+'?'+p.toString()+location.hash)}}catch(e){}
</script>'''

# ===== 图标按需缓存：复用 fetch_offline 的下载压缩与 identicon 兜底逻辑 =====
# 浏览器请求 /api/icon?url=<md首图URL> 时：本地已有图标直接返回；
# 没有则即时下载压缩为 64x64 WebP 落盘(并发上限 8)；下载失败的生成 identicon 兜底。
sys.path.insert(0, os.path.join(ROOT, 'scripts'))
try:
    import fetch_offline as _fo
    ICON_BUILDER = _fo
except Exception:
    ICON_BUILDER = None
try:
    import issue_stats as _ist   # 用于把按需生成的图标归档回对应期目录
except Exception:
    _ist = None
_icon_sema = threading.BoundedSemaphore(8)
_icon_locks = {}
_icon_locks_guard = threading.Lock()


_raw_cache = {}
_raw_cache_guard = threading.Lock()

# 判定 URL 是否值得尝试下载真实图片：有图片扩展名，或来自已知图床
RE_IMG_EXT = re.compile(r'\.(png|jpe?g|gif|webp|svg|bmp|ico)(?:[?#]|$)', re.I)
IMG_HOST_HINTS = ('avatars.githubusercontent.com', 'raw.githubusercontent.com', 'jsdelivr.net')
# 项目主页 URL（无配图项目的兜底）：可据此推导 owner 头像
GH_HOME_RE = re.compile(r'^https?://(?:www\.)?github\.com/([A-Za-z0-9_.-]+)(?:[/?#]|$)', re.I)
GH_RESERVED = {'features', 'topics', 'explore', 'marketplace', 'sponsors', 'settings', 'about',
               'pricing', 'login', 'join', 'orgs', 'collections', 'trending', 'events', 'apps',
               'codespaces', 'enterprise', 'security', 'readme', 'site', 'contact', 'search',
               'notifications', 'new', 'pulls', 'issues', 'dashboard'}


def gh_owner(url):
    """从 github.com/{owner}[/repo] 取 owner（排除功能页），否则返回 ''。"""
    m = GH_HOME_RE.match(url or '')
    if not m:
        return ''
    o = m.group(1)
    return '' if o.lower() in GH_RESERVED else o


def looks_like_image(url):
    low = url.lower()
    return bool(RE_IMG_EXT.search(low) or any(h in low for h in IMG_HOST_HINTS) or gh_owner(url))


def resolve_original(url):
    """探测第一个可用的原图源并返回其 URL(带内存缓存)；全部失败时回退原始 URL。

    md 里的 img/master 路径对新期数可能 404(图片已迁移 img5/main)，用 HEAD 逐源探测。
    注意 Windows 下 python subprocess 里 curl 写 /dev/null 会失败，探测输出走临时文件。"""
    fo = ICON_BUILDER
    srcs = fo.icon_sources(url) if fo else [url]
    with _raw_cache_guard:
        hit = _raw_cache.get(url)
    if hit:
        return hit
    resolved = url
    fd, probe_tmp = tempfile.mkstemp(prefix='hgicon_', suffix='.probe')
    os.close(fd)
    try:
        for s in srcs:
            try:
                r = subprocess.run(['curl', '-sI', '-o', probe_tmp, '-m', '6',
                                    '-w', '%{http_code}', s], capture_output=True, text=True)
                if (r.stdout or '').strip().startswith('2'):
                    resolved = s
                    break
            except Exception:
                pass
    finally:
        try:
            os.remove(probe_tmp)
        except Exception:
            pass
    with _raw_cache_guard:
        _raw_cache[url] = resolved
    return resolved


_icon_index = {}          # hash(含扩展名) -> 文件路径（按期目录扫描）
_icon_index_mtime = 0     # 索引上次构建时间，定期重建以发现新图标
_icon_index_guard = threading.Lock()


def _build_icon_index(force=False):
    """扫描 data/icons/<期号>/webp|svg/，建立文件名→路径索引。"""
    global _icon_index, _icon_index_mtime
    now = time.time()
    if not force and _icon_index and now - _icon_index_mtime < 30:
        return _icon_index
    with _icon_index_guard:
        if not force and _icon_index and time.time() - _icon_index_mtime < 30:
            return _icon_index
        idx = {}
        issues = ICONS_DIR
        try:
            # 数字期目录为正本；.index 隐藏索引含按需下载图标，两者都纳入查找
            names = [n for n in os.listdir(issues) if n == '.index' or n.isdigit()]
            for num in names:
                d = os.path.join(issues, num)
                if not os.path.isdir(d):
                    continue
                for ext in ('webp', 'svg'):
                    sub = os.path.join(d, ext)
                    if not os.path.isdir(sub):
                        continue
                    for f in os.listdir(sub):
                        if f.endswith('.' + ext):
                            idx.setdefault(f, os.path.join(sub, f))  # webp 优先（先扫描）
        except Exception:
            pass
        _icon_index = idx
        _icon_index_mtime = time.time()
        return idx


def _icon_disk_path(fo, base):
    """按 webp→svg 优先级查找已存在的图标（按期目录索引），返回完整路径或 None。"""
    idx = _build_icon_index()
    for ext in ('webp', 'svg'):
        name = base + '.' + ext
        p = idx.get(name)
        if p and os.path.exists(p) and os.path.getsize(p) > 50:
            return p
    return None


# ===== 图标按期归档：按需生成/升级的图标也要落到 data/icons/<期>/{webp,svg}，
# 否则期目录只含批量抓取的图片，与「每期图标数」对不上 =====
_issue_map_cache = {'sig': None, 'map': {}}
_issue_map_lock = threading.Lock()
_archived = set()


def icon_issue_map():
    """{图标键(项目首图URL 或 项目主页URL): [期号...]}；按 md 目录变化自动失效。"""
    if _ist is None:
        return {}
    md_dir = os.path.join(DATA, 'md')
    try:
        sig = (os.path.getmtime(md_dir), len(os.listdir(md_dir)))
    except OSError:
        sig = None
    with _issue_map_lock:
        if _issue_map_cache['sig'] == sig and _issue_map_cache['map']:
            return _issue_map_cache['map']
    m = {}
    try:
        for num, path in _ist.md_files().items():
            for r in _ist.parse_issue(num, path):
                k = _ist.project_icon_key(r)
                if k:
                    lst = m.setdefault(k, [])
                    if num not in lst:
                        lst.append(num)
    except Exception:
        m = {}
    with _issue_map_lock:
        _issue_map_cache['sig'] = sig
        _issue_map_cache['map'] = m
    return m


def _archive_icon(path, url):
    """把图标硬链接到该项目所属期目录（幂等；同进程内已归档的跳过）。"""
    fo = ICON_BUILDER
    if fo is None or not path:
        return
    try:
        nums = icon_issue_map().get(url) or []
        if not nums:
            return
        ext = 'svg' if path.lower().endswith('.svg') else 'webp'
        for n in nums:
            key = (path, n)
            if key in _archived:
                continue
            fo.link_to_issue(path, n, ext)
            _archived.add(key)
    except Exception:
        pass


def _clean_orphan_issue_icons(fo):
    """期目录里存在、但本期已无项目引用（或全局 .index 已无对应文件）的图标删掉，
    保证「期目录文件数」与表格统计严格一致。"""
    removed = 0
    allow = {}
    try:
        for key, nums in icon_issue_map().items():
            b = fo.icon_base(key)
            for n in nums:
                allow.setdefault(str(n), set()).update((b + '.webp', b + '.svg'))
    except Exception:
        return 0
    if not allow:
        return 0        # 映射构建失败时宁可不清理
    try:
        for name in os.listdir(fo.ISSUES_DIR):
            idir = os.path.join(fo.ISSUES_DIR, name)
            if not name.isdigit() or not os.path.isdir(idir):
                continue
            keep = allow.get(name, set())
            for ext, flat in (('webp', fo.ICON_WEBP_DIR), ('svg', fo.ICON_SVG_DIR)):
                sub = os.path.join(idir, ext)
                if not os.path.isdir(sub):
                    continue
                for f in os.listdir(sub):
                    h = f.rsplit('.', 1)[0]
                    if f not in keep or not os.path.exists(os.path.join(flat, f)):
                        drop = True
                    elif ext == 'svg' and os.path.exists(os.path.join(fo.ICON_WEBP_DIR, h + '.webp')):
                        drop = True     # 同一项目已有 WebP，SVG 冗余（服务端优先 webp）
                    else:
                        drop = False
                    if drop:
                        try:
                            os.remove(os.path.join(sub, f))
                            removed += 1
                        except OSError:
                            pass
    except Exception:
        pass
    return removed


def repair_icon_archive():
    """启动后补齐历史缺口：把 .index 里已有但未归档的图标补链到期目录。
    按需生成的图标早期没有写期目录，会导致「期目录文件数」与表格统计不一致。"""
    fo = ICON_BUILDER
    if fo is None or _ist is None:
        return 0
    n_link = 0
    try:
        for key, nums in icon_issue_map().items():
            b = fo.icon_base(key)
            for ext in ('webp', 'svg'):
                src = os.path.join(fo.ICON_WEBP_DIR if ext == 'webp' else fo.ICON_SVG_DIR,
                                   b + '.' + ext)
                try:
                    if not (os.path.exists(src) and os.path.getsize(src) > 50):
                        continue
                except OSError:
                    continue
                for n in nums:
                    # 该期目录被整体删过（用户主动删除图标）就不再重建，否则删了等于没删
                    if not os.path.isdir(os.path.join(fo.ISSUES_DIR, str(n))):
                        continue
                    fo.link_to_issue(src, n, ext)
                    n_link += 1
                break   # 同一项目只归档一种（webp 优先）
    except Exception:
        pass
    n_orphan = _clean_orphan_issue_icons(fo)
    if n_link or n_orphan:
        log('图标归档校验完成：%d 个期目录链接，清理孤儿 %d 个' % (n_link, n_orphan))
    return n_link


# ===== GitHub 用户/组织头像（无配图项目的图标来源，按 owner 缓存） =====
_OWNER_AV_FILE = os.path.join(DATA, 'owner_avatars.json')
_owner_av_lock = threading.Lock()
_owner_av_cache = {}


def owner_avatar_url(owner):
    """查 owner 的头像地址（api.github.com/users 返回的 avatar_url）。
    直接访问 avatars.githubusercontent.com/{login} 只会拿到默认占位图，必须用接口给的 ID 地址。
    结果落盘缓存；失败则 24 小时内不重复查。"""
    key = (owner or '').lower()
    if not key:
        return ''
    with _owner_av_lock:
        if not _owner_av_cache:
            try:
                d = json.load(open(_OWNER_AV_FILE, encoding='utf-8'))
                if isinstance(d, dict):
                    _owner_av_cache.update(d)
            except Exception:
                pass
        rec = _owner_av_cache.get(key)
        if rec:
            if rec.get('url'):
                return rec['url']
            if time.time() - rec.get('ts', 0) < 3600:   # 失败后 1 小时再试，避免限流期反复请求
                return ''
    av = ''
    try:
        r = subprocess.run(['curl', '-s', '--max-time', '8',
                            '-H', 'Accept: application/vnd.github+json',
                            '-H', 'User-Agent: hellogithub-icon',
                            'https://api.github.com/users/' + owner],
                           capture_output=True, text=True, timeout=15)
        d = json.loads(r.stdout or '{}')
        if isinstance(d, dict):
            av = d.get('avatar_url') or ''
    except Exception:
        av = ''
    with _owner_av_lock:
        _owner_av_cache[key] = {'url': av, 'ts': int(time.time())}
        try:
            tmp = _OWNER_AV_FILE + '.tmp'
            with open(tmp, 'w', encoding='utf-8') as f:
                json.dump(_owner_av_cache, f, ensure_ascii=False)
            os.replace(tmp, _OWNER_AV_FILE)
        except Exception:
            pass
    return av


def _is_identicon_svg(p):
    """是否是 identicon 兜底图（小体积几何 SVG）。"""
    try:
        if not p.lower().endswith('.svg') or os.path.getsize(p) > 2000:
            return False
        with open(p, 'rb') as f:
            head = f.read(300)
        return b'viewBox="0 0 128 128"' in head
    except Exception:
        return False


def _flag_fresh(p, hours=24):
    try:
        return os.path.exists(p) and time.time() - os.path.getmtime(p) < hours * 3600
    except Exception:
        return False


def get_or_build_icon(url):
    """返回可服务的图标文件路径；不可用返回 None。

    - 有配图 URL：下载压缩为 WebP 缓存（多源候选）。
    - 无配图项目的 GitHub 主页 URL：优先取 owner 头像，失败才用 identicon 兜底。
    - 已生成 identicon 但可推导头像的，会自动尝试升级一次为真实头像。"""
    fo = ICON_BUILDER
    if fo is None:
        return None
    base = fo.icon_base(url)
    fail = os.path.join(fo.ICON_WEBP_DIR, base + '.fail')
    noav = os.path.join(fo.ICON_WEBP_DIR, base + '.noavatar')

    def _upgradable(p):
        return bool(p and _is_identicon_svg(p) and gh_owner(url) and not _flag_fresh(noav))

    def _out(p):
        """返回前把图标归档到所属期目录，保证期目录与统计口径一致。"""
        if p:
            _archive_icon(p, url)
        return p

    p = _icon_disk_path(fo, base)
    if p and not _upgradable(p):
        return _out(p)
    if _flag_fresh(fail):
        return _out(p)          # 最近失败过：有旧图就给旧图，没有才 404
    with _icon_locks_guard:
        lk = _icon_locks.setdefault(base, threading.Lock())
    with lk:
        # 双重检查：等锁期间可能已被并发请求构建
        p = _icon_disk_path(fo, base)
        if p and not _upgradable(p):
            return _out(p)
        if _flag_fresh(fail):
            return _out(p)
        try:
            os.makedirs(fo.ICON_WEBP_DIR, exist_ok=True)
            os.makedirs(fo.ICON_SVG_DIR, exist_ok=True)
            name = None
            owner = gh_owner(url)
            if owner:
                # 无配图项目：先取 owner 头像，拿不到再退 identicon
                av = owner_avatar_url(owner)
                if av:
                    with _icon_sema:
                        name = fo.make_icon(av, False)
                    if name:
                        src = os.path.join(fo.ICON_WEBP_DIR, name)
                        dst = os.path.join(fo.ICON_WEBP_DIR, base + '.webp')
                        try:
                            with open(src, 'rb') as f:
                                blob = f.read()
                            with open(dst, 'wb') as f:
                                f.write(blob)
                        except Exception:
                            pass
                        if os.path.exists(dst) and os.path.getsize(dst) > 50:
                            return _out(dst)
            elif looks_like_image(url):
                with _icon_sema:
                    name = fo.make_icon(url, False)   # 下载 + 压缩
            if name:
                sub = fo.ICON_SVG_DIR if name.endswith('.svg') else fo.ICON_WEBP_DIR
                return _out(os.path.join(sub, name))
            if p:
                # 升级头像失败：保留原 identicon，24 小时内不再重试
                try:
                    open(noav, 'w').close()
                except Exception:
                    pass
                return _out(p)
            name = fo.write_icon(url)             # identicon 兜底
            if name:
                return _out(os.path.join(fo.ICON_SVG_DIR, name))
        except Exception:
            pass
        try:
            open(fail, 'w').close()
        except Exception:
            pass
        return _out(p)

_lock = threading.Lock()
_state = {'running': False, 'lastResult': '', 'lastRun': 0}


def _child_env():
    """子进程统一用 UTF-8 输出，避免 Windows 下 print 走 GBK 导致日志乱码。"""
    env = dict(os.environ)
    env['PYTHONIOENCODING'] = 'utf-8'
    return env


def decode_log(raw):
    """日志解码：新日志为 UTF-8，历史/外部重定向的日志可能是 GBK，支持两者混合。

    按行独立解码——截断处可能切断多字节字符，逐行处理互不影响。"""
    out = []
    for line in raw.splitlines(keepends=True):
        for enc in ('utf-8', 'gbk'):
            try:
                out.append(line.decode(enc))
                break
            except UnicodeDecodeError:
                continue
        else:
            out.append(line.decode('utf-8', errors='replace'))
    return ''.join(out)


def log(msg):
    line = time.strftime('[%Y-%m-%d %H:%M:%S] ') + str(msg)
    try:
        print(line, flush=True)   # pythonw/计划任务下无控制台，失败不影响服务
    except Exception:
        pass
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(SYNC_LOG, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass


# 运行中的子进程注册表：{kind: Popen}，供管理界面终止任务
_procs = {}
_stop_flags = {}
_procs_guard = threading.Lock()

# 当前任务焦点：供数据管理表格"同步状态"列显示对应期的进度
# {'kind': 'sync'|'stats'|'issue-all'|'', 'issues': [期数...], 'phase': '', 'done': n, 'total': n}
_task_focus = {'kind': '', 'issues': [], 'phase': '', 'done': 0, 'total': 0}


def _set_focus(kind, spec, phase=''):
    """设置当前任务焦点。spec 为 '128' / '125-128' / '' 等期数表达式。"""
    nums = []
    for part in str(spec or '').split(','):
        part = part.strip()
        if '-' in part:
            try:
                a, b = part.split('-', 1)
                nums.extend(range(int(a), int(b) + 1))
            except ValueError:
                pass
        elif part.isdigit():
            nums.append(int(part))
    with _procs_guard:
        _task_focus.update({'kind': kind, 'issues': nums, 'phase': phase, 'done': 0, 'total': 0})


def _clear_focus():
    with _procs_guard:
        _task_focus.update({'kind': '', 'issues': [], 'phase': '', 'done': 0, 'total': 0})


def _start_process(kind, cmd, log_file, state, state_lock, label):
    """启动一个可终止的后台子进程，统一处理日志/状态/超时终止。"""
    stopped = {'flag': False}
    _stop_flags[kind] = stopped

    def work():
        t0 = time.time()
        log('开始' + label + ': ' + ' '.join(cmd))
        rc = None
        try:
            os.makedirs(DATA, exist_ok=True)
            with open(log_file, 'a', encoding='utf-8') as lf:
                p = subprocess.Popen(cmd, cwd=ROOT, stdout=lf, stderr=subprocess.STDOUT,
                                     env=_child_env())
                with _procs_guard:
                    _procs[kind] = p
                rc = p.wait()
                with _procs_guard:
                    _procs.pop(kind, None)
            if stopped['flag']:
                msg = '已终止'
            else:
                msg = '完成' if rc == 0 else '失败(code=%s)' % rc
        except Exception as e:
            msg = '异常: %r' % e
        with state_lock:
            state['running'] = False
            state['lastResult'] = msg
            state['lastRun'] = int(time.time())
        log('%s%s，耗时 %d 秒' % (label, msg, round(time.time() - t0)))

    threading.Thread(target=work, daemon=True).start()


def stop_process(kind):
    """终止指定类型的运行中任务。返回 (是否成功, 说明)。"""
    with _procs_guard:
        p = _procs.get(kind)
    if not p or p.poll() is not None:
        return False, '该任务未在运行'
    try:
        flag = _stop_flags.get(kind)
        if flag:
            flag['flag'] = True
        if os.name == 'nt':
            # Windows 下 terminate 只杀主进程，用 taskkill /T 连子进程一起杀
            subprocess.run(['taskkill', '/PID', str(p.pid), '/T', '/F'],
                           capture_output=True, timeout=10)
        else:
            p.terminate()
        return True, '已发送终止信号'
    except Exception as e:
        return False, '终止失败: %r' % e


def run_sync(force=False, args=None):
    """同步 md 缓存；返回 (是否启动, 说明)。同一时刻只允许一个同步任务。"""
    with _lock:
        if _state['running']:
            return False, '同步正在进行中'
        _state['running'] = True
    cmd = [PY, FETCH_SCRIPT]
    if args:
        cmd += args
    elif force:
        cmd += ['--force']
    # 焦点：若显式指定了期数则标记对应期
    spec = ''
    if args:
        for i, a in enumerate(args):
            if a in ('--issue-list', '--icon-issues') and i + 1 < len(args):
                spec = args[i + 1]
    _set_focus('sync', spec, '同步数据' if not spec else '同步图标')
    _start_process('sync', cmd, SYNC_LOG, _state, _lock, '同步')
    return True, '同步已启动'


# ===== Star/Forks 全量抓取（update_gh_stats.py --force，约 25~40 分钟）=====
_stats_lock = threading.Lock()
_stats_state = {'running': False, 'lastResult': '', 'lastRun': 0}


def run_stats(args=None):
    """抓取 Star/Forks 并写回 projects.html；返回 (是否启动, 说明)。

    args 不为空时按指定参数运行（如 ['--issues','125-128'] 按期抓取），
    否则默认 --force 全量重抓。
    """
    with _stats_lock:
        if _stats_state['running']:
            return False, 'Star/Forks 抓取正在进行中'
        _stats_state['running'] = True
    cmd = [PY, STATS_SCRIPT] + (args or ['--force'])
    spec = ''
    if args:
        for i, a in enumerate(args):
            if a == '--issues' and i + 1 < len(args):
                spec = args[i + 1]
    _stats_state['scope'] = spec or 'all'   # 本次抓取范围：all=全量，否则为指定期数
    _set_focus('stats', spec, '同步 Star/Forks')
    _start_process('stats', cmd, STATS_LOG, _stats_state, _stats_lock, 'Star/Forks 抓取')
    return True, 'Star/Forks 抓取已启动'


# ===== 项目官网抓取（fetch_sites.py；无 token 时受 60 次/小时限额约束，会自动断点续跑）=====
_sites_lock = threading.Lock()
_sites_state = {'running': False, 'lastResult': '', 'lastRun': 0, 'scope': ''}


def run_sites(args=None):
    """抓取项目官网（GitHub 仓库 About 里的 Website 字段）。返回 (是否启动, 说明)。

    不带 args 时按「新期优先」补齐所有还没抓过的项目；命中 API 限额会自动停下，
    下次再跑继续（已抓过的跳过）。
    """
    with _sites_lock:
        if _sites_state['running']:
            return False, '官网同步正在进行中'
        _sites_state['running'] = True
    cmd = [PY, SITES_SCRIPT] + (args or [])
    spec = ''
    if args:
        for i, a in enumerate(args):
            if a == '--issues' and i + 1 < len(args):
                spec = args[i + 1]
    _sites_state['scope'] = spec or 'pending'
    _set_focus('sites', spec, '同步官网')
    _start_process('sites', cmd, SITES_LOG, _sites_state, _sites_lock, '官网同步')
    return True, ('第 %s 期官网抓取已启动' % spec) if spec else '官网同步已启动'


# ===== GitHub Trending 全网榜抓取（fetch_trending.py；每天 1 次，3 个请求）=====
_trending_lock = threading.Lock()
_trending_state = {'running': False, 'lastResult': '', 'lastRun': 0}


def run_trending(args=None):
    """抓取 GitHub Trending 日/周/月榜，写入 data/trending.json。返回 (是否启动, 说明)。"""
    with _trending_lock:
        if _trending_state['running']:
            return False, 'Trending 抓取正在进行中'
        _trending_state['running'] = True
    cmd = [PY, TRENDING_SCRIPT] + (args or [])
    _set_focus('trending', '', '同步 Trending 榜单')
    _start_process('trending', cmd, TRENDING_LOG, _trending_state, _trending_lock, 'Trending 抓取')
    return True, 'Trending 抓取已启动'


def run_issue_all(spec):
    with _lock:
        if _state['running']:
            return False, '同步正在进行中'
        _state['running'] = True
    stopped = {'flag': False}
    _stop_flags['sync'] = stopped
    _set_focus('issue-all', spec, '同步图标')

    def work():
        t0 = time.time()
        cmds = [
            ([PY, FETCH_SCRIPT, '--icons-only', '--issue-list', spec], '图标'),
            ([PY, STATS_SCRIPT, '--issues', spec], 'Star/Forks'),
        ]
        results = []
        try:
            os.makedirs(DATA, exist_ok=True)
            with open(SYNC_LOG, 'a', encoding='utf-8') as lf:
                lf.write('\n===== 第 %s 期全量同步（图标 + Star/Forks）=====\n' % spec)
                lf.flush()
                for cmd, label in cmds:
                    if stopped['flag']:
                        break
                    _set_focus('issue-all', spec, '同步 ' + label)
                    lf.write('\n--- 开始%s: %s ---\n' % (label, ' '.join(cmd)))
                    lf.flush()
                    p = subprocess.Popen(cmd, cwd=ROOT, stdout=lf, stderr=subprocess.STDOUT,
                                         env=_child_env())
                    with _procs_guard:
                        _procs['sync'] = p
                    rc = p.wait()
                    with _procs_guard:
                        _procs.pop('sync', None)
                    results.append('%s:%s' % (label, 'OK' if rc == 0 else '失败(%s)' % rc))
            msg = '已终止' if stopped['flag'] else ('完成 ' + ' '.join(results))
        except Exception as e:
            msg = '异常: %r' % e
        with _lock:
            _state['running'] = False
            _state['lastResult'] = msg
            _state['lastRun'] = int(time.time())
        log('第 %s 期全量同步%s，耗时 %d 秒' % (spec, msg, round(time.time() - t0)))

    threading.Thread(target=work, daemon=True).start()
    return True, '第 %s 期全量同步已启动' % spec


# ===== 内置调度器：标准 5 段 cron 表达式，精确到分钟 =====
# 格式: 分 时 日 月 周  （* / 逗号列表 / 范围 / 步长 均可）
# 配置持久化在 data/admin_config.json，重启不丢。
DEFAULT_ADMIN_CFG = {
    'mdEnabled': True, 'mdCron': '0 9,18 * * *',        # 每天 09:00 与 18:00
    'statsEnabled': True, 'statsCron': '0 3,12 * * *',  # 每天 03:00 与 12:00
    'sitesEnabled': True, 'sitesCron': '0 */2 * * *',   # 每 2 小时一次：补齐还没抓官网的项目（已抓过的跳过）
    'trendingEnabled': True, 'trendingCron': '0 * * * *',  # 每小时一次：抓 GitHub Trending 日/周/月榜
}
_sched_state = {'mdLastMin': '', 'statsLastMin': '', 'sitesLastMin': '', 'trendingLastMin': '',
                'nextMd': 0, 'nextStats': 0, 'nextSites': 0, 'nextTrending': 0}


def cron_match(expr, tm):
    """判断 5 段 cron 是否匹配给定时间。支持 *、数字、a-b、a,b、*/n。"""
    fields = str(expr or '').split()
    if len(fields) != 5:
        return False
    vals = (tm.tm_min, tm.tm_hour, tm.tm_mday, tm.tm_mon, (tm.tm_wday + 1) % 7)
    lohi = ((0, 59), (0, 23), (1, 31), (1, 12), (0, 6))
    for field, val, (lo, hi) in zip(fields, vals, lohi):
        hit = False
        for part in field.split(','):
            if '/' in part:
                base, step = part.split('/', 1)
                try:
                    step = int(step)
                    if step <= 0:
                        continue
                except ValueError:
                    continue
                start = lo if base == '*' else int(base.split('-')[0])
                end = hi if base == '*' or '-' not in base else int(base.split('-')[1])
                if (val - start) % step == 0 and start <= val <= end:
                    hit = True
                    break
            elif '-' in part:
                try:
                    a, b = map(int, part.split('-', 1))
                    if a <= val <= b:
                        hit = True
                        break
                except ValueError:
                    continue
            elif part == '*':
                hit = True
                break
            else:
                try:
                    if int(part) == val:
                        hit = True
                        break
                except ValueError:
                    continue
        if not hit:
            return False
    return True


def cron_next(expr, now):
    """计算 cron 的下一次触发时间（最多向前找 366 天，分钟粒度）。"""
    t = int(now) - now % 60 + 60       # 从下一分钟开始
    limit = t + 366 * 24 * 3600
    while t <= limit:
        if cron_match(expr, time.localtime(t)):
            return t
        t += 60
    return 0


def cron_syntax_ok(expr):
    """快速校验 5 段 cron 的字段数与取值范围（不计算下次触发时间，可高频调用）。"""
    fields = str(expr or '').split()
    if len(fields) != 5:
        return False
    for field, (lo, hi) in zip(fields, ((0, 59), (0, 23), (1, 31), (1, 12), (0, 6))):
        for part in field.split(','):
            if not part:
                return False
            base = part
            if '/' in part:
                base, _, step = part.partition('/')
                if not step.isdigit() or int(step) <= 0:
                    return False
            if base == '*':
                continue
            if '-' in base:
                a, _, b = base.partition('-')
                if not (a.isdigit() and b.isdigit()):
                    return False
                if not (lo <= int(a) <= int(b) <= hi):
                    return False
            elif base.isdigit():
                if not (lo <= int(base) <= hi):
                    return False
            else:
                return False
    return True


_cfg_seeded = False


def load_admin_cfg():
    global _cfg_seeded
    cfg = dict(DEFAULT_ADMIN_CFG)
    try:
        with open(ADMIN_CFG_FILE, encoding='utf-8') as f:
            d = json.load(f)
        for k in cfg:
            if k in d:
                cfg[k] = d[k]
        # 兼容旧配置：mdHour/statsHour → cron
        if 'mdHour' in d and 'mdCron' not in d:
            cfg['mdCron'] = '0 %d * * *' % int(d['mdHour'])
        if 'statsHour' in d and 'statsCron' not in d:
            cfg['statsCron'] = '0 %d * * *' % int(d['statsHour'])
        cfg.pop('mdHour', None)
        cfg.pop('statsHour', None)
        # 表达式不合法（字段数 / 取值范围）时回退默认值，避免调度器拿到脏数据
        for k in ('mdCron', 'statsCron', 'sitesCron', 'trendingCron'):
            if not cron_syntax_ok(cfg.get(k)):
                cfg[k] = DEFAULT_ADMIN_CFG[k]
    except FileNotFoundError:
        # 首次部署 / 换了新 data 卷时配置文件还不存在：这是正常状态，静默用默认值，
        # 并落盘一份，避免调度器每 20 秒轮询都打一条「读取失败」告警。
        if not _cfg_seeded:
            _cfg_seeded = True
            try:
                save_admin_cfg(cfg)
            except Exception:
                pass          # data 卷只读时不落盘，也不影响用默认值继续跑
    except Exception as e:
        try:
            log('读取调度配置失败，本次使用默认值: %r' % (e,))
        except Exception:
            pass
    return cfg


def save_admin_cfg(cfg):
    os.makedirs(DATA, exist_ok=True)
    tmp = ADMIN_CFG_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(cfg, f, ensure_ascii=False, indent=2)
    os.replace(tmp, ADMIN_CFG_FILE)


def scheduler_loop():
    log('内置调度器已启动（cron 分钟粒度）')
    while True:
        try:
            cfg = load_admin_cfg()
            now = time.time()
            minute_key = time.strftime('%Y%m%d%H%M', time.localtime(now))
            for key, en_key, nxt_key, last_key, runner, kw in (
                ('mdCron', 'mdEnabled', 'nextMd', 'mdLastMin', run_sync, {'args': ['--if-stale', '2']}),
                ('statsCron', 'statsEnabled', 'nextStats', 'statsLastMin', run_stats, {}),
                ('sitesCron', 'sitesEnabled', 'nextSites', 'sitesLastMin', run_sites, {}),
                ('trendingCron', 'trendingEnabled', 'nextTrending', 'trendingLastMin', run_trending, {}),
            ):
                if not cfg.get(en_key):
                    _sched_state[nxt_key] = 0
                    continue
                expr = cfg.get(key) or DEFAULT_ADMIN_CFG[key]
                nxt = cron_next(expr, now)
                _sched_state[nxt_key] = int(nxt)
                # 当前分钟匹配且这一分钟还没跑过 → 触发
                if cron_match(expr, time.localtime(now)) and _sched_state[last_key] != minute_key:
                    _sched_state[last_key] = minute_key
                    log('调度器触发 %s (cron: %s)' % (key, expr))
                    runner(**kw)
        except Exception as e:
            log('调度器异常: %r' % e)
        time.sleep(20)   # 20 秒轮询，保证分钟边界及时触发


def start_scheduler():
    threading.Thread(target=scheduler_loop, daemon=True).start()


# ===== 轻量 Markdown 渲染（零依赖）：用于管理界面 md 文件预览 =====
def render_markdown(md):
    """把 Markdown 渲染成 HTML。覆盖标题/段落/列表/引用/代码/链接/图片/加粗斜体，
    并原样保留源文件中的 HTML 片段（HelloGitHub 月刊大量使用 <p>/<img>）。"""
    lines = md.split('\n')
    out = []
    i = 0
    n = len(lines)

    def inline(s):
        # 先转义 HTML 特殊字符，再放回受支持的 markdown 内联标记
        s = html.escape(s, quote=False)
        s = re.sub(r'`([^`]+)`', r'<code>\1</code>', s)
        s = re.sub(r'!\[([^\]]*)\]\(([^)\s]+)\)',
                   lambda m: '<img src="%s" alt="%s" loading="lazy">' % (m.group(2), m.group(1)), s)
        s = re.sub(r'\[([^\]]+)\]\(([^)\s]+)\)',
                   lambda m: '<a href="%s" target="_blank" rel="noopener noreferrer">%s</a>' % (m.group(2), m.group(1)), s)
        s = re.sub(r'\*\*(.+?)\*\*', r'<strong>\1</strong>', s)
        s = re.sub(r'(?<!\*)\*([^*\n]+?)\*(?!\*)', r'<em>\1</em>', s)
        s = re.sub(r'~~(.+?)~~', r'<del>\1</del>', s)
        return s

    # 受支持的原始 HTML 块级/行级标签（保留而不转义、不套 <p>）
    raw_html_re = re.compile(r'^\s*</?(p|div|img|br|hr|h[1-6]|ul|ol|li|blockquote|table|tr|td|th|thead|tbody|center|span|a)(?:\s|>|/>)', re.I)

    in_code = False
    code_lang = ''
    code_buf = []
    list_stack = []   # 'ul' / 'ol'
    used_anchors = set()   # 项目锚点去重（id="p-N"）

    def close_list():
        while list_stack:
            out.append('</%s>' % list_stack.pop())

    while i < n:
        line = lines[i].rstrip('\r')

        # 代码块
        m = re.match(r'^\s*```\s*(\S*)', line)
        if m:
            if not in_code:
                close_list()
                in_code = True
                code_lang = m.group(1)
                code_buf = []
            else:
                cls = (' class="lang-%s"' % html.escape(code_lang, quote=True)) if code_lang else ''
                out.append('<pre><code%s>%s</code></pre>' % (cls, html.escape('\n'.join(code_buf), quote=False)))
                in_code = False
            i += 1
            continue
        if in_code:
            code_buf.append(line)
            i += 1
            continue

        stripped = line.strip()
        if not stripped:
            close_list()
            i += 1
            continue

        # 原始 HTML 行：原样输出，不套段落
        if raw_html_re.match(line):
            close_list()
            out.append(line)
            i += 1
            continue

        # 标题
        m = re.match(r'^(#{1,6})\s+(.*)$', stripped)
        if m:
            close_list()
            lvl = len(m.group(1))
            out.append('<h%d>%s</h%d>' % (lvl, inline(m.group(2)), lvl))
            i += 1
            continue

        # 分隔线
        if re.match(r'^(\*\s*){3,}$|^(-\s*){3,}$|^(_\s*){3,}$', stripped):
            close_list()
            out.append('<hr>')
            i += 1
            continue

        # 引用（合并连续行）
        if stripped.startswith('>'):
            close_list()
            q = []
            while i < n and lines[i].strip().startswith('>'):
                q.append(inline(lines[i].strip().lstrip('>').strip()))
                i += 1
            out.append('<blockquote>%s</blockquote>' % '<br>'.join(q))
            continue

        # 无序列表
        m = re.match(r'^[-+*]\s+(.*)$', stripped)
        if m:
            if not list_stack or list_stack[-1] != 'ul':
                close_list(); out.append('<ul>'); list_stack.append('ul')
            out.append('<li>%s</li>' % inline(m.group(1)))
            i += 1
            continue

        # 有序列表（支持 "1." 与 "1、"）；月刊里每个项目就是一个有序项，
        # 加 id="p-<序号>" 以便首页「详情」直接跳到该项目
        m = re.match(r'^(\d+)[.、]\s*(.*)$', stripped)
        if m:
            if not list_stack or list_stack[-1] != 'ol':
                close_list(); out.append('<ol>'); list_stack.append('ol')
            num = int(m.group(1))
            anchor = ''
            if 0 < num < 1000:
                key = 'p-%d' % num
                if key not in used_anchors:
                    used_anchors.add(key)
                    anchor = ' id="%s"' % key
            out.append('<li%s>%s</li>' % (anchor, inline(m.group(2))))
            i += 1
            continue

        # 普通段落：合并连续非空、非特殊行
        close_list()
        para = [inline(stripped)]
        i += 1
        while i < n:
            nx = lines[i].strip()
            if (not nx or nx.startswith('>') or raw_html_re.match(lines[i])
                    or re.match(r'^#{1,6}\s', nx) or re.match(r'^[-+*]\s+', nx)
                    or re.match(r'^\d+[.、]\s*', nx) or re.match(r'^\s*```', lines[i])
                    or re.match(r'^(\*\s*){3,}$|^(-\s*){3,}$|^(_\s*){3,}$', nx)):
                break
            para.append(inline(nx))
            i += 1
        out.append('<p>%s</p>' % '<br>'.join(para))

    close_list()
    if in_code:
        out.append('<pre><code>%s</code></pre>' % html.escape('\n'.join(code_buf), quote=False))
    return '\n'.join(out)


# ===== 管理界面认证：默认密码 888（ADMIN_TOKEN 可覆盖），本机也需登录 =====
ADMIN_COOKIE = 'hg_admin'
ADMIN_SESSIONS = {}             # token -> 过期时间戳；内存态，重启失效，无法由密码离线推算

ADMIN_SESSION_TTL = 604800      # 7 天，与 Cookie Max-Age 一致


def new_admin_session():
    """签发随机会话令牌，顺带清理过期会话并限制总量。"""
    now = time.time()
    for k in [k for k, exp in ADMIN_SESSIONS.items() if exp <= now]:
        ADMIN_SESSIONS.pop(k, None)
    if len(ADMIN_SESSIONS) >= 512:
        for k in sorted(ADMIN_SESSIONS, key=ADMIN_SESSIONS.get)[:len(ADMIN_SESSIONS) - 511]:
            ADMIN_SESSIONS.pop(k, None)
    token = secrets.token_urlsafe(32)
    ADMIN_SESSIONS[token] = now + ADMIN_SESSION_TTL
    return token


def is_admin(handler):
    """所有管理接口都必须携带登录时下发的随机会话 Cookie。"""
    for part in (handler.headers.get('Cookie') or '').split(';'):
        k, _, v = part.strip().partition('=')
        if k == ADMIN_COOKIE and ADMIN_SESSIONS.get(v, 0) > time.time():
            return True
    return False


def cache_status():
    st = {'running': _state['running'], 'lastResult': _state['lastResult'],
          'lastRun': _state['lastRun'], 'hasOffline': os.path.exists(OFFLINE_JS)}
    if st['hasOffline']:
        st['offlineKB'] = round(os.path.getsize(OFFLINE_JS) / 1024)
        st['offlineAgeHours'] = round((time.time() - os.path.getmtime(OFFLINE_JS)) / 3600, 1)
    if os.path.exists(MANIFEST):
        try:
            m = json.load(open(MANIFEST, encoding='utf-8'))
            st['mdCount'] = m.get('mdCount')
            st['generated'] = m.get('generated')
            st['treeSha'] = m.get('treeSha')
            st['iconCount'] = m.get('iconCount')
        except Exception:
            pass
    if os.path.isdir(ICONS_DIR):
        try:
            files = []
            for sd in ('webp', 'svg'):
                sd_path = os.path.join(ICONS_DIR, '.index', sd)
                if os.path.isdir(sd_path):
                    files += [os.path.join(sd, f) for f in os.listdir(sd_path) if ICON_FILE_RE.match(f)]
            st['iconFiles'] = len(files)
            st['iconKB'] = round(sum(os.path.getsize(os.path.join(ICONS_DIR, '.index', f)) for f in files) / 1024)
        except Exception:
            pass
    return st


# ===== 概览页统计（按依赖文件 mtime 缓存，避免每次轮询重复解析） =====
_insights_lock = threading.Lock()
_insights_cache = {'key': None, 'data': None}


def _embedded_gh_stats():
    """读 projects.html 内嵌快照 /*HG_STATS_START*/ {"owner/repo": [star, fork]} /*HG_STATS_END*/。"""
    try:
        s = open(HTML, encoding='utf-8').read()
        i = s.index('/*HG_STATS_START*/') + len('/*HG_STATS_START*/')
        j = s.index('/*HG_STATS_END*/', i)
        d = json.loads(s[i:j].strip())
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def _disk_stats():
    """卷内 Star 快照：gh_stats.json 与抓取进度 stats_progress.json 都算数据源。
    抓取进度每批都在写，往往比快照副本更全，重建容器后用它恢复不会丢数据。"""
    out = {}
    for name in ('gh_stats.json', 'stats_progress.json'):
        try:
            p = os.path.join(DATA, name)
            if not os.path.exists(p):
                continue
            d = json.load(open(p, encoding='utf-8'))
            if isinstance(d, dict):
                out.update(d)
        except Exception:
            pass
    return out


def _read_gh_stats():
    """排行榜 Star/Forks 快照：页面内嵌 + 卷内快照/进度合并，条数取并集，
    卷内值（较新）覆盖内嵌值。避免某次按期同步只写少量数据时覆盖掉全量快照。"""
    d = _embedded_gh_stats()
    d.update(_disk_stats())
    return d


def _read_trending():
    """读取 data/trending.json（GitHub Trending 日/周/月榜）。文件不存在或损坏返回空结构。"""
    out = {'updated': 0, 'updatedAt': '', 'boards': {}}
    try:
        with open(TRENDING_JSON, encoding='utf-8') as f:
            d = json.load(f)
        if isinstance(d, dict) and isinstance(d.get('boards'), dict):
            out['updated'] = d.get('updated', 0)
            out['updatedAt'] = d.get('updatedAt', '')
            out['boards'] = d['boards']
    except Exception:
        pass
    return out


def refresh_html_stats_from_json():
    """容器重建后 projects.html 回到镜像内旧快照；用卷内数据合并回填，且绝不缩减已有数据。"""
    j = _disk_stats()
    if not j:
        return
    try:
        s = open(HTML, encoding='utf-8').read()
        i = s.index('/*HG_STATS_START*/') + len('/*HG_STATS_START*/')
        j_end = s.index('/*HG_STATS_END*/', i)
        embedded = json.loads(s[i:j_end].strip()) or {}
        merged = dict(embedded)
        merged.update(j)   # 新值覆盖旧值，但保留内嵌里卷内没有的条目
        if merged == embedded:
            return
        payload = json.dumps(merged, separators=(',', ':'), ensure_ascii=False)
        tmp = HTML + '.tmp'
        with open(tmp, 'w', encoding='utf-8', newline='') as f:
            f.write(s[:i] + payload + s[j_end:])
        os.replace(tmp, HTML)
        log('首页 Star/Forks 快照已合并回填: %d → %d 条' % (len(embedded), len(merged)))
    except Exception as e:
        log('首页快照回填失败: %r' % (e,))


def content_insights():
    """项目总数 / 月刊期数 / Star·Forks 汇总 / Star Top 仓库。"""
    key = []
    for p in (HTML, REPOS_JSON, MANIFEST):
        try:
            key.append((p, os.path.getmtime(p), os.path.getsize(p)))
        except OSError:
            key.append((p, 0, 0))
    key = tuple(key)
    with _insights_lock:
        if _insights_cache['key'] == key and _insights_cache['data']:
            return _insights_cache['data']

    out = {'reposTotal': 0, 'issues': 0, 'starSum': 0, 'forkSum': 0,
           'statsCount': 0, 'iconCount': 0, 'top': []}
    try:
        repos = json.load(open(REPOS_JSON, encoding='utf-8'))
        if isinstance(repos, list):
            out['reposTotal'] = len(repos)
    except Exception:
        pass
    try:
        m = json.load(open(MANIFEST, encoding='utf-8'))
        files = m.get('files') or []
        out['issues'] = sum(1 for f in files if not f.get('en'))
        out['iconCount'] = m.get('iconCount') or 0
    except Exception:
        pass
    gh = _read_gh_stats()
    if gh:
        vals = []
        for repo, v in gh.items():
            try:
                vals.append((repo, int(v[0]), int(v[1])))
            except Exception:
                continue
        out['statsCount'] = len(vals)
        out['starSum'] = sum(x[1] for x in vals)
        out['forkSum'] = sum(x[2] for x in vals)
        vals.sort(key=lambda x: -x[1])
        out['top'] = [{'repo': r, 'star': s, 'fork': f} for r, s, f in vals[:8]]
    with _insights_lock:
        _insights_cache['key'] = key
        _insights_cache['data'] = out
    return out

_stars_cache = {'key': None, 'data': None}
RE_MD_CARD = re.compile(r'^(\d+)、\[([^\]]+)\]\(([^)]+)\)[：:]\s*(.*)$')
RE_MD_IMG = re.compile(r'<img\s+src=[\'"]([^\'"]+)[\'"]', re.I)
RE_GH_LINK = re.compile(r'^(?:https?://)?(?:www\.)?github\.com/([^/]+)/([^/?#]+)', re.I)


def _issue_ym(n):
    """期数 → 收录月份（YYYY.MM）：第 1 期 = 2016.04，与前端 issueMonth() 一致。"""
    m = 3 + int(n) - 1
    return '%d.%02d' % (2016 + m // 12, m % 12 + 1)


def _md_repo_key(url):
    """md 项目链接 → owner/repo（小写）；兼容 hellogithub.com 的 target= 跳转。"""
    u = url or ''
    if 'target=' in u:
        try:
            u = parse_qs(urlparse(u).query).get('target', [u])[0]
        except Exception:
            pass
    m = RE_GH_LINK.match(u)
    return (m.group(1) + '/' + m.group(2)).lower() if m else ''


def _parse_md_cards(path):
    """解析一期 md → {owner/repo: {seq,name,desc,img,cat}}；同名仓库取首次出现。"""
    out = {}
    try:
        fh = open(path, encoding='utf-8')
    except OSError:
        return out
    with fh:
        lines = fh.read().splitlines()
    cat = ''
    for i, line in enumerate(lines):
        s = line.strip()
        if s.startswith('### '):
            cat = s[4:].strip()
            continue
        m = RE_MD_CARD.match(s)
        if not m:
            continue
        repo = _md_repo_key(m.group(3))
        if not repo or repo in out:
            continue
        img = ''
        for nxt in lines[i + 1:i + 6]:
            ns = nxt.strip()
            if RE_MD_CARD.match(ns) or ns.startswith('### '):
                break
            im = RE_MD_IMG.search(nxt)
            if im:
                img = im.group(1)
                break
        out[repo] = {'seq': int(m.group(1)), 'name': m.group(2).strip(),
                     'desc': m.group(4).strip(), 'img': img, 'cat': cat}
    return out


def repo_cards():
    """owner/repo → 卡片信息（期数/序号/名称/简介/首图/分类，含英文版）。按 md 状态缓存。"""
    try:
        files = sorted(f for f in os.listdir(MD_DIR) if MD_FILE_RE.match(f))
    except OSError:
        files = []
    endir = os.path.join(MD_DIR, 'en')
    try:
        efiles = sorted(f for f in os.listdir(endir) if MD_FILE_RE.match(f))
    except OSError:
        efiles = []
    key = []
    for d, fs in ((MD_DIR, files), (endir, efiles)):
        for f in fs:
            try:
                key.append((d, f, int(os.path.getmtime(os.path.join(d, f)))))
            except OSError:
                pass
    key = tuple(key)
    with _insights_lock:
        if key and _stars_cache['key'] == key and _stars_cache['data'] is not None:
            return _stars_cache['data']
    out = {}
    for f in files:
        m = re.search(r'\d+', f)
        if not m:
            continue
        n = int(m.group())
        for repo, c in _parse_md_cards(os.path.join(MD_DIR, f)).items():
            if repo in out:
                continue
            c['issue'] = n
            c['ym'] = _issue_ym(n)
            c['en_name'] = c['en_desc'] = c['en_cat'] = ''
            out[repo] = c
    for f in efiles:
        for repo, c in _parse_md_cards(os.path.join(endir, f)).items():
            t = out.get(repo)
            if t is None:
                continue
            t['en_name'], t['en_desc'], t['en_cat'] = c['name'], c['desc'], c['cat']
    with _insights_lock:
        _stars_cache['key'] = key
        _stars_cache['data'] = out
    return out


def _icon_src(seed):
    """优先直连已归档的 webp/svg（省掉 /api/icon 往返）；没有则交给按需生成接口。"""
    if seed:
        try:
            b = hashlib.md5(seed.encode('utf-8')).hexdigest()[:12]
            for ext in ('webp', 'svg'):
                p = os.path.join(ICONS_DIR, '.index', ext, b + '.' + ext)
                if os.path.exists(p) and os.path.getsize(p) > 50:
                    return '/data/icons/' + ext + '/' + b + '.' + ext
        except OSError:
            pass
    return '/api/icon?url=' + quote(seed or '', safe='') + '&v=3'


def _fmt_num(n):
    """395365 → 395.4k，83014 → 83k（与首页卡片一致）。"""
    try:
        n = int(n)
    except Exception:
        return '0'
    if n >= 1000000:
        return ('%.1f' % (n / 1000000.0)).rstrip('0').rstrip('.') + 'M'
    if n >= 1000:
        return ('%.1f' % (n / 1000.0)).rstrip('0').rstrip('.') + 'k'
    return str(n)


def _split_desc(d):
    """拆成「一句话概括」+「详细描述」，与首页卡片一致。"""
    d = (d or '').strip()
    m = re.match(r'^([^。！？.!?]{1,52}[。！？.!?]?)', d)
    if m and m.group(1):
        return m.group(1), d[len(m.group(1)):].strip()
    return d[:44], d[44:].strip()


def _linkify_md(d):
    """详情里的 [文字](链接) 转成可点链接，与首页卡片的 linkify 一致。"""
    s = html.escape(d or '')
    return re.sub(r'\[([^\]]+)\]\((https?://[^)\s]+)\)',
                  lambda m: '<a href="' + m.group(2) + '" target="_blank" rel="noopener">'
                            + m.group(1) + '</a>', s)


PAGE_SIZE = 50   # 榜单每页条数：首屏 SSR 一页，其余由 /api/stars/page 滚动追加


def _ym_minus(ym, n):
    """'2026.05' 往前推 n 个月 → '2026.03'。"""
    y, m = (int(x) for x in ym.split('.'))
    i = y * 12 + m - 1 - n
    return '%d.%02d' % (i // 12, i % 12 + 1)


def _stars_rows():
    """所有仓库的榜单原始行（star/fork 降序）。首屏与分页接口共用。"""
    cards = repo_cards()
    gh = _read_gh_stats()
    rows = []
    for repo, v in gh.items():
        try:
            star, fork = int(v[0]), int(v[1])
        except Exception:
            continue
        c = cards.get(repo.lower()) or cards.get(repo) or {}
        rows.append({'repo': repo, 'star': star, 'fork': fork, 'c': c,
                     'ym': c.get('ym') or ''})
    rows.sort(key=lambda x: (-x['star'], -x['fork'], x['repo']))
    return rows


def _stars_filter_sort(rows, key='star', lo='', hi='', term=''):
    """按收录时间区间 + 仓库名关键字过滤，再按当前排序键重排。
    排序规则与旧前端逻辑一致：主键降序 → 次键降序 → 仓库名升序。"""
    term = (term or '').strip().lower()
    out = []
    for r in rows:
        ym = r['ym'] or ''
        if lo and not (ym and ym >= lo):
            continue
        if hi and not (ym and ym <= hi):
            continue
        if term and term not in r['repo'].lower():
            continue
        out.append(r)
    if key == 'fork':
        out.sort(key=lambda x: (-x['fork'], -x['star'], x['repo']))
    else:
        out.sort(key=lambda x: (-x['star'], -x['fork'], x['repo']))
    return out


def _stars_ui(lang):
    """榜单页文案与图标。首屏与分页接口共用，避免两套文案分叉。"""
    is_en = (lang == 'en')
    T = {
        'title': 'Leaderboard' if is_en else '排行榜',
        'logoSub': 'Open Source Collection · Leaderboard' if is_en else '开源项目清单 · 排行榜',
        'home': 'Back to home' if is_en else '返回首页',
        'fav': 'My favorites' if is_en else '我的收藏',
        'favSearch': 'Search favorites' if is_en else '搜索收藏',
        'theme': 'Toggle theme' if is_en else '切换主题',
        'lang': 'Switch language' if is_en else '切换语言',
        'langShort': '中' if is_en else 'EN',
        'search': 'Filter by owner or repo…' if is_en else '按仓库名筛选…',
        'clear': 'Clear' if is_en else '清除',
        'added': 'Added' if is_en else '收录时间',
        'all': 'All time' if is_en else '不限',
        'm3': 'Last 3 months' if is_en else '最近 3 个月',
        'y1': 'Last 1 year' if is_en else '最近 1 年',
        'y3': 'Last 3 years' if is_en else '最近 3 年',
        'custom': 'Custom' if is_en else '自定义',
        'result': ('{span} · {n} shown' if is_en else '收录 {span} · 当前 {n} 条'),
        'sort': 'Sort' if is_en else '排序',
        'empty': 'Nothing matches the current filters.' if is_en else '没有符合条件的仓库',
        'sortBy': 'Sort by' if is_en else '排序方式',
        'issueN': 'Vol.%d' if is_en else '第 %d 期',
        'detail': 'Details' if is_en else '详情',
        'site': 'Website' if is_en else '官网',
        'shared': 'shared by' if is_en else '分享',
        'viewIcon': 'View icon' if is_en else '查看图标',
        'viewOrigin': 'View original image' if is_en else '查看原图',
        'noIssue': '—' if is_en else '未收录',
        'toTop': 'Back to top' if is_en else '返回顶部',
        'more': 'Load more' if is_en else '加载更多',
        'noMore': 'That is all' if is_en else '已经到底了',
        'tabAll': 'All repos' if is_en else '所有仓库',
        'tabDaily': 'Daily' if is_en else '日榜',
        'tabWeekly': 'Weekly' if is_en else '周榜',
        'tabMonthly': 'Monthly' if is_en else '月榜',
        'trending': 'GitHub Trending' if is_en else 'GitHub 全网趋势',
        'starsToday': 'stars today' if is_en else '今日新增',
        'starsWeek': 'stars this week' if is_en else '本周新增',
        'starsMonth': 'stars this month' if is_en else '本月新增',
        'updatedAt': 'Updated' if is_en else '更新于',
        'noTrending': 'Trending data unavailable yet. It will appear after the first scheduled fetch.' if is_en else '趋势数据暂未抓取，将在首次定时抓取后显示。',
    }
    # 图标用 sprite 复用：458 张卡片各内联一份 svg 会让页面膨胀到 1MB
    sprite = ('<svg width="0" height="0" style="position:absolute" aria-hidden="true">'
              '<symbol id="i-star" viewBox="0 0 16 16"><path fill="currentColor" '
              'd="M8 1.3l2 4.1 4.5.7-3.2 3.2.8 4.5L8 11.6 3.9 13.8l.8-4.5L1.5 6.1 6 5.4z"/></symbol>'
              '<symbol id="i-fork" viewBox="0 0 16 16"><g fill="none" stroke="currentColor" stroke-width="1.5">'
              '<circle cx="4" cy="3" r="1.8"/><circle cx="12" cy="3" r="1.8"/><circle cx="8" cy="13" r="1.8"/>'
              '<path d="M4 4.8v2.4c0 1 1 1.8 2 1.8h4c1 0 2-.8 2-1.8V4.8M8 9v2.2"/></g></symbol>'
              '<symbol id="i-eye" viewBox="0 0 16 16"><g fill="none" stroke="currentColor" stroke-width="1.5">'
              '<path d="M1.6 8S3.8 3.6 8 3.6 14.4 8 14.4 8 12.2 12.4 8 12.4 1.6 8 1.6 8z"/>'
              '<circle cx="8" cy="8" r="2"/></g></symbol></svg>')
    star_icon = '<svg class="si"><use href="#i-star"/></svg>'
    fork_icon = '<svg class="si"><use href="#i-fork"/></svg>'
    fav_icon = ('<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" '
                'stroke-linejoin="round"><path d="M8 2l1.9 3.9 4.3.6-3.1 3 .8 4.3L8 11.7l-3.9 2.1.8-4.3-3.1-3 4.3-.6z"/></svg>')
    fav_icon_on = ('<svg viewBox="0 0 16 16" fill="currentColor">'
                   '<path d="M8 1.3l2 4.1 4.5.7-3.2 3.2.8 4.5L8 11.6 3.9 13.8l.8-4.5L1.5 6.1 6 5.4z"/></svg>')
    star_label = 'Unsave' if is_en else '取消收藏'
    save_label = 'Save' if is_en else '收藏'
    home_icon = ('<svg viewBox="0 0 20 20" width="18" height="18" fill="none" stroke="currentColor" '
                 'stroke-width="1.7" stroke-linejoin="round" stroke-linecap="round">'
                 '<path d="M3.4 8.5 10 3.1l6.6 5.4V16a1 1 0 0 1-1 1h-3.7v-4.7H8.1V17H4.4a1 1 0 0 1-1-1z"/></svg>')
    cal_icon = ('<svg class="ico" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.4" '
                'stroke-linecap="round"><rect x="2.2" y="3.4" width="11.6" height="10.4" rx="2"/>'
                '<path d="M2.2 6.6h11.6M5.4 2.2v2.4M10.6 2.2v2.4"/></svg>')
    caret_icon = ('<svg class="caret" viewBox="0 0 12 12" fill="none" stroke="currentColor" '
                  'stroke-width="1.4" stroke-linecap="round"><path d="M3 4.5l3 3 3-3"/></svg>')
    eye_icon = '<svg class="si"><use href="#i-eye"/></svg>'
    return is_en, T, {
        'sprite': sprite, 'star': star_icon, 'fork': fork_icon,
        'fav': fav_icon, 'favOn': fav_icon_on, 'save': save_label,
        'unsave': star_label, 'eye': eye_icon,
        'home': home_icon, 'cal': cal_icon, 'caret': caret_icon,
    }


def _stars_cards_html(rows, is_en, T, IC, start=1):
    """榜单行 → 卡片 HTML。首屏与分页接口共用，保证两处标记完全一致。"""
    star_icon, fork_icon = IC['star'], IC['fork']
    fav_icon, save_label, eye_icon = IC['fav'], IC['save'], IC['eye']
    out = []
    for i, r in enumerate(rows, start):
        c = r['c']
        repo = r['repo']
        owner, _, rname = repo.partition('/')
        name = (c.get('en_name') if is_en else '') or c.get('name') or rname or repo
        desc = (c.get('en_desc') if is_en else '') or c.get('desc') or ''
        cat = (c.get('en_cat') if is_en else '') or c.get('cat') or ''
        tag, detail = _split_desc(desc)
        if not detail:
            detail, tag = tag, ''
        gh_url = 'https://github.com/' + repo
        seed = c.get('img') or gh_url
        raw_img = (c.get('img') or '').strip()
        # 与首页一致：有首图点开看原图，没有则看放大的 identicon
        view_url = ('/api/icon_raw?url=' + quote(raw_img, safe='')) if raw_img else _icon_src(seed)
        view_title = T['viewOrigin'] if raw_img else T['viewIcon']
        n = c.get('issue') or 0
        ym = c.get('ym') or ''
        if n:
            md_url = '/md?issue=%d&lang=%s' % (n, 'en' if is_en else 'zh')
            if c.get('seq'):
                md_url += '#p-%d' % c['seq']
            issue_html = ('<a href="' + md_url + '" target="_blank" rel="noopener">'
                          + (T['issueN'] % n) + '</a><span>' + ym + '</span>'
                          '<a class="meta-detail" href="' + md_url + '" target="_blank" rel="noopener" title="'
                          + html.escape(name, quote=True) + '">' + eye_icon + T['detail'] + '</a>')
        else:
            issue_html = '<span>' + T['noIssue'] + '</span>'
        if n:
            meta_owner = ('<span>#' + str(n) + ' · @' + html.escape(owner)
                          + ' ' + T['shared'] + '</span>')
        else:
            meta_owner = '<span class="ow">' + html.escape(owner) + '</span>'
        out.append(
            '<div class="card' + (' top3' if i <= 3 else '') + '" data-k="' + html.escape(repo, quote=True)
            + '" data-s="' + str(r['star']) + '" data-f="' + str(r['fork'])
            + '" data-ym="' + ym + '">'
            + '<span class="rk">' + str(i) + '</span>'
            + '<div class="thumb" data-view="' + html.escape(view_url, quote=True)
            + '" title="' + html.escape(view_title, quote=True) + '">'
            + '<img src="' + html.escape(_icon_src(seed), quote=True) + '" alt="" loading="lazy" '
            + 'onload="this.classList.add(\'ok\')"></div>'
            + '<div class="body"><div class="line1">'
            + '<a class="name" href="' + html.escape(gh_url, quote=True) + '" target="_blank" rel="noopener">'
            + html.escape(name) + '</a>'
            + ('<span class="badge">' + html.escape(cat) + '</span>' if cat else '')
            + ('<span class="tagline">' + html.escape(tag) + '</span>' if tag else '')
            + '<button class="card-fav" data-fav="' + html.escape(repo.lower(), quote=True)
            + '" title="' + save_label + '">' + fav_icon + '</button>'
            + '</div>'
            + ('<div class="detail">' + _linkify_md(detail) + '</div>' if detail else '')
            + '<div class="meta">' + meta_owner + issue_html
            + '<span class="stats"><span class="stat star" title="GitHub Stars">' + star_icon + _fmt_num(r['star']) + '</span>'
            + '<span class="stat fork" title="GitHub Forks">' + fork_icon + _fmt_num(r['fork']) + '</span></span>'
            + '</div></div></div>')

    return ''.join(out)


def build_stars_page(lang='zh'):
    """公开的排行榜页（无需登录）：/stars?lang=zh|en。
    卡片式榜单，按 Star / Forks 排序，可按收录时间（快捷区间/自定义范围）筛选。
    首屏只 SSR 一页（PAGE_SIZE 条），其余滚动时由 /api/stars/page 追加；
    搜索 / 排序 / 时间筛选都转到服务端，避免把 4000+ 张卡片一次性塞进 HTML。
    顶部 tab：所有仓库 / 日榜 / 周榜 / 月榜（GitHub 全网 Trending）。"""
    is_en, T, IC = _stars_ui(lang)
    sprite, star_icon, fork_icon = IC['sprite'], IC['star'], IC['fork']
    fav_icon, fav_icon_on = IC['fav'], IC['favOn']
    save_label, star_label = IC['save'], IC['unsave']
    eye_icon, home_icon = IC['eye'], IC['home']
    cal_icon, caret_icon = IC['cal'], IC['caret']

    cards = repo_cards()
    trending = _read_trending()
    rows = _stars_rows()
    total = len(rows)
    months = sorted({r['ym'] for r in rows if r['ym']}, reverse=True)
    latest = months[0] if months else ''
    span = (months[-1] + ' – ' + latest) if months else '—'
    # 首屏就按默认筛选（最近 3 个月）渲染，避免 JS 执行前显示全量数字
    default_lo = _ym_minus(latest, 2) if latest else ''
    default_preset = 'm3' if latest else 'all'
    first_all = _stars_filter_sort(rows, 'star', default_lo)
    default_n = len(first_all)
    body = _stars_cards_html(first_all[:PAGE_SIZE], is_en, T, IC, 1)

    opts = ['<option value="">' + T['all'] + '</option>']
    opts += ['<option value="' + m + '">' + m + '</option>' for m in months]
    opts = ''.join(opts)

    # ===== GitHub Trending 日/周/月榜卡片（全网真实榜单，复用 .card 样式）=====
    # 每个榜单独立容器，tab 切换显隐；growth 为该时间窗口内新增 Star 数
    trending_html = {}   # since -> html 字符串
    for since, label_key in (('daily', 'starsToday'), ('weekly', 'starsWeek'), ('monthly', 'starsMonth')):
        items = (trending.get('boards') or {}).get(since) or []
        tb = []
        for i, it in enumerate(items, 1):
            repo = it.get('repo') or ''
            owner, _, rname = repo.partition('/')
            # 若该仓库已被 HelloGitHub 收录，优先用已有中文名/描述/图标；否则用 GitHub 原始数据
            c = cards.get(repo.lower()) or cards.get(repo) or {}
            name = (c.get('en_name') if is_en else '') or c.get('name') or it.get('name') or rname or repo
            desc = (c.get('en_desc') if is_en else '') or c.get('desc') or it.get('desc') or ''
            cat = (c.get('en_cat') if is_en else '') or c.get('cat') or ''
            tag, detail = _split_desc(desc)
            if not detail:
                detail, tag = tag, ''
            gh_url = 'https://github.com/' + repo
            seed = c.get('img') or gh_url
            raw_img = (c.get('img') or '').strip()
            view_url = ('/api/icon_raw?url=' + quote(raw_img, safe='')) if raw_img else _icon_src(seed)
            view_title = T['viewOrigin'] if raw_img else T['viewIcon']
            growth = it.get('growth') or 0
            stars = it.get('stars') or 0
            lang_name = it.get('lang') or ''
            n = c.get('issue') or 0
            if n:
                md_url = '/md?issue=%d&lang=%s' % (n, 'en' if is_en else 'zh')
                issue_html = ('<a href="' + md_url + '" target="_blank" rel="noopener">'
                              + (T['issueN'] % n) + '</a>')
                meta_owner = '<span>#' + str(n) + ' · @' + html.escape(owner) + '</span>'
            else:
                issue_html = ''
                meta_owner = '<span class="ow">' + html.escape(owner) + '</span>'
            tb.append(
                '<div class="card' + (' top3' if i <= 3 else '') + '" data-k="' + html.escape(repo, quote=True)
                + '" data-s="' + str(stars) + '" data-f="0">'
                + '<span class="rk">' + str(i) + '</span>'
                + '<div class="thumb" data-view="' + html.escape(view_url, quote=True)
                + '" title="' + html.escape(view_title, quote=True) + '">'
                + '<img src="' + html.escape(_icon_src(seed), quote=True) + '" alt="" loading="lazy" '
                + 'onload="this.classList.add(\'ok\')"></div>'
                + '<div class="body"><div class="line1">'
                + '<a class="name" href="' + html.escape(gh_url, quote=True) + '" target="_blank" rel="noopener">'
                + html.escape(name) + '</a>'
                + ('<span class="badge">' + html.escape(cat) + '</span>' if cat else '')
                + ('<span class="badge lang">' + html.escape(lang_name) + '</span>' if lang_name else '')
                + ('<span class="tagline">' + html.escape(tag) + '</span>' if tag else '')
                + '<button class="card-fav" data-fav="' + html.escape(repo.lower(), quote=True)
                + '" title="' + save_label + '">' + fav_icon + '</button>'
                + '</div>'
                + ('<div class="detail">' + _linkify_md(detail) + '</div>' if detail else '')
                + '<div class="meta">' + meta_owner + issue_html
                + '<span class="stats">'
                + '<span class="stat grow" title="' + T[label_key] + '">' + star_icon + '+'
                + _fmt_num(growth) + '</span>'
                + '<span class="stat star" title="GitHub Stars">' + star_icon + _fmt_num(stars) + '</span></span>'
                + '</div></div></div>')
        trending_html[since] = ''.join(tb)

    css = """
:root{--bg:#f4f5f5;--surface:#fff;--border:#e5e6eb;--soft:#f0f1f2;--hover:#f7f8fa;--text:#252933;--muted:#6b707b;--faint:#9aa0ab;--primary:#1e80ff;--primary-soft:rgba(30,128,255,.10);--shadow:0 1px 2px rgba(0,0,0,.03);--shadow-hover:0 8px 24px rgba(30,128,255,.10)}
html.dark{--bg:#0f1115;--surface:#1a1d24;--border:#343844;--soft:#262a34;--hover:#242832;--text:#f0f1f5;--muted:#b3b9c5;--faint:#9299a8;--primary:#5aa6ff;--primary-soft:rgba(90,166,255,.16);--shadow:none;--shadow-hover:0 8px 24px rgba(0,0,0,.35)}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:14px/1.55 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}
/* 顶部栏：与首页一致 */
.topbar{position:sticky;top:0;z-index:50;height:62px;background:var(--surface);border-bottom:1px solid var(--border);transition:transform .22s ease;will-change:transform}
html.hd .topbar{transform:translateY(-100%)}
.topbar-inner{max-width:1080px;margin:0 auto;padding:0 16px;height:100%;display:grid;grid-template-columns:1fr auto 1fr;align-items:center;gap:16px}
.logo{display:flex;align-items:center;gap:9px;text-decoration:none;color:var(--text);justify-self:start}
.logo-mark{width:34px;height:34px;border-radius:10px;background:linear-gradient(135deg,#1e80ff,#61b5ff);display:flex;align-items:center;justify-content:center;color:#fff;font-weight:800;font-size:18px;box-shadow:0 3px 10px rgba(30,128,255,.28)}
.logo-text h1{font-size:17px;font-weight:750;line-height:1.15;margin:0}
.logo-text span{display:block;font-size:10.5px;color:var(--faint);line-height:1.2}
.topsearch{width:430px;max-width:100%;position:relative;justify-self:center}
.topsearch>svg{position:absolute;left:13px;top:10px;color:var(--faint);pointer-events:none}
.topsearch input{width:100%;height:38px;border-radius:19px;border:1px solid transparent;background:var(--bg);padding:0 52px 0 40px;color:var(--text);font-size:13.5px;outline:none;transition:all .16s}
.topsearch input:focus{background:var(--surface);border-color:var(--primary);box-shadow:0 0 0 3px var(--primary-soft)}
.topsearch input::placeholder{color:var(--faint)}
.kbd{position:absolute;right:13px;top:10px;font-size:11px;color:var(--faint);border:1px solid var(--border);border-radius:5px;padding:0 6px;background:var(--surface);line-height:17px;pointer-events:none}
.topsearch.has-val .kbd{display:none}
.clear-btn{position:absolute;right:15px;top:50%;transform:translateY(-50%);width:16px;height:16px;border:none;background:transparent;color:var(--faint);cursor:pointer;display:none;align-items:center;justify-content:center;padding:0;line-height:1;transition:color .12s}
.clear-btn:hover{color:var(--primary)}
.clear-btn.show{display:flex}
.topactions{justify-self:end;display:flex;align-items:center;gap:9px}
.home-btn{height:34px;width:34px;display:inline-flex;align-items:center;justify-content:center;border-radius:9px;background:var(--primary-soft);color:var(--primary);text-decoration:none;border:1px solid transparent}
.home-btn:hover{border-color:var(--primary)}
.tbtn{height:34px;min-width:36px;padding:0 12px;background:var(--surface);color:var(--muted);cursor:pointer;font-size:13px;display:flex;align-items:center;justify-content:center;border:1px solid var(--border);border-radius:8px;text-decoration:none}
.tbtn:hover{color:var(--primary);border-color:var(--primary);background:var(--primary-soft)}
.tbtn svg{width:16px;height:16px}
.tbtn.lang{padding:0 13px;font-weight:500}
/* 工具条 */
.wrap{max-width:1080px;margin:0 auto;padding:0 16px 34px}
/* 榜单 tab：与工具条合并为一行，左侧胶囊组 */
.tabs{display:flex;align-items:center;gap:4px;flex:none}
.tab{height:30px;padding:0 13px;display:inline-flex;align-items:center;gap:6px;border:1px solid transparent;background:transparent;color:var(--muted);font:600 13px/1 inherit;border-radius:999px;cursor:pointer;transition:background .14s,color .14s,border-color .14s;white-space:nowrap}
.tab:hover{color:var(--primary);background:var(--primary-soft)}
.tab.on{background:var(--primary);color:#fff;box-shadow:0 4px 14px rgba(30,128,255,.26)}
html.dark .tab.on{background:var(--primary);color:#fff}
.tab .cnt{font-size:11px;font-weight:500;opacity:.7}
.tab.on .cnt{opacity:.85}
/* trending 榜单信息：与工具条同一行，靠右 */
.tr-info{margin-left:auto;color:var(--faint);font-size:12px;white-space:nowrap;font-variant-numeric:tabular-nums;min-width:0;overflow:hidden;text-overflow:ellipsis}
.tr-info b{color:var(--muted);font-weight:600}
.tr-empty{background:var(--surface);border-radius:12px;text-align:center;color:var(--muted);padding:48px 20px;font-size:13px}
.view[hidden]{display:none}
/* 工具条内被 JS 隐藏的控件（覆盖 .seg 等的 display 值） */
.bar [hidden]{display:none}
/* 新增 Star 徽章（trending 榜） */
.meta .stat.grow{color:var(--primary);font-weight:700}
html.dark .meta .stat.grow{color:#5aa6ff}
/* 语言徽章 */
.badge.lang{background:var(--soft);color:var(--muted);font-weight:500}
/* 吸顶工具条：白色面板，与首页 center-head 一致 */
.bar{position:sticky;top:62px;transition:top .22s ease;z-index:40;display:flex;align-items:center;gap:10px;flex-wrap:nowrap;
  background:var(--surface);padding:10px 14px;margin:12px 0 14px;border-radius:12px;box-shadow:var(--shadow)}
/* 中屏收紧：隐藏“收录时间”文字标签，给右侧统计留位置 */
@media (max-width:1120px){.sort-btn .lb{display:none}}
/* 窄屏（手机）才允许换行，宽屏保持单行 */
@media (max-width:900px){.bar{flex-wrap:wrap}}
html.hd .bar{top:0}
.seg{display:inline-flex;gap:8px;flex:none}
.seg button{height:30px;padding:0 13px;border:1px solid var(--border);background:var(--surface);color:var(--muted);
  font:600 12.5px/1 inherit;border-radius:15px;cursor:pointer;display:inline-flex;align-items:center;gap:6px;
  transition:border-color .12s,color .12s,background-color .12s}
.seg button:hover{border-color:var(--primary);color:var(--primary)}
.seg button.on{background:var(--primary-soft);border-color:var(--primary);color:var(--primary)}
.seg button svg{width:12px;height:12px}
.seg button .si{width:12px;height:12px}
.dsel{position:relative;flex:none}
.sort-btn{height:30px;display:inline-flex;align-items:center;gap:7px;padding:0 12px;background:var(--surface);border:1px solid var(--border);border-radius:15px;color:var(--text);font-size:12.5px;cursor:pointer;outline:none;transition:border-color .15s,color .15s}
.sort-btn:hover{border-color:var(--primary);color:var(--primary)}
.sort-btn[aria-expanded="true"]{border-color:var(--primary)}
.sort-btn[aria-expanded="true"] .ico{color:var(--primary)}
.sort-btn .ico{width:14px;height:14px;color:var(--muted);flex:0 0 14px}
.sort-btn .caret{width:9px;height:9px;color:var(--faint);transition:transform .18s}
.sort-btn[aria-expanded="true"] .caret{transform:rotate(180deg)}
.sort-btn .lb{color:var(--faint);font-size:11.5px}
.sort-menu{position:absolute;top:calc(100% + 7px);left:0;min-width:212px;padding:5px;background:var(--surface);border:1px solid var(--border);border-radius:11px;box-shadow:0 10px 32px rgba(0,0,0,.14);z-index:60}
.sort-menu[hidden]{display:none}
/* 最右侧下拉：向左展开，避免贴边溢出 */
.sort-menu.r{left:auto;right:0}
.sort-menu.r::before{left:auto;right:18px}
.sort-opt svg{width:13px;height:13px;flex:0 0 13px}
/* 排序：按钮宽度固定（Star/Forks 切换不跳动），菜单与按钮同宽 */
#sortLabel{display:inline-block;min-width:38px;text-align:left}
#sortMenu{width:100%;min-width:0}
/* 排序按钮左侧图标随当前排序切换：Star ↔ Forks */
#sortIco{display:inline-flex;align-items:center;flex:0 0 12px}
#sortIco .icof{display:none}
#sortBtn.fork .icos{display:none}
#sortBtn.fork .icof{display:inline-flex}
.sort-menu::before{content:"";position:absolute;top:-5px;left:18px;width:9px;height:9px;background:var(--surface);border-left:1px solid var(--border);border-top:1px solid var(--border);transform:rotate(45deg)}
.sort-opt{display:flex;align-items:center;gap:9px;height:32px;padding:0 9px;border-radius:7px;color:var(--text);font-size:12.5px;cursor:pointer;white-space:nowrap}
.sort-opt:hover{background:var(--primary-soft)}
.sort-opt.on{background:var(--primary-soft);color:var(--primary);font-weight:600}
.sort-sep{height:1px;background:var(--border);margin:4px 6px}
.range-custom{padding:2px 8px 6px}
.rc-lb{font-size:11px;color:var(--faint);margin:0 0 5px 1px}
.rc-row{display:flex;align-items:center;gap:6px}
.rc-row .sep{color:var(--faint);font-size:12px}
.range-custom select{flex:1;min-width:0;height:28px;padding:0 6px;border:1px solid var(--border);border-radius:7px;background:var(--surface);color:var(--text);font-size:12px;cursor:pointer;outline:none}
.range-custom select:focus{border-color:var(--primary);box-shadow:0 0 0 3px var(--primary-soft)}
.bar input{flex:1;min-width:170px;height:32px;padding:0 12px;border:1px solid var(--border);border-radius:8px;background:var(--surface);color:var(--text);font-size:13px;outline:none}
.bar input:focus{border-color:var(--primary);box-shadow:0 0 0 3px var(--primary-soft)}
.result{color:var(--muted);font-size:12px;margin-left:auto;white-space:nowrap;font-variant-numeric:tabular-nums;min-width:0;overflow:hidden;text-overflow:ellipsis}
/* 卡片：与首页一致 */
.cards{display:flex;flex-direction:column;gap:12px}
.card{position:relative;background:var(--surface);padding:16px 18px;display:flex;gap:14px;cursor:pointer;transition:all .18s;box-shadow:var(--shadow);border-radius:12px}
.card[hidden]{display:none}
.card:hover{box-shadow:var(--shadow-hover);transform:translateY(-1px)}
.card:hover .name{color:var(--primary)}
.rk{flex:0 0 26px;width:26px;display:flex;align-items:center;justify-content:flex-end;font-size:15px;font-weight:700;color:var(--faint);font-variant-numeric:tabular-nums;line-height:1}
.card.top3 .rk{color:var(--primary)}
.thumb{width:86px;height:86px;flex:0 0 86px;overflow:hidden;border-radius:10px;background:var(--soft);display:flex;align-items:center;justify-content:center;position:relative;text-decoration:none}
.thumb img{position:absolute;inset:0;width:100%;height:100%;object-fit:cover;display:block;opacity:0;transition:opacity .3s ease}
.thumb img.ok{opacity:1}
.body{flex:1;min-width:0}
.line1{display:flex;align-items:center;gap:9px;flex-wrap:nowrap}
.name{color:var(--text);font-size:16.5px;font-weight:700;text-decoration:none;white-space:nowrap;flex-shrink:0}
.name:hover{color:var(--primary)}
.badge{font-size:11px;padding:2px 8px;border-radius:5px;background:var(--primary-soft);color:var(--primary);white-space:nowrap;font-weight:500;flex-shrink:0}
.tagline{color:var(--text);font-size:14px;font-weight:600;line-height:1.5;min-width:0;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.card-fav{margin-left:auto;width:24px;height:24px;border:1px solid var(--border);border-radius:6px;background:transparent;color:var(--faint);cursor:pointer;display:inline-flex;align-items:center;justify-content:center;flex:0 0 24px;padding:0}
.card-fav svg{width:13px;height:13px}
.card-fav:hover{color:#c9922f}
.card-fav.on{color:#c9922f;border-color:#e8c987;background:transparent}
html.dark .card-fav.on{color:#e0b45c;border-color:#c9922f}
.detail{color:var(--muted);font-size:13px;line-height:1.6;margin-top:5px;display:-webkit-box;-webkit-line-clamp:2;-webkit-box-orient:vertical;overflow:hidden}
.detail a{color:var(--primary);text-decoration:none}
.detail a:hover{text-decoration:underline}
.meta{color:var(--faint);font-size:11.5px;margin-top:9px;display:flex;gap:12px;flex-wrap:wrap;align-items:center}
.meta a{color:inherit;text-decoration:none;white-space:nowrap}
.meta a:hover{color:var(--primary);text-decoration:underline}
.meta a.meta-detail{display:inline-flex;align-items:center;gap:2px;color:var(--muted);opacity:.8}
.meta a.meta-detail:hover{color:var(--primary);opacity:1;text-decoration:underline}
.meta a.meta-site{display:inline-flex;align-items:center;gap:2px;color:var(--muted);opacity:.8}
.meta a.meta-site:hover{color:var(--primary);opacity:1;text-decoration:underline}
.meta a.meta-site svg{width:12px;height:12px}
.meta .ow{color:var(--faint)}
.meta .stats{display:inline-flex;align-items:center;gap:12px;margin-left:auto;flex:0 0 auto;line-height:1}
.meta .stat{display:inline-flex;align-items:center;gap:3px;color:var(--muted);font-variant-numeric:tabular-nums;line-height:1}
.meta .stat svg{width:12px;height:12px;flex:0 0 12px}
.si{width:12px;height:12px;flex:0 0 12px;display:inline-block;vertical-align:-1px}
.meta .stat.star{color:#c9922f}
html.dark .meta .stat.star{color:#e0b45c}
.to-top{position:fixed;right:26px;bottom:28px;z-index:60;width:42px;height:42px;border-radius:50%;
  background:var(--surface);border:1px solid var(--border);color:var(--muted);cursor:pointer;
  display:flex;align-items:center;justify-content:center;box-shadow:0 4px 16px rgba(0,0,0,.12);
  opacity:0;visibility:hidden;transform:translateY(8px);transition:.2s}
.to-top.show{opacity:1;visibility:visible;transform:none}
.to-top:hover{color:var(--primary);border-color:var(--primary);background:var(--primary-soft)}
.to-top svg{width:19px;height:19px}
.empty{background:var(--surface);border-radius:12px;text-align:center;color:var(--muted);padding:64px 20px;font-size:13px}
.empty[hidden]{display:none}
.more{display:block;margin:20px auto 48px;padding:9px 30px;border:1px solid var(--border);background:var(--surface);color:var(--muted);border-radius:999px;font:inherit;font-size:13px;cursor:pointer;transition:color .18s,border-color .18s}
.more[hidden]{display:none}
.more:hover{color:var(--primary);border-color:var(--primary)}
.more.loading{opacity:.55;cursor:default}
/* 图标/原图查看：与首页一致 */
.imgview{position:fixed;inset:0;z-index:999;background:rgba(10,14,22,.82);display:flex;align-items:center;justify-content:center;backdrop-filter:blur(4px)}
.imgview.hide{display:none}
.imgview img{max-width:min(92vw,1100px);max-height:88vh;object-fit:contain;border-radius:12px;box-shadow:0 12px 48px rgba(0,0,0,.45);opacity:0;transition:opacity .25s ease;cursor:zoom-out}
.imgview img.ok{opacity:1}
.imgview.loading::before{content:'';position:absolute;width:36px;height:36px;border:3px solid rgba(255,255,255,.25);border-top-color:#fff;border-radius:50%;animation:imgview-spin .8s linear infinite}
@keyframes imgview-spin{to{transform:rotate(360deg)}}
.imgview-close{position:fixed;top:18px;right:22px;width:40px;height:40px;border-radius:50%;border:1px solid rgba(255,255,255,.25);background:rgba(255,255,255,.12);color:#fff;display:flex;align-items:center;justify-content:center;cursor:pointer;transition:background .15s}
.imgview-close:hover{background:rgba(255,255,255,.25)}
@media(max-width:720px){
  .topsearch{width:100%}
  .logo-text{display:none}
  .kbd{display:none}
  .card{padding:13px;gap:11px}
  .rk{flex-basis:20px;width:20px;font-size:13.5px}
  .thumb{width:72px;height:72px;flex-basis:72px}
  .name{font-size:15px}
  .tagline{display:none}
  .detail{-webkit-line-clamp:2}
}
"""

    js = """
(function(){
  var d=document.documentElement;
  try{if(localStorage.getItem('hg-theme')==='dark')d.classList.add('dark')}catch(e){}
  var tb=document.getElementById('themeBtn');
  function icon(dark){
    if(!tb)return;
    tb.innerHTML=dark
      ?'<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M13.5 10.2A6 6 0 0 1 5.8 2.5a6 6 0 1 0 7.7 7.7z"/></svg>'
      :'<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="8" cy="8" r="3.2"/><path d="M8 1v2M8 13v2M1 8h2M13 8h2M3.2 3.2l1.4 1.4M11.4 11.4l1.4 1.4M12.8 3.2l-1.4 1.4M4.6 11.4l-1.4 1.4"/></svg>';
  }
  icon(d.classList.contains('dark'));
  if(tb)tb.onclick=function(){
    var dark=d.classList.toggle('dark');icon(dark);
    try{localStorage.setItem('hg-theme',dark?'dark':'light')}catch(e){}
  };

  var list=document.getElementById('list'),
      seg=document.getElementById('seg'),
      btn=document.getElementById('rangeBtn'),
      menu=document.getElementById('rangeMenu'),
      sortBtn=document.getElementById('sortBtn'),
      sortMenu=document.getElementById('sortMenu'),
      sortLabel=document.getElementById('sortLabel'),
      lb=document.getElementById('rangeLabel'),
      from=document.getElementById('rFrom'),
      to=document.getElementById('rTo'),
      q=document.getElementById('q'),
      res=document.getElementById('result'),
      empty=document.getElementById('empty'),
      TOTAL=__TOTAL__, LATEST=__LATEST__, SPAN=__SPAN__, RESULT=__RESULT__,
      key='star', preset='all', lo='', hi='', STORE='hg-stars-view',
      SITE_LABEL=__T_SITE__, LANG=__LANG__, PSIZE=__PSIZE__,
      SSR_SIG=__SSR_SIG__, DEF_N=__DEF_N__,
      more=document.getElementById('more'),
      rendered=0, shown=DEF_N, loading=false, reqId=0, qTimer=0;

  function saveView(){
    try{localStorage.setItem(STORE,JSON.stringify({
      key:key, preset:preset, lo:from?from.value:'', hi:to?to.value:'', q:q?q.value:''
    }))}catch(e){}
  }

  /* 「收录时间」数值定宽：按所有预设里最长的一条撑开，切换预设时按钮长度不跳动 */
  (function(){
    if(!lb)return;
    var LABELS=[__T_ALL__,__T_M3__,__T_Y1__,__T_Y3__,__T_CUSTOM__];
    var probe=document.createElement('span');
    probe.style.cssText='position:absolute;left:-9999px;top:0;visibility:hidden;white-space:nowrap;font:inherit';
    lb.parentNode.appendChild(probe);
    var w=0;
    for(var i=0;i<LABELS.length;i++){
      probe.textContent=LABELS[i];
      if(probe.offsetWidth>w)w=probe.offsetWidth;
    }
    probe.parentNode.removeChild(probe);
    if(w){lb.style.display='inline-block';lb.style.width=(w+1)+'px';lb.style.textAlign='left'}
  })();

  function ymIdx(s){var p=(s||'').split('.');return (+p[0])*12+(+p[1]-1)}
  function idxYm(i){var y=Math.floor(i/12),m=i%12+1;return y+'.'+(m<10?'0':'')+m}
  function bounds(){
    if(preset==='all')return['',''];
    if(preset==='custom')return[from.value||'',to.value||''];
    var b=ymIdx(LATEST);
    if(preset==='m3')return[idxYm(b-2),''];
    if(preset==='y1')return[idxYm(b-11),''];
    if(preset==='y3')return[idxYm(b-35),''];
    return['',''];
  }
  function sig(){
    return key+'|'+preset+'|'+(lo||'')+'|'+(hi||'')+'|'+(((q&&q.value)||'').trim());
  }
  function pageURL(off){
    return '/api/stars/page?lang='+LANG+'&key='+key
      +'&lo='+encodeURIComponent(lo||'')+'&hi='+encodeURIComponent(hi||'')
      +'&q='+encodeURIComponent(((q&&q.value)||'').trim())
      +'&offset='+off+'&limit='+PSIZE;
  }
  /* 新追加的卡片：补「官网」入口（与首页共用 sites.js），并同步收藏星标 */
  function decorate(scope){
    var sites=window.HG_SITES||{};
    [].forEach.call((scope||document).querySelectorAll('.card'),function(c){
      if(c.dataset.siteDone)return;
      c.dataset.siteDone='1';
      var u=(sites[(c.dataset.k||'').toLowerCase()]||'').toString().trim();
      if(!u)return;
      var a=document.createElement('a');
      a.className='meta-site';a.href=u;a.target='_blank';a.rel='noopener';
      a.title=SITE_LABEL+' · '+u;
      a.innerHTML='<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5">'
        +'<circle cx="8" cy="8" r="5.6"/><path d="M2.6 8h10.8M8 2.4c1.6 1.7 2.4 3.6 2.4 5.6S9.6 12.3 8 13.6C6.4 11.9 5.6 10 5.6 8S6.4 4.1 8 2.4z"/></svg>'+SITE_LABEL;
      var stats=c.querySelector('.meta .stats');
      if(stats&&stats.parentNode)stats.parentNode.insertBefore(a,stats);
    });
    if(typeof syncFavBtns==='function')syncFavBtns();
  }
  function paint(html,append){
    if(append)list.insertAdjacentHTML('beforeend',html);
    else list.innerHTML=html;
    decorate();
  }
  function updateBar(){
    empty.hidden=shown>0;
    res.textContent=RESULT.replace('{t}',TOTAL).replace('{span}',SPAN).replace('{n}',shown);
    if(more){
      more.hidden=rendered>=shown;
      more.disabled=false;
      more.classList.remove('loading');
    }
  }
  /* 分页取数：reset=true 重取第一页（筛选/排序变化），否则追加下一页 */
  function load(reset){
    if(loading&&!reset)return;   /* 追加请求进行中就别再排一个；重取首屏则直接抢占（旧响应按 reqId 丢弃） */
    loading=true;
    if(more){more.disabled=true;more.classList.add('loading')}
    var off=reset?0:rendered, my=++reqId;
    fetch(pageURL(off),{headers:{'Accept':'application/json'},credentials:'same-origin'})
      .then(function(r){return r.json()})
      .then(function(d){
        if(my!==reqId)return;
        loading=false;
        shown=+d.total||0;
        if(reset){rendered=0;paint(d.html||'',false)}
        else paint(d.html||'',true);
        rendered+=+d.count||0;
        updateBar();
      })
      .catch(function(){
        if(my!==reqId)return;
        loading=false;
        if(more){more.disabled=false;more.classList.remove('loading')}
      });
  }
  function apply(){
    var b=bounds();lo=b[0];hi=b[1];
    load(true);
  }
  function setPreset(p,fire){
    preset=p;
    [].forEach.call(menu.querySelectorAll('.sort-opt'),function(o){o.classList.toggle('on',o.dataset.range===p)});
    var label={all:__T_ALL__,m3:__T_M3__,y1:__T_Y1__,y3:__T_Y3__,custom:__T_CUSTOM__}[p]||__T_ALL__;
    lb.textContent=label;
    if(fire!==false)apply();
    saveView();
  }
  function openMenu(on){
    menu.hidden=!on;btn.setAttribute('aria-expanded',on?'true':'false');
  }
  if(btn){
    btn.onclick=function(e){e.stopPropagation();openMenu(menu.hidden)};
    menu.addEventListener('click',function(e){
      var o=e.target.closest('.sort-opt');
      if(o){setPreset(o.dataset.range);openMenu(false)}
      e.stopPropagation();
    });
    document.addEventListener('click',function(e){if(!menu.hidden&&!menu.contains(e.target))openMenu(false)});
    document.addEventListener('keydown',function(e){if(e.key==='Escape'&&!menu.hidden)openMenu(false)});
    [from,to].forEach(function(s){
      if(s)s.addEventListener('change',function(){setPreset('custom');openMenu(false)});
    });
  }
  /* 排序下拉：Star（默认）/ Forks */
  function setSort(k,fire){
    key=(k==='fork')?'fork':'star';
    if(sortLabel)sortLabel.textContent=(key==='fork'?'Forks':'Star');
    if(sortBtn)sortBtn.classList.toggle('fork',key==='fork');
    if(sortMenu)[].forEach.call(sortMenu.querySelectorAll('.sort-opt'),function(o){
      o.classList.toggle('on',o.getAttribute('data-key')===key)});
    if(fire){apply();saveView()}
  }
  function openSort(on){
    if(!sortMenu)return;
    sortMenu.hidden=!on;
    if(sortBtn)sortBtn.setAttribute('aria-expanded',on?'true':'false');
  }
  if(sortBtn){
    sortBtn.onclick=function(e){e.stopPropagation();openSort(sortMenu.hidden)};
    sortMenu.addEventListener('click',function(e){
      var o=e.target.closest('.sort-opt');
      if(o){setSort(o.getAttribute('data-key'),true);openSort(false)}
      e.stopPropagation();
    });
    document.addEventListener('click',function(e){if(!sortMenu.hidden&&!sortMenu.contains(e.target))openSort(false)});
    document.addEventListener('keydown',function(e){if(e.key==='Escape'&&!sortMenu.hidden)openSort(false)});
  }
  /* 搜索框（顶部栏）：清除按钮 / `/` 聚焦 / 结果计数 */
  var clearQ=document.getElementById('clearQ'), sbox=q&&q.parentNode;
  function syncClear(){
    var on=!!(q&&q.value);
    if(clearQ)clearQ.classList.toggle('show',on);
    if(sbox)sbox.classList.toggle('has-val',on);
  }
  if(clearQ)clearQ.onclick=function(){q.value='';apply();saveView();syncClear();q.focus()};
  document.addEventListener('keydown',function(e){
    if(e.key==='/'&&document.activeElement!==q&&q){e.preventDefault();q.focus()}
  });
  if(q)q.addEventListener('input',function(){
    saveView();syncClear();
    clearTimeout(qTimer);
    qTimer=setTimeout(function(){apply()},220);   /* 防抖：打到服务端过滤 */
  });
  /* 返回顶部 */
  var toTop=document.getElementById('toTop');
  if(toTop)toTop.onclick=function(){window.scrollTo(0,0)};

  /* 顶栏随滚动隐藏 / 显示：向下累计滚过约 3 个卡片高度(540px)才收起（阅读意图明确），
     向上回滚约 2 个卡片高度(360px)即露出，回到顶部必然显示 */
  var root=document.documentElement,ref=null,hid=false;   /* ref 惰性初始化：首个滚动事件只定基准 */
  /* 只有用户真实输入(wheel/touch/按键/拖动)引起的滚动才参与显隐；
     图片加载触发的滚动锚定(hash/页面恢复等)只重置基准，不误判为用户滚动 */
  var userScrollUntil=0,progUntil=0;
  function markUserScroll(){userScrollUntil=performance.now()+450}
  ['wheel','touchmove','pointerdown'].forEach(function(ev){window.addEventListener(ev,markUserScroll,{passive:true})});
  window.addEventListener('keydown',function(e){if(['ArrowDown','ArrowUp','PageDown','PageUp',' ','Home','End'].indexOf(e.key)>=0)markUserScroll()});
  document.addEventListener('click',function(e){if(e.target.closest&&e.target.closest('a[href^="#"]'))progUntil=performance.now()+400});
  window.addEventListener('scroll',function(){
    var y=window.scrollY;
    if(toTop)toTop.classList.toggle('show',y>240);
    if(ref===null){ref=y;return}
    if(performance.now()<progUntil||y>8&&performance.now()>userScrollUntil){ref=y;return}
    var dy=y-ref,want=hid;
    if(y<=8){want=false}
    else if(!hid){
      if(dy>=540)want=true;        /* 显示中：向下净滚约 3 个卡片高度才隐藏 */
      else if(dy<0)ref=y;          /* 上滚时基准点跟随，重新累计向下距离 */
    }else if(dy>0){ref=y}          /* 隐藏中：下滚基准跟随，回滚量始终从当前最低点起算 */
    else if(-dy>=360){want=false}  /* 隐藏中：从最低点回滚约 2 个卡片高度即恢复 */
    if(want!==hid){
      hid=want;ref=y;root.classList.toggle('hd',hid);
      if(hid&&menu&&!menu.hidden)openMenu(false);
    }
  },{passive:true});
  /* ---------- 本地收藏：与首页共用 localStorage hg_favs ---------- */
  /* 收藏数据直接复用顶栏收藏组件的那一份，保证两处永远同步 */
  var FAV_KEY='hg_favs', FAVS=(window.FavWidget&&FavWidget.all)?FavWidget.all():{};
  if(!window.FavWidget){try{FAVS=JSON.parse(localStorage.getItem(FAV_KEY)||'{}')||{}}catch(e){FAVS={}}}
  function saveFavs(){
    try{localStorage.setItem(FAV_KEY,JSON.stringify(FAVS))}catch(e){}
    if(window.FavWidget)FavWidget.refresh();
  }
  var FAV_ICO_OFF='__FAV_OFF__', FAV_ICO_ON='__FAV_ON__';
  function fnum(n){
    n=+n||0;
    return n>=1e6?(n/1e6).toFixed(1).replace(/\.0$/,'')+'m':n>=1000?(n/1000).toFixed(1).replace(/\.0$/,'')+'k':String(n);
  }
  function syncFavBtns(){
    [].forEach.call(document.querySelectorAll('.cards .card-fav'),function(b){
      var on=!!FAVS[b.dataset.fav];
      b.classList.toggle('on',on);
      b.title=on?'__UNSAVE__':'__SAVE__';
      b.innerHTML=on?FAV_ICO_ON:FAV_ICO_OFF;
    });
  }
  syncFavBtns();
  /* 顶栏收藏面板里增删后，同步刷新卡片上的星标 */
  if(window.FavWidget)FavWidget.onChange(function(){syncFavBtns()});
  /* 官网入口：与首页共用 data/sites.js，按仓库名匹配后插在 Star 左侧（新追加卡片同样处理） */
  decorate();
  /* 图标 / 原图查看弹层：与首页一致 */
  var imgview=document.getElementById('imgview'), imgviewImg=document.getElementById('imgviewImg');
  function openRawImage(u){
    imgview.classList.remove('hide');imgview.classList.add('loading');
    imgviewImg.classList.remove('ok');imgviewImg.removeAttribute('src');
    imgviewImg.onload=function(){imgviewImg.classList.add('ok');imgview.classList.remove('loading')};
    imgviewImg.onerror=function(){closeRawImage()};
    imgviewImg.src=u;
  }
  function closeRawImage(){
    imgview.classList.add('hide');imgview.classList.remove('loading');imgviewImg.removeAttribute('src');
  }
  imgview.addEventListener('click',closeRawImage);
  document.addEventListener('keydown',function(e){if(e.key==='Escape'&&!imgview.classList.contains('hide'))closeRawImage()});
  /* 卡片点击/收藏/图标查看统一在末尾的通用绑定中处理（覆盖所有仓库与 trending 卡片） */
  /* 恢复本地保存的筛选条件：排序 / 时间预设 / 自定义区间 / 搜索词 */
  var saved=null;
  try{saved=JSON.parse(localStorage.getItem(STORE)||'null')}catch(e){}
  if(saved&&typeof saved==='object'){
    if(saved.key==='star'||saved.key==='fork')setSort(saved.key,false);
    if(typeof saved.q==='string'&&q)q.value=saved.q.slice(0,120);
    if(/^\\d{4}\\.\\d{2}$/.test(saved.lo||'')&&from)from.value=saved.lo;
    if(/^\\d{4}\\.\\d{2}$/.test(saved.hi||'')&&to)to.value=saved.hi;
    var p=['all','m3','y1','y3','custom'].indexOf(saved.preset)>=0?saved.preset:(LATEST?'m3':'all');
    if(p==='custom'&&!(from&&from.value)&&!(to&&to.value))p='all';   /* 空区间退回不限 */
    setPreset(p,false);
  }else{
    setPreset(LATEST ? 'm3' : 'all',false);   /* 默认最近 3 个月；无月份数据时退回不限 */
  }
  syncClear();
  /* 首屏 SSR 已按默认条件渲染好一页：只有本地保存的筛选与它不同，才重新取数 */
  var _b=bounds();lo=_b[0];hi=_b[1];
  if(sig()===SSR_SIG){
    rendered=list.querySelectorAll('.card').length;
    shown=Math.max(DEF_N,rendered);
    decorate();updateBar();
  }else{
    load(true);
  }
  /* 滚动到底自动追加下一页；「加载更多」按钮同时保留为手动兜底 */
  if(more){
    more.addEventListener('click',function(){load(false)});
    if(window.IntersectionObserver){
      new IntersectionObserver(function(es){
        if(es[0].isIntersecting&&!loading&&rendered<shown)load(false);
      },{rootMargin:'600px 0px'}).observe(more);
    }
  }
  /* ---------- 榜单 tab 切换：所有仓库 / 日榜 / 周榜 / 月榜 ---------- */
  var tabsWrap=document.getElementById('tabs');
  var TR_INFO=__TR_INFO__;
  var barRes=document.getElementById('result'),barTr=document.getElementById('trInfo'),
      barRng=document.getElementById('dsel'),barSeg=document.getElementById('seg');
  function switchTab(name){
    if(!tabsWrap)return;
    var isAll=(name==='all');
    [].forEach.call(tabsWrap.querySelectorAll('.tab'),function(t){t.classList.toggle('on',t.getAttribute('data-tab')===name)});
    ['all','daily','weekly','monthly'].forEach(function(v){
      var el=document.getElementById('view-'+v);
      if(el)el.hidden=(v!==name);
    });
    /* 右侧：所有仓库=筛选统计 + 收录时间 + 排序；trending=榜单名 + 抓取时间 */
    if(barRes)barRes.hidden=!isAll;
    if(barRng)barRng.hidden=!isAll;
    if(barSeg)barSeg.hidden=!isAll;
    if(barTr){barTr.hidden=isAll;if(!isAll)barTr.innerHTML=TR_INFO[name]||''}
    try{localStorage.setItem('hg-stars-tab',name)}catch(e){}
  }
  if(tabsWrap){
    tabsWrap.addEventListener('click',function(e){
      var t=e.target.closest('.tab');if(!t)return;
      switchTab(t.getAttribute('data-tab'));
      /* 切换榜单后回到顶部，避免停留在上一个榜单的滚动位置 */
      try{window.scrollTo(0,0)}catch(err){}
    });
  }
  /* 恢复上次的 tab（默认 all）；支持 ?tab=daily|weekly|monthly 深链 */
  var savedTab='all';
  try{
    var qsTab=(location.search.match(/[?&]tab=(all|daily|weekly|monthly)/)||[])[1];
    savedTab=qsTab||localStorage.getItem('hg-stars-tab')||'all';
  }catch(e){}
  if(['all','daily','weekly','monthly'].indexOf(savedTab)<0)savedTab='all';
  switchTab(savedTab);
  /* 收藏/点击/图标查看/官网：同时作用于所有仓库与 trending 卡片 */
  [].forEach.call(document.querySelectorAll('.cards'),function(container){
    container.addEventListener('click',function(e){
      var fav=e.target.closest('.card-fav');
      if(fav){
        e.preventDefault();e.stopPropagation();
        var k=fav.dataset.fav;
        var card=fav.closest('.card');
        if(FAVS[k])delete FAVS[k];
        else FAVS[k]={
          url:'https://github.com/'+card.dataset.k,
          name:(card.querySelector('.name')||{}).textContent||k,
          cat:(card.querySelector('.badge')||{}).textContent||'',
          issue:0,
          img:(card.querySelector('img')||{}).getAttribute('src')||'',
          desc:[(card.querySelector('.tagline')||{}).textContent,(card.querySelector('.detail')||{}).textContent].filter(Boolean).join(' '),
          stars:card.dataset.s?fnum(card.dataset.s):'',
          t:Date.now()
        };
        saveFavs();syncFavBtns();
        return;
      }
      var tv=e.target.closest('.thumb[data-view]');
      if(tv){e.preventDefault();e.stopPropagation();openRawImage(tv.getAttribute('data-view'));return}
      if(e.target.closest('a'))return;
      var c=e.target.closest('.card');
      if(c&&c.dataset.k)window.open('https://github.com/'+c.dataset.k,'_blank','noopener');
    });
  });
})();
"""
    # 右侧 trending 信息文案（每个榜单一条，含抓取时间）
    _tr_upd = html.escape(trending.get('updatedAt') or '—')
    tr_info = {}
    for _k, _lb in (('daily', T['tabDaily']), ('weekly', T['tabWeekly']), ('monthly', T['tabMonthly'])):
        tr_info[_k] = ('<b>' + T['trending'] + ' · ' + _lb + '</b> · '
                       + T['updatedAt'] + ' ' + _tr_upd)

    js = (js.replace('__TOTAL__', str(total))
            .replace('__DEF_N__', str(default_n))
            .replace('__SSR_SIG__', json.dumps('star|' + default_preset + '|' + default_lo + '||'))
            .replace('__PSIZE__', str(PAGE_SIZE))
            .replace('__LANG__', json.dumps(lang))
            .replace('__LATEST__', json.dumps(latest))
            .replace('__SPAN__', json.dumps(span, ensure_ascii=False))
            .replace('__RESULT__', json.dumps(T['result'], ensure_ascii=False))
            .replace('__TR_INFO__', json.dumps(tr_info, ensure_ascii=False))
            .replace('__T_ALL__', json.dumps(T['all'], ensure_ascii=False))
            .replace('__T_M3__', json.dumps(T['m3'], ensure_ascii=False))
            .replace('__T_Y1__', json.dumps(T['y1'], ensure_ascii=False))
            .replace('__T_Y3__', json.dumps(T['y3'], ensure_ascii=False))
            .replace('__T_CUSTOM__', json.dumps(T['custom'], ensure_ascii=False))
            .replace('__T_SITE__', json.dumps(T['site'], ensure_ascii=False))
            .replace('__FAV_OFF__', fav_icon)
            .replace('__FAV_ON__', fav_icon_on)
            .replace('__SAVE__', save_label)
            .replace('__UNSAVE__', star_label))

    favicon = ("<link rel=\"icon\" type=\"image/svg+xml\" href=\"data:image/svg+xml,"
               "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'>"
               "<defs><linearGradient id='g' x1='0' y1='0' x2='1' y2='1'>"
               "<stop offset='0' stop-color='%231e80ff'/><stop offset='1' stop-color='%2361b5ff'/>"
               "</linearGradient></defs><rect x='2' y='2' width='60' height='60' rx='16' fill='url(%23g)'/>"
               "<text x='32' y='46' text-anchor='middle' font-family='Arial,sans-serif' "
               "font-size='42' font-weight='800' fill='%23fff'>H</text></svg>\">")

    return ('<!DOCTYPE html><html lang="' + ('en' if is_en else 'zh-CN') + '"><head><meta charset="UTF-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            + PREFS_BOOT_JS + favicon +
            '<title>' + T['title'] + ' · HelloGitHub</title>'
            '<style>' + css + '</style>'
            # 顶栏收藏按钮：三页共用的同一个组件
            '<link rel="stylesheet" href="/assets/fav-widget.css?v=20261130b">'
            '<script src="/assets/fav-widget.js?v=20261130b"></script>'
            '</head><body>'
            '<header class="topbar"><div class="topbar-inner">'
            '<a class="logo" href="/"><span class="logo-mark">H</span>'
            '<span class="logo-text"><h1>HelloGitHub</h1><span>' + T['logoSub'] + '</span></span></a>'
            '<div class="topsearch" role="search">'
            '<svg viewBox="0 0 16 16" width="17" height="17" fill="none" stroke="currentColor" stroke-width="1.7"><circle cx="6.8" cy="6.8" r="4.6"/><path d="M10.2 10.2L14 14"/></svg>'
            '<input id="q" type="text" placeholder="' + T['search'] + '" autocomplete="off">'
            '<button class="clear-btn" id="clearQ" title="' + T['clear'] + '" aria-label="' + T['clear'] + '">'
            '<svg viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 4l8 8M12 4l-8 8"/></svg></button>'
            '<span class="kbd">/</span></div>'
            '<div class="topactions">'
            '<a class="home-btn" href="/" title="' + T['home'] + '" aria-label="' + T['home'] + '">' + home_icon + '</a>'
            + fav_wrap_html(T['fav'], T['favSearch']) +
            '<button class="tbtn" id="themeBtn" title="' + T['theme'] + '" aria-label="' + T['theme'] + '">'
            '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="8" cy="8" r="3.2"/><path d="M8 1v2M8 13v2M1 8h2M13 8h2M3.2 3.2l1.4 1.4M11.4 11.4l1.4 1.4M12.8 3.2l-1.4 1.4M4.6 11.4l-1.4 1.4"/></svg></button>'
            '<a class="tbtn lang" href="/stars?lang=' + ('zh' if is_en else 'en') + '" onclick="try{localStorage.setItem(\'hg-lang\',\'' + ('zh' if is_en else 'en') + '\');document.cookie=\'hg-lang=' + ('zh' if is_en else 'en') + '; Path=/; Max-Age=31536000; SameSite=Lax\'}catch(e){}" title="' + T['lang'] + '">' + T['langShort'] + '</a>'
            '</div></div></header>'
            '<div class="wrap">' + sprite +
            # 顶部单行：左侧榜单 tab，右侧信息 + 收录时间 + 排序
            '<div class="bar" id="bar">'
            '<nav class="tabs" id="tabs">'
            '<button type="button" class="tab on" data-tab="all">' + T['tabAll']
            + '<span class="cnt">' + str(total) + '</span></button>'
            '<button type="button" class="tab" data-tab="daily">' + T['tabDaily']
            + '<span class="cnt">' + str(len(trending.get('boards', {}).get('daily', []))) + '</span></button>'
            '<button type="button" class="tab" data-tab="weekly">' + T['tabWeekly']
            + '<span class="cnt">' + str(len(trending.get('boards', {}).get('weekly', []))) + '</span></button>'
            '<button type="button" class="tab" data-tab="monthly">' + T['tabMonthly']
            + '<span class="cnt">' + str(len(trending.get('boards', {}).get('monthly', []))) + '</span></button>'
            '</nav>'
            # 右侧信息：所有仓库用筛选统计，trending 用抓取时间（JS 切换）
            '<div class="result" id="result">' + T['result'].replace('{t}', str(total)).replace('{span}', span).replace('{n}', str(default_n)) + '</div>'
            '<span class="tr-info" id="trInfo" hidden></span>'
            '<div class="dsel" id="dsel"><button type="button" class="sort-btn" id="rangeBtn" aria-haspopup="true" aria-expanded="false"' 
            ' title="' + T['added'] + '">' + cal_icon + '<span class="lb">' + T['added'] + '</span>'
            '<span id="rangeLabel">' + T['m3'] + '</span>' + caret_icon + '</button>'
            '<div class="sort-menu" id="rangeMenu" hidden>'
            '<div class="sort-opt on" data-range="all">' + T['all'] + '</div>'
            '<div class="sort-sep"></div>'
            '<div class="sort-opt" data-range="m3">' + T['m3'] + '</div>'
            '<div class="sort-opt" data-range="y1">' + T['y1'] + '</div>'
            '<div class="sort-opt" data-range="y3">' + T['y3'] + '</div>'
            '<div class="sort-sep"></div>'
            '<div class="range-custom"><div class="rc-lb">' + T['custom'] + '</div>'
            '<div class="rc-row"><select id="rFrom" aria-label="' + T['custom'] + '">' + opts + '</select>'
            '<span class="sep">—</span>'
            '<select id="rTo" aria-label="' + T['custom'] + '">' + opts + '</select></div></div>'
            '</div></div>'
            # 最右侧：排序下拉（默认 Star），仅“所有仓库”时显示
            '<div class="dsel" id="seg">'
            '<button type="button" class="sort-btn" id="sortBtn" aria-haspopup="true" aria-expanded="false" title="' + T['sort'] + '">'
            + '<span id="sortIco"><span class="icos">' + star_icon + '</span><span class="icof">' + fork_icon + '</span></span>'
            '<span class="lb">' + T['sort'] + '</span>'
            '<span id="sortLabel">Star</span>' + caret_icon + '</button>'
            '<div class="sort-menu r" id="sortMenu" hidden>'
            '<div class="sort-opt on" data-key="star">' + star_icon + 'Star</div>'
            '<div class="sort-opt" data-key="fork">' + fork_icon + 'Forks</div>'
            '</div></div>'
            '</div>'
            # 所有仓库视图：列表
            '<div class="view" id="view-all">'
            '<div class="cards" id="list">' + body + '</div>'
            '<div class="empty" id="empty" hidden>' + T['empty'] + '</div>'
            '<button class="more" id="more" type="button" hidden>' + T['more'] + '</button>'
            '</div>'
            # 日榜 / 周榜 / 月榜视图（GitHub 全网 Trending）
            '<div class="view" id="view-daily" hidden>'
            + (('<div class="cards">' + trending_html['daily'] + '</div>') if trending_html['daily'] else ('<div class="tr-empty">' + T['noTrending'] + '</div>'))
            + '</div>'
            '<div class="view" id="view-weekly" hidden>'
            + (('<div class="cards">' + trending_html['weekly'] + '</div>') if trending_html['weekly'] else ('<div class="tr-empty">' + T['noTrending'] + '</div>'))
            + '</div>'
            '<div class="view" id="view-monthly" hidden>'
            + (('<div class="cards">' + trending_html['monthly'] + '</div>') if trending_html['monthly'] else ('<div class="tr-empty">' + T['noTrending'] + '</div>'))
            + '</div>'
            '</div>'
            '<button class="to-top" id="toTop" type="button" title="' + T['toTop'] + '" aria-label="' + T['toTop'] + '">'
            '<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"><path d="M8 13V3.5M3.8 7.7L8 3.5l4.2 4.2"/></svg>'
            '</button>'
            '<div class="imgview hide" id="imgview" title="' + T['viewOrigin'] + '">'
            '<button class="imgview-close" aria-label="' + T['viewOrigin'] + '">'
            '<svg viewBox="0 0 16 16" width="18" height="18" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round"><path d="M3.5 3.5l9 9M12.5 3.5l-9 9"/></svg>'
            '</button><img id="imgviewImg" alt=""></div>'
            '<script src="/data/sites.js" onerror="window.HG_SITES=window.HG_SITES||{}"></script>'
            '<script>' + js + '</script></body></html>')


def build_md_page(issue, lang, base, raw):
    """生成 md 预览页 HTML（管理后台与公开路由共用）。
    base: 路由前缀，用于语言切换/下载链接。issue: int。"""
    name = 'HelloGitHub%03d.md' % int(issue)
    is_en = (lang == 'en')
    label = 'English' if is_en else '中文'
    title = ('HelloGitHub Vol.%d · %s md' if is_en else 'HelloGitHub 第 %d 期 · %s md') % (int(issue), label)
    # 页面文案（中/英）
    T = {
        'site': 'Open Source' if is_en else '开源项目',
        'home': 'Website' if is_en else '官网首页',
        'fav': 'My favorites' if is_en else '我的收藏',
        'favSearch': 'Search favorites' if is_en else '搜索收藏',
        'theme': 'Toggle theme' if is_en else '切换主题',
        'lang': 'Switch language' if is_en else '切换语言',
        'toc': 'Contents' if is_en else '目录',
        'tip': 'Tips' if is_en else '小贴士',
        'tipFrom': 'Source: ' if is_en else '数据来自',
        'tipIssue': ('HelloGitHub Vol.%d periodical' if is_en else 'HelloGitHub 仓库第 %d 期月刊') % int(issue),
        'galaxy': 'Xingyun Nav' if is_en else '星云导航',
        'toTop': 'Back to top' if is_en else '返回顶部',
        'unit': ' projects' if is_en else ' 个项目',
    }
    byte_size = len(raw.encode('utf-8'))
    rendered = render_markdown(raw)
    # GitHub 源文件地址（中文 content/xxx.md，英文 content/en/xxx.md）
    gh_path = ('content/en/HelloGitHub%d.md' if lang == 'en' else 'content/HelloGitHub%d.md') % int(issue)
    gh_url = 'https://github.com/521xueweihan/HelloGitHub/blob/master/' + gh_path
    other_lang = 'zh' if lang == 'en' else 'en'
    other_label = '中' if lang == 'en' else 'EN'
    other_url = base + '?issue=%d&lang=%s' % (int(issue), other_lang)

    css = '''
:root{--bg:#f4f5f5;--surface:#fff;--border:#e5e6eb;--soft:#f0f1f2;--text:#252933;--muted:#6b707b;--faint:#9aa0ab;--primary:#1e80ff;--primary-soft:rgba(30,128,255,.10)}
html.dark{--bg:#0f1115;--surface:#1a1d24;--border:#343844;--soft:#262a34;--text:#f0f1f5;--muted:#b3b9c5;--faint:#9299a8;--primary:#5aa6ff;--primary-soft:rgba(90,166,255,.16)}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--text);font:14px/1.7 -apple-system,BlinkMacSystemFont,"Segoe UI","PingFang SC","Microsoft YaHei",sans-serif}
.topbar{position:sticky;top:0;z-index:50;height:62px;background:var(--surface);border-bottom:1px solid var(--border);transition:transform .22s ease;will-change:transform}
html.hd .topbar{transform:translateY(-100%)}
.topbar-inner{max-width:1240px;margin:0 auto;padding:0 16px;height:100%;display:grid;grid-template-columns:1fr auto 1fr;align-items:center;gap:16px}
.logo{display:flex;align-items:center;gap:9px;text-decoration:none;color:var(--text)}
.logo-mark{width:34px;height:34px;border-radius:10px;background:linear-gradient(135deg,#1e80ff,#61b5ff);display:flex;align-items:center;justify-content:center;color:#fff;font-weight:800;font-size:18px;box-shadow:0 3px 10px rgba(30,128,255,.28)}
.logo-text h1{font-size:17px;font-weight:750;line-height:1.15;margin:0}
.logo-text span{display:block;font-size:10.5px;color:var(--faint);line-height:1.2}
.doc-title{text-align:center;justify-self:center;min-width:0}
.doc-title b{display:block;font-size:14.5px;font-weight:650;white-space:nowrap;overflow:hidden;text-overflow:ellipsis}
.doc-title span{display:block;font-size:11.5px;color:var(--faint)}
.topactions{justify-self:end;display:flex;align-items:center;gap:9px}
.home-btn{height:34px;width:34px;display:inline-flex;align-items:center;justify-content:center;border-radius:8px;
  background:var(--primary-soft);color:var(--primary);text-decoration:none;border:1px solid transparent}
.home-btn:hover{border-color:var(--primary)}
.home-btn svg{width:18px;height:18px}
.btn-primary{height:34px;padding:0 15px;background:#1e80ff;border:none;border-radius:8px;color:#fff;cursor:pointer;font-size:13px;font-weight:600;display:flex;align-items:center;gap:7px;white-space:nowrap;text-decoration:none}
.btn-primary:hover{filter:brightness(1.08)}
.tbtn{height:34px;min-width:36px;padding:0 12px;background:var(--surface);color:var(--muted);cursor:pointer;font-size:13px;display:flex;align-items:center;justify-content:center;gap:6px;white-space:nowrap;border:1px solid var(--border);border-radius:8px;text-decoration:none}
.tbtn:hover{color:var(--primary);border-color:var(--primary);background:var(--primary-soft)}
.tbtn svg{width:16px;height:16px}
.tbtn.lang-btn{padding:0 13px;font-weight:500}
.layout{max-width:1240px;margin:0 auto;padding:26px 16px;display:flex;justify-content:center;gap:22px;align-items:flex-start}
.md-body{width:100%;max-width:940px;background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:30px 38px;box-shadow:0 2px 12px rgba(0,0,0,.04)}
.side{width:276px;flex:none;display:flex;flex-direction:column;gap:14px;position:sticky;top:88px;transition:top .22s ease}
html.hd .side{top:22px}
.toc{width:276px;flex:none;max-height:calc(100vh - 320px);overflow:auto;background:var(--surface);border:1px solid var(--border);border-radius:12px;padding:16px 8px}
.toc h3{font-size:12.5px;color:var(--text);font-weight:700;margin:0 8px 10px;display:flex;align-items:center;justify-content:space-between;gap:8px}
.toc a{display:flex;align-items:center;justify-content:space-between;gap:8px;padding:6px 10px;margin:2px 0;border-radius:6px;color:var(--text);text-decoration:none;font-size:12.5px;line-height:1.5}
.toc a:hover{background:var(--primary-soft);color:var(--primary)}
.toc a.active{background:var(--primary-soft);color:var(--primary);font-weight:600}
.toc-name{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.toc-total{flex:none;font-size:11px;color:var(--primary);background:var(--primary-soft);padding:1px 8px;border-radius:9px;font-weight:600}
.toc-count{flex:none;font-size:10.5px;color:var(--muted);background:var(--soft);padding:1px 7px;border-radius:9px;font-weight:500}
.toc a.active .toc-count{color:var(--primary)}
/* 小贴士卡片 */
.tip{margin:0;padding:14px 14px 12px;background:var(--surface);border:1px solid var(--border);border-radius:12px}
.tip h4{display:flex;align-items:center;gap:7px;margin:0 0 10px;font-size:12.5px;font-weight:700;color:var(--text)}
.tip h4:before{content:"";width:7px;height:7px;border-radius:50%;background:var(--primary);flex:none}
.tip p{margin:0;font-size:12px;color:var(--muted);line-height:1.75}
.tip p a{color:var(--primary);text-decoration:none}
.tip p a:hover{text-decoration:underline}
.tip-link{display:flex;align-items:center;gap:10px;margin-top:11px;padding-top:11px;border-top:1px solid var(--border);
  font-size:13px;color:var(--text);text-decoration:none}
.tip-link:hover,.tip-link:hover .ext{color:var(--primary)}
.tip-link .tip-fav{width:20px;height:20px;object-fit:contain;flex:none}
.tip-link .tip-name{font-weight:600}
.tip-link .ext{color:var(--faint);width:15px;height:15px;margin-left:auto}
.md-body h1,.md-body h2,.md-body h3,.md-body h4{line-height:1.35;margin:1.6em 0 .7em}
.md-body h1{font-size:26px;padding-bottom:.4em;border-bottom:1px solid var(--border)}
.md-body h2{font-size:21px}.md-body h3{font-size:17px}.md-body h4{font-size:15px}
.md-body h1:first-child{margin-top:0}
.md-body p{margin:.7em 0}
.md-body a{color:var(--primary);text-decoration:none}
.md-body a:hover{text-decoration:underline}
.md-body img{max-width:100%;height:auto;border-radius:8px;margin:10px 0}
.md-body blockquote{margin:1em 0;padding:8px 16px;border-left:3px solid var(--primary);background:var(--soft);color:var(--muted);border-radius:0 8px 8px 0}
.md-body ul,.md-body ol{padding-left:24px;margin:.7em 0}.md-body li{margin:.35em 0}
.md-body li.hl{background:var(--primary-soft);border-radius:8px;box-shadow:0 0 0 6px var(--primary-soft);transition:background .35s ease,box-shadow .35s ease}
.md-body code{background:var(--soft);padding:2px 6px;border-radius:5px;font:12.5px Consolas,monospace}
.md-body pre{background:var(--soft);padding:16px 18px;border-radius:9px;overflow:auto;border:1px solid var(--border)}
.md-body pre code{background:none;padding:0}
.md-body hr{border:none;border-top:1px solid var(--border);margin:1.6em 0}
.md-body table{border-collapse:collapse;width:100%;margin:1em 0}
.md-body th,.md-body td{border:1px solid var(--border);padding:7px 11px;text-align:left}
.md-body th{background:var(--soft)}
/* 返回顶部 */
.to-top{position:fixed;right:26px;bottom:28px;z-index:60;width:42px;height:42px;border-radius:50%;
  background:var(--surface);border:1px solid var(--border);color:var(--muted);cursor:pointer;
  display:flex;align-items:center;justify-content:center;box-shadow:0 4px 16px rgba(0,0,0,.12);
  opacity:0;visibility:hidden;transform:translateY(8px);transition:.2s}
.to-top.show{opacity:1;visibility:visible;transform:none}
.to-top:hover{color:var(--primary);border-color:var(--primary);background:var(--primary-soft)}
.to-top svg{width:19px;height:19px}
@media(max-width:1180px){.side{display:none}.layout{padding:16px}.md-body{padding:22px}.logo-text{display:none}.topbar-inner{padding:0 16px}}
'''

    js = '''
(function(){
  var d=document.documentElement;
  function setIcon(dark){
    var b=document.getElementById('themeBtn');if(!b)return;
    b.innerHTML=dark
      ? '<svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M13.5 10.2A6 6 0 0 1 5.8 2.5a6 6 0 1 0 7.7 7.7z"/></svg>'
      : '<svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5"><circle cx="8" cy="8" r="3.2"/><path d="M8 1v2M8 13v2M1 8h2M13 8h2M3.2 3.2l1.4 1.4M11.4 11.4l1.4 1.4M12.8 3.2l-1.4 1.4M4.6 11.4l-1.4 1.4"/></svg>';
  }
  var dark=false;try{dark=localStorage.getItem('hg-theme')==='dark'}catch(e){}
  if(dark)d.classList.add('dark');setIcon(dark);
  window.toggleTheme=function(){
    dark=d.classList.toggle('dark');
    try{localStorage.setItem('hg-theme',dark?'dark':'light')}catch(e){}
    setIcon(dark);
  };
  // 目录只保留「内容/Content」章节下的 h3 项目分类
  var all=document.querySelectorAll('#mdBody h2,#mdBody h3');
  var hs=[],inContent=false;
  all.forEach(function(h){
    var t=h.textContent.trim();
    if(h.tagName==='H2'){inContent=(t==='内容'||/^content/i.test(t));return}
    if(inContent&&h.tagName==='H3')hs.push(h);
  });
  var toc=document.getElementById('toc'),list=document.getElementById('tocList'),links=[],total=0;
  if(!hs.length){toc.style.display='none'}
  hs.forEach(function(h,k){
    h.id='sec'+k;
    // 统计该分类下的项目数：h3 之后到下一个 h2/h3 之间的 <li>，或「数字、」开头的段落
    var cnt=0,sib=h.nextElementSibling;
    while(sib&&!/^H[1-3]$/.test(sib.tagName)){
      if(sib.querySelectorAll){cnt+=sib.querySelectorAll('li').length}
      if(/^P$/.test(sib.tagName)&&/^\\d+\\s*[、.]/.test((sib.textContent||'').trim()))cnt++;
      sib=sib.nextElementSibling;
    }
    var a=document.createElement('a');a.href='#sec'+k;
    a.innerHTML='<span class="toc-name">'+h.textContent+'</span>'+(cnt?'<span class="toc-count">'+cnt+'</span>':'');
    a.onclick=function(e){e.preventDefault();
      window.scrollTo({top:h.getBoundingClientRect().top+window.pageYOffset-80,behavior:'smooth'});
      links.forEach(function(x){x.classList.remove('active')});a.classList.add('active');};
    list.appendChild(a);links.push(a);total+=cnt;
  });
  var totalEl=document.getElementById('tocTotal');if(totalEl)totalEl.textContent=total+'__UNIT__';
  if(links.length)links[0].classList.add('active');
  // 顶栏随滚动隐藏 / 显示：下滚约 3 个卡片高度(540px)才收起，回滚约 2 个卡片高度(360px)即露出，回顶恒显示
  var rootEl=document.documentElement,ref=null,hidHd=false;   /* ref 惰性初始化：首个滚动事件只定基准 */
  /* 只统计用户真实输入引起的滚动；图片加载撑高页面触发的滚动锚定只重置基准，不误判 */
  var userScrollUntil=0,progUntil=0;
  function markUserScroll(){userScrollUntil=performance.now()+450}
  ['wheel','touchmove','pointerdown'].forEach(function(ev){window.addEventListener(ev,markUserScroll,{passive:true})});
  window.addEventListener('keydown',function(e){if(['ArrowDown','ArrowUp','PageDown','PageUp',' ','Home','End'].indexOf(e.key)>=0)markUserScroll()});
  document.addEventListener('click',function(e){if(e.target.closest&&e.target.closest('a[href^="#"]'))progUntil=performance.now()+400});
  window.addEventListener('scroll',function(){
    var y=window.pageYOffset;
    if(ref===null){ref=y;return}
    if(performance.now()<progUntil||y>8&&performance.now()>userScrollUntil){ref=y;return}
    var dy=y-ref,want=hidHd;
    if(y<=8){want=false}
    else if(!hidHd){
      if(dy>=540)want=true;        /* 显示中：向下净滚约 3 个卡片高度才隐藏 */
      else if(dy<0)ref=y;          /* 上滚时基准点跟随，重新累计向下距离 */
    }else if(dy>0){ref=y}          /* 隐藏中：下滚基准跟随，回滚量始终从当前最低点起算 */
    else if(-dy>=360){want=false}  /* 隐藏中：从最低点回滚约 2 个卡片高度即恢复 */
    if(want!==hidHd){hidHd=want;ref=y;rootEl.classList.toggle('hd',hidHd)}
  },{passive:true});
  // 返回顶部
  var toTop=document.getElementById('toTop');
  if(toTop){
    toTop.onclick=function(){window.scrollTo(0,0)};
    window.addEventListener('scroll',function(){
      toTop.classList.toggle('show',window.pageYOffset>300);
      if(links.length){
        var act=0;hs.forEach(function(h,k){if(h.getBoundingClientRect().top<=120)act=k});
        links.forEach(function(a,k){a.classList.toggle('active',k===act)});
      }
    },{passive:true});
  }
  // 从首页「详情」跳转：定位到指定项目（避开固定顶栏）
  function jumpHash(){
    var h=(location.hash||'').replace(/^#/,'');
    if(!h)return;
    var el=document.getElementById(h);
    if(!el)return;
    var top=el.getBoundingClientRect().top+window.pageYOffset-84;
    window.scrollTo({top:top<0?0:top,behavior:'auto'});
    el.classList.add('hl');
    setTimeout(function(){el.classList.remove('hl')},2800);
  }
  if(location.hash)setTimeout(jumpHash,80);
  window.addEventListener('hashchange',jumpHash);
})();
'''.replace('__UNIT__', T['unit'])

    home_icon = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M3 10l9-7 9 7v10a1 1 0 0 1-1 1h-5v-7H9v7H4a1 1 0 0 1-1-1z"/></svg>'
    theme_icon = '<svg viewBox="0 0 16 16" width="16" height="16" fill="none" stroke="currentColor" stroke-width="1.5"><path d="M13.5 10.2A6 6 0 0 1 5.8 2.5a6 6 0 1 0 7.7 7.7z"/></svg>'

    favicon = ("<link rel=\"icon\" type=\"image/svg+xml\" href=\"data:image/svg+xml,"
               "<svg xmlns='http://www.w3.org/2000/svg' viewBox='0 0 64 64'>"
               "<defs><linearGradient id='g' x1='0' y1='0' x2='1' y2='1'>"
               "<stop offset='0' stop-color='%231e80ff'/><stop offset='1' stop-color='%2361b5ff'/>"
               "</linearGradient></defs><rect x='2' y='2' width='60' height='60' rx='16' fill='url(%23g)'/>"
               "<text x='32' y='46' text-anchor='middle' font-family='Arial,sans-serif' "
               "font-size='42' font-weight='800' fill='%23fff'>H</text></svg>\">")
    page = ('<!DOCTYPE html><html lang="' + ('en' if is_en else 'zh-CN') + '"><head><meta charset="UTF-8">'
            '<meta name="viewport" content="width=device-width,initial-scale=1">'
            + PREFS_BOOT_JS + favicon +
            '<title>' + html.escape(title) + '</title>'
            '<style>' + css + '</style>'
            # 顶栏收藏按钮：三页共用的同一个组件
            '<link rel="stylesheet" href="/assets/fav-widget.css?v=20261130b">'
            '<script src="/assets/fav-widget.js?v=20261130b"></script>'
            '</head><body>'
            '<header class="topbar"><div class="topbar-inner">'
            '<a class="logo" href="/"><span class="logo-mark">H</span>'
            '<span class="logo-text"><h1>HelloGitHub</h1><span>' + T['site'] + ' · ' + ('Vol.%d' % int(issue) if is_en else '%d 期' % int(issue)) + '</span></span></a>'
            '<div class="doc-title"><b>' + html.escape(title) + '</b><span>' + html.escape(name) + ' · ' + ('%.1f KB' % (byte_size / 1024.0)) + '</span></div>'
            '<div class="topactions">'
            '<a class="home-btn" href="/" title="' + T['home'] + '">' + home_icon + '</a>'
            + fav_wrap_html(T['fav'], T['favSearch']) +
            '<button class="tbtn icon-only" id="themeBtn" onclick="toggleTheme()" title="' + T['theme'] + '">' + theme_icon + '</button>'
            '<a class="tbtn lang-btn" href="' + other_url + '" onclick="try{localStorage.setItem(\'hg-lang\',\'' + other_lang + '\');document.cookie=\'hg-lang=' + other_lang + '; Path=/; Max-Age=31536000; SameSite=Lax\'}catch(e){}" title="' + T['lang'] + '">' + other_label + '</a>'
            '</div></div></header>'
            '<div class="layout">'
            '<article class="md-body" id="mdBody">' + rendered + '</article>'
            '<div class="side">'
            '<aside class="toc" id="toc"><h3><span>' + T['toc'] + '</span><span class="toc-total" id="tocTotal"></span></h3><div id="tocList"></div></aside>'
            '<div class="tip"><h4>' + T['tip'] + '</h4>'
            '<p>' + T['tipFrom'] + ' <a href="' + gh_url + '" target="_blank" rel="noopener">' + T['tipIssue'] + '</a>' + ('.' if is_en else '。') + '</p>'
            '<a class="tip-link" href="https://www.xygalaxy.com/" target="_blank" rel="noopener">'
            '<img class="tip-fav" src="https://www.xygalaxy.com/favicon.ico" alt="' + T['galaxy'] + '">'
            '<span class="tip-name">' + T['galaxy'] + '</span>'
            '<svg class="ext" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round" stroke-linejoin="round"><path d="M6.5 3H3v10h10v-3.5M9.5 2.5H13.5v4M13.5 2.5L7.5 8.5"/></svg></a>'
            '</div></div>'
            '</div>'
            '<button class="to-top" id="toTop" title="' + T['toTop'] + '"><svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8"><path d="M8 13V3M4 7l4-4 4 4"/></svg></button>'
            '<script>' + js + '</script></body></html>')
    return page


class Handler(BaseHTTPRequestHandler):
    server_version = 'HGPro/1.0'

    def _send(self, code, body, content_type, extra=None):
        if isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        extra = dict(extra or {})
        # 只发一个 Cache-Control：extra 里带了就不再叠加默认的 no-cache
        if not any(k.lower() == 'cache-control' for k in extra):
            self.send_header('Cache-Control', 'no-cache')
        for k, v in extra.items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _pref_lang(self, q):
        """显式 ?lang= 优先，其次 Cookie（首页/后台切换时同步写入），最后默认中文。"""
        v = (q.get('lang') or [None])[0]
        if v in ('zh', 'en'):
            return v
        for part in (self.headers.get('Cookie') or '').split(';'):
            k, _, val = part.strip().partition('=')
            if k == 'hg-lang' and val in ('zh', 'en'):
                return val
        return 'zh'

    def _file(self, path, content_type, extra=None, cache='no-cache'):
        if not os.path.exists(path):
            self._send(404, 'Not Found', 'text/plain; charset=utf-8')
            return
        with open(path, 'rb') as f:
            data = f.read()
        self._send(200, data, content_type, dict({'Cache-Control': cache}, **(extra or {})))

    def do_GET(self):
        u = urlparse(self.path)
        path = u.path
        if path in ('/', '/projects.html', '/index.html'):
            self._file(HTML, 'text/html; charset=utf-8')
        elif path in ('/admin', '/admin/'):
            self._file(ADMIN_HTML, 'text/html; charset=utf-8')
        elif path.startswith('/data/icons/'):
            sub = path[len('/data/icons/'):]
            d = ICONS_DIR
            # webp/svg 扁平索引已移入 issues/.index/（icons 根只显示 issues 一个目录）
            for sd in ('webp/', 'svg/'):
                if sub.startswith(sd):
                    d = os.path.join(ICONS_DIR, '.index', sd[:-1])
                    sub = sub[len(sd):]
                    break
            m = ICON_FILE_RE.match(sub)
            if not m:
                self._send(404, 'Not Found', 'text/plain; charset=utf-8')
                return
            fp = os.path.join(d, sub)
            if not os.path.exists(fp):
                self._send(404, 'Not Found', 'text/plain; charset=utf-8')
                return
            self._file(fp, ICON_MIME[m.group(1)], cache='public, max-age=86400')
        elif path == '/data/offline.js':
            self._file(OFFLINE_JS, 'application/javascript; charset=utf-8')
        elif path == '/data/sites.js':
            fp = os.path.join(DATA, 'sites.js')
            if os.path.exists(fp):
                self._file(fp, 'application/javascript; charset=utf-8')
            else:
                self._send(200, 'window.HG_SITES={};', 'application/javascript; charset=utf-8')
        elif path.startswith('/assets/'):
            """三页共用的前端组件（顶栏收藏按钮等）。"""
            ASSET_MIME = {'.css': 'text/css; charset=utf-8',
                          '.js': 'application/javascript; charset=utf-8',
                          '.svg': 'image/svg+xml', '.png': 'image/png',
                          '.webp': 'image/webp', '.ico': 'image/x-icon'}
            rel = path[len('/assets/'):]
            fp = os.path.normpath(os.path.join(ROOT, 'assets', rel))
            if not fp.startswith(os.path.join(ROOT, 'assets') + os.sep):
                self._send(403, 'Forbidden', 'text/plain; charset=utf-8')
                return
            mime = ASSET_MIME.get(os.path.splitext(fp)[1].lower())
            if not mime or not os.path.exists(fp):
                self._send(404, 'Not Found', 'text/plain; charset=utf-8')
                return
            # 组件与页面必须同版本：JS 被强缓存时会把新 HTML 的预渲染骨架再插一份
            self._file(fp, mime, cache='no-cache')
        elif path == '/data/manifest.json':
            self._file(MANIFEST, 'application/json; charset=utf-8')
        elif path == '/api/icon':
            url = (parse_qs(u.query).get('url') or [''])[0]
            ok = False
            try:
                p = urlparse(url)
                ok = p.scheme in ('http', 'https') and bool(p.netloc)
            except Exception:
                ok = False
            fp = get_or_build_icon(url) if ok else None
            if not fp:
                self._send(404, 'Not Found', 'text/plain; charset=utf-8')
                return
            ext = fp.rsplit('.', 1)[-1]
            self._file(fp, ICON_MIME.get(ext, 'application/octet-stream'), cache='public, max-age=86400')
        elif path == '/api/icon_raw':
            """点击图标查看原图：探测可用源后 302 跳转。"""
            url = (parse_qs(u.query).get('url') or [''])[0]
            ok = False
            try:
                p = urlparse(url)
                ok = p.scheme in ('http', 'https') and bool(p.netloc)
            except Exception:
                ok = False
            if not ok:
                self._send(404, 'Not Found', 'text/plain; charset=utf-8')
                return
            self.send_response(302)
            self.send_header('Location', resolve_original(url))
            self.send_header('Content-Length', '0')
            self.send_header('Cache-Control', 'public, max-age=3600')
            self.end_headers()
        elif path == '/md':
            """公开 md 预览页（无需登录）：/md?issue=N&lang=zh|en。首页项目「详情」入口。"""
            q = parse_qs(u.query)
            issue = (q.get('issue') or [''])[0]
            lang = self._pref_lang(q)
            name = 'HelloGitHub%03d.md' % int(issue) if issue.isdigit() else ''
            if not MD_FILE_RE.match(name):
                self._send(404, 'Not Found', 'text/plain; charset=utf-8')
                return
            folder = os.path.join(MD_DIR, 'en') if lang == 'en' else MD_DIR
            fp = os.path.join(folder, name)
            if not os.path.exists(fp):
                self._send(404, 'Not Found', 'text/plain; charset=utf-8')
                return
            try:
                raw = open(fp, encoding='utf-8').read()
            except Exception:
                raw = ''
            if (q.get('dl') or [''])[0] == '1':
                self._file(fp, 'text/markdown; charset=utf-8',
                           extra={'Content-Disposition': 'attachment; filename="%s"' % name})
                return
            page = build_md_page(int(issue), lang, '/md', raw)
            self._send(200, page, 'text/html; charset=utf-8')
        elif path == '/api/stars/page':
            """榜单分页接口（公开）：/api/stars/page?lang=&key=&lo=&hi=&q=&offset=&limit=
            返回 JSON {total, count, offset, html}，html 为服务端渲染好的卡片片段，
            与首屏用的是同一个函数，标记不会分叉。"""
            pq = parse_qs(u.query)
            lang = self._pref_lang(pq)
            key = (pq.get('key') or ['star'])[0]
            if key not in ('star', 'fork'):
                key = 'star'
            lo = (pq.get('lo') or [''])[0][:7]
            hi = (pq.get('hi') or [''])[0][:7]
            term = ((pq.get('q') or [''])[0] or '')[:120]
            try:
                offset = max(0, int((pq.get('offset') or ['0'])[0]))
            except ValueError:
                offset = 0
            try:
                limit = min(100, max(1, int((pq.get('limit') or [str(PAGE_SIZE)])[0])))
            except ValueError:
                limit = PAGE_SIZE
            is_en, T, IC = _stars_ui(lang)
            rows = _stars_filter_sort(_stars_rows(), key, lo, hi, term)
            page = rows[offset:offset + limit]
            payload = {
                'total': len(rows),
                'count': len(page),
                'offset': offset,
                'html': _stars_cards_html(page, is_en, T, IC, offset + 1),
            }
            self._send(200, json.dumps(payload, ensure_ascii=False),
                       'application/json; charset=utf-8',
                       {'Cache-Control': 'no-store'})
        elif path == '/stars':
            """公开的排行榜页（无需登录）：/stars?lang=zh|en。"""
            q = parse_qs(u.query)
            lang = self._pref_lang(q)
            self._send(200, build_stars_page(lang), 'text/html; charset=utf-8')
        elif path == '/admin/api/download':
            """下载指定期 md（管理界面用，需登录）。参数 issue=N&lang=zh|en。"""
            if not is_admin(self):
                self._send(401, json.dumps({'ok': False}), 'application/json; charset=utf-8')
                return
            q = parse_qs(u.query)
            issue = (q.get('issue') or [''])[0]
            lang = self._pref_lang(q)
            name = 'HelloGitHub%03d.md' % int(issue) if issue.isdigit() else ''
            if not MD_FILE_RE.match(name):
                self._send(404, 'Not Found', 'text/plain; charset=utf-8')
                return
            folder = os.path.join(MD_DIR, 'en') if lang == 'en' else MD_DIR
            fp = os.path.join(folder, name)
            if not os.path.exists(fp):
                self._send(404, 'Not Found', 'text/plain; charset=utf-8')
                return
            # 返回带样式的 HTML 预览页（UTF-8，浏览器内联渲染 markdown 源码）
            try:
                raw = open(fp, encoding='utf-8').read()
            except Exception:
                raw = ''
            page = build_md_page(int(issue), lang, '/admin/api/download', raw)
            dl = (q.get('dl') or [''])[0]
            if dl == '1':
                self._file(fp, 'text/markdown; charset=utf-8',
                           extra={'Content-Disposition': 'attachment; filename="%s"' % name})
            else:
                self._send(200, page, 'text/html; charset=utf-8')
        elif path == '/api/status':
            self._send(200, json.dumps(cache_status(), ensure_ascii=False),
                       'application/json; charset=utf-8')
        elif path == '/admin/api/status':
            if not is_admin(self):
                self._send(401, json.dumps({'ok': False, 'authMode': 'password'}),
                           'application/json; charset=utf-8')
                return
            st = cache_status()
            st['ok'] = True
            st['authMode'] = 'password'
            st['stats'] = dict(_stats_state)
            st['sites'] = dict(_sites_state)
            st['trending'] = dict(_trending_state)
            st['insights'] = content_insights()
            # 从 stats.log 末尾解析抓取进度，让界面显示真实进度而非只显示"运行中"
            try:
                if os.path.exists(STATS_LOG):
                    with open(STATS_LOG, 'rb') as f:
                        f.seek(max(0, os.path.getsize(STATS_LOG) - 4096))
                        tail = f.read().decode('utf-8', errors='replace')
                    m = None
                    for line in reversed(tail.splitlines()):
                        m = re.search(r'进度\s*(\d+)/(\d+)', line)
                        if m:
                            break
                    if m:
                        st['stats']['done'] = int(m.group(1))
                        st['stats']['total'] = int(m.group(2))
            except Exception:
                pass
            # 当前任务焦点（供数据管理表格显示对应期的同步进度）
            with _procs_guard:
                focus = dict(_task_focus)
            if st['running'] or st['stats']['running'] or st.get('sites', {}).get('running'):
                # 图标进度：从 sync.log 尾部解析 "图标 N/M"
                try:
                    if os.path.exists(SYNC_LOG):
                        with open(SYNC_LOG, 'rb') as f:
                            f.seek(max(0, os.path.getsize(SYNC_LOG) - 8192))
                            tail = f.read().decode('utf-8', errors='replace')
                        m = None
                        for line in reversed(tail.splitlines()):
                            m = re.search(r'图标\s*(\d+)/(\d+)', line)
                            if m:
                                break
                        if m:
                            focus['done'], focus['total'] = int(m.group(1)), int(m.group(2))
                except Exception:
                    pass
                # Star 进度用已解析的 stats.done/total（若 phase 为 Star/Forks）
                if 'Star' in str(focus.get('phase', '')) and st['stats'].get('done'):
                    focus['done'], focus['total'] = st['stats']['done'], st['stats']['total']
                # 官网进度：sites.log 尾部解析 "[i/n] repo -> ..."
                if '官网' in str(focus.get('phase', '')):
                    try:
                        if os.path.exists(SITES_LOG):
                            with open(SITES_LOG, 'rb') as f:
                                f.seek(max(0, os.path.getsize(SITES_LOG) - 4096))
                            tail = f.read().decode('utf-8', errors='replace')
                        m = None
                        for line in reversed(tail.splitlines()):
                            mm = re.search(r'\[(\d+)/(\d+)\]', line)
                            if mm:
                                m = mm
                                break
                        if m:
                            focus['done'], focus['total'] = int(m.group(1)), int(m.group(2))
                    except Exception:
                        pass
            else:
                focus = {'kind': '', 'issues': [], 'phase': '', 'done': 0, 'total': 0}
            st['focus'] = focus
            st['sched'] = {'nextMd': _sched_state['nextMd'], 'nextStats': _sched_state['nextStats'],
                           'nextSites': _sched_state['nextSites'], 'nextTrending': _sched_state['nextTrending']}
            self._send(200, json.dumps(st, ensure_ascii=False), 'application/json; charset=utf-8')
        elif path == '/admin/api/issues':
            if not is_admin(self):
                self._send(401, json.dumps({'ok': False}), 'application/json; charset=utf-8')
                return
            detail = (parse_qs(u.query).get('detail') or [''])[0]
            cmd = [PY, os.path.join(ROOT, 'scripts', 'issue_stats.py')]
            if detail:
                cmd += ['--detail', detail]
            try:
                r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                                   timeout=30, env=_child_env())
                data = json.loads(r.stdout)
            except Exception as e:
                data = {'ok': False, 'issues': [], 'error': str(e)}
            self._send(200, json.dumps(data, ensure_ascii=False), 'application/json; charset=utf-8')
        elif path == '/admin/api/files':
            if not is_admin(self):
                self._send(401, json.dumps({'ok': False}), 'application/json; charset=utf-8')
                return
            cmd = [PY, os.path.join(ROOT, 'scripts', 'data_inventory.py')]
            try:
                r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                                   timeout=60, env=_child_env())
                data = json.loads(r.stdout)
            except Exception as e:
                data = {'ok': False, 'error': str(e), 'md': [], 'icons': [], 'stats': {}}
            self._send(200, json.dumps(data, ensure_ascii=False), 'application/json; charset=utf-8')
        elif path == '/admin/api/config':
            if not is_admin(self):
                self._send(401, json.dumps({'ok': False}), 'application/json; charset=utf-8')
                return
            self._send(200, json.dumps({'ok': True, 'config': load_admin_cfg()}, ensure_ascii=False),
                       'application/json; charset=utf-8')
        elif path == '/admin/api/logs':
            if not is_admin(self):
                self._send(401, json.dumps({'ok': False}), 'application/json; charset=utf-8')
                return
            name = (parse_qs(u.query).get('name') or ['sync'])[0]
            n = min(1000, max(1, int((parse_qs(u.query).get('n') or ['200'])[0] or 200)))
            fp = {'sync': SYNC_LOG, 'stats': STATS_LOG, 'sites': SITES_LOG, 'trending': TRENDING_LOG}.get(name, SYNC_LOG)
            lines = []
            if os.path.exists(fp):
                try:
                    with open(fp, 'rb') as f:
                        raw = f.read()[-256 * 1024:]   # 只读尾部 256KB，避免日志过大拖慢
                    text = decode_log(raw)
                    lines = text.splitlines()[-n:]
                except Exception as e:
                    lines = ['读取日志失败: %r' % e]
            self._send(200, json.dumps({'ok': True, 'name': name, 'lines': lines}, ensure_ascii=False),
                       'application/json; charset=utf-8')
        elif path == '/api/refresh':
            q = parse_qs(u.query)
            token = (q.get('token') or [''])[0]
            # 有 SYNC_TOKEN 时必须带令牌；没有则只允许本机调用
            authorized = (SYNC_TOKEN and token == SYNC_TOKEN) or (
                not SYNC_TOKEN and self.client_address[0] in ('127.0.0.1', '::1'))
            if not authorized:
                self._send(403, 'Forbidden', 'text/plain; charset=utf-8')
                return
            started, msg = run_sync(force=(q.get('force') or ['0'])[0] == '1')
            self._send(200, json.dumps({'started': started, 'msg': msg}, ensure_ascii=False),
                       'application/json; charset=utf-8')
        else:
            self._send(404, 'Not Found', 'text/plain; charset=utf-8')

    def _json_body(self):
        try:
            n = int(self.headers.get('Content-Length') or 0)
            if n <= 0 or n > 64 * 1024:
                return {}
            return json.loads(self.rfile.read(n).decode('utf-8'))
        except Exception:
            return {}

    def do_POST(self):
        u = urlparse(self.path)
        path = u.path
        body = self._json_body()
        if path == '/admin/login':
            if body.get('token') == ADMIN_TOKEN:
                extra = {'Set-Cookie': '%s=%s; Path=/; HttpOnly; SameSite=Lax; Max-Age=604800'
                         % (ADMIN_COOKIE, new_admin_session())}
                self._send(200, json.dumps({'ok': True}), 'application/json; charset=utf-8', extra)
            else:
                self._send(401, json.dumps({'ok': False, 'msg': '令牌错误'}),
                           'application/json; charset=utf-8')
        elif path == '/admin/logout':
            for part in (self.headers.get('Cookie') or '').split(';'):
                k, _, v = part.strip().partition('=')
                if k == ADMIN_COOKIE:
                    ADMIN_SESSIONS.discard(v)
            extra = {'Set-Cookie': '%s=; Path=/; Max-Age=0' % ADMIN_COOKIE}
            self._send(200, json.dumps({'ok': True}), 'application/json; charset=utf-8', extra)
        elif path == '/admin/api/config':
            if not is_admin(self):
                self._send(401, json.dumps({'ok': False, 'msg': '未登录'}), 'application/json; charset=utf-8')
                return
            cfg = load_admin_cfg()
            for k in ('mdEnabled', 'statsEnabled', 'sitesEnabled', 'trendingEnabled'):
                if k in body:
                    cfg[k] = bool(body[k])
            bad = []
            for k in ('mdCron', 'statsCron', 'sitesCron', 'trendingCron'):
                if k not in body:
                    continue
                expr = ' '.join(str(body[k]).split())
                if not cron_syntax_ok(expr):
                    bad.append('%s 需为 5 段（分 时 日 月 周）且取值合法' % k)
                elif not cron_next(expr, time.time()):
                    bad.append('%s 在未来一年内不会触发' % k)
                else:
                    cfg[k] = expr
            if bad:
                # 明确拒绝，避免前端以为保存成功、重启后又变回默认值
                self._send(400, json.dumps({'ok': False, 'msg': '；'.join(bad),
                                            'config': load_admin_cfg()}, ensure_ascii=False),
                           'application/json; charset=utf-8')
                return
            save_admin_cfg(cfg)
            log('管理界面更新调度配置: %s' % json.dumps(cfg, ensure_ascii=False))
            self._send(200, json.dumps({'ok': True, 'config': cfg}, ensure_ascii=False),
                       'application/json; charset=utf-8')
        elif path == '/admin/api/stop':
            if not is_admin(self):
                self._send(401, json.dumps({'ok': False, 'msg': '未登录'}), 'application/json; charset=utf-8')
                return
            kind = str(body.get('kind') or '')
            if kind not in ('sync', 'stats', 'sites', 'trending'):
                self._send(400, json.dumps({'ok': False, 'msg': '未知任务类型'}),
                           'application/json; charset=utf-8')
                return
            ok, msg = stop_process(kind)
            self._send(200, json.dumps({'ok': ok, 'msg': msg}, ensure_ascii=False),
                       'application/json; charset=utf-8')
        elif path == '/admin/api/delete':
            if not is_admin(self):
                self._send(401, json.dumps({'ok': False, 'msg': '未登录'}), 'application/json; charset=utf-8')
                return
            op = str(body.get('op') or '').strip()
            kind = op.split(':', 1)[0]
            if kind not in ('md', 'icons', 'stars', 'sites', 'all'):
                self._send(400, json.dumps({'ok': False, 'msg': '未知删除类型'}),
                           'application/json; charset=utf-8')
                return
            cmd = [PY, os.path.join(ROOT, 'scripts', 'data_inventory.py'), '--delete', op]
            try:
                r = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                                   timeout=90, env=_child_env())
                data = json.loads(r.stdout)
                log('管理界面删除数据: ' + op + ' → ' + str(data.get('result', {}))[:120])
            except Exception as e:
                data = {'ok': False, 'error': str(e)}
            self._send(200, json.dumps(data, ensure_ascii=False), 'application/json; charset=utf-8')
        elif path == '/admin/api/run':
            if not is_admin(self):
                self._send(401, json.dumps({'ok': False, 'msg': '未登录'}), 'application/json; charset=utf-8')
                return
            task = body.get('task')
            if task == 'md':
                started, msg = run_sync(args=['--if-stale', '1'])
            elif task == 'mdforce':
                started, msg = run_sync(force=True)
            elif task == 'stats':
                started, msg = run_stats()
            elif task == 'stats-issues':
                spec = str(body.get('issues') or '').strip()
                if not re.match(r'^[\d,\-]+$', spec):
                    self._send(400, json.dumps({'ok': False, 'msg': '期数格式无效'}),
                               'application/json; charset=utf-8')
                    return
                _ok, _msg = run_stats(args=['--issues', spec])
                started, msg = _ok, (_msg if not _ok else '第 %s 期 Star/Forks 抓取已启动' % spec)
            elif task == 'sites':
                spec = str(body.get('issues') or '').strip()
                if spec and not re.match(r'^[\d,\-]+$', spec):
                    self._send(400, json.dumps({'ok': False, 'msg': '期数格式无效'}),
                               'application/json; charset=utf-8')
                    return
                started, msg = run_sites(['--issues', spec] if spec else [])
            elif task == 'trending':
                started, msg = run_trending()
            elif task == 'sync-issue':
                spec = str(body.get('issues') or '').strip()
                if not re.match(r'^[\d,\-]+$', spec):
                    self._send(400, json.dumps({'ok': False, 'msg': '期数格式无效'}),
                               'application/json; charset=utf-8')
                    return
                started, msg = run_issue_all(spec)
            elif task in ('icons-all', 'icons-recent', 'issue'):
                # 图标抓取类任务：复用 fetch_offline（--icon-issues 控制期数范围）
                if task == 'icons-all':
                    args = ['--icon-issues', '0', '--icons-only']
                    label = '全量图标抓取'
                elif task == 'icons-recent':
                    args = ['--icon-issues', '1', '--icons-only']
                    label = '最新一期图标抓取'
                else:
                    spec = str(body.get('issues') or '1').strip()
                    if not re.match(r'^[\d,\-]+$', spec):
                        self._send(400, json.dumps({'ok': False, 'msg': '期数格式无效'}),
                                   'application/json; charset=utf-8')
                        return
                    args = ['--icons-only', '--issue-list', spec]
                    label = '第 %s 期图标抓取' % spec
                _ok, _msg = run_sync(args=args)
                started, msg = _ok, (_msg if not _ok else label + '已启动')
            else:
                self._send(400, json.dumps({'ok': False, 'msg': '未知任务'}), 'application/json; charset=utf-8')
                return
            self._send(200, json.dumps({'ok': started, 'msg': msg}, ensure_ascii=False),
                       'application/json; charset=utf-8')
        else:
            self._send(404, 'Not Found', 'text/plain; charset=utf-8')

    def log_message(self, fmt, *a):
        # 只记录非静态资源请求，避免 access log 刷屏
        req = str(a[0]) if a else ''
        if '/data/' not in req and '/api/icon' not in req and '/admin/api/status' not in req:
            super().log_message(fmt, *a)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--host', default='0.0.0.0')
    ap.add_argument('--port', type=int, default=8080)
    ap.add_argument('--no-autosync', action='store_true', help='启动时不自动同步缓存')
    ap.add_argument('--no-scheduler', action='store_true',
                    help='关闭内置调度器（改用外部 crontab 时使用，见 scripts/crontab.example）')
    args = ap.parse_args()

    if not os.path.exists(HTML):
        raise SystemExit('找不到 ' + HTML)

    st = cache_status()
    refresh_html_stats_from_json()   # 卷内快照回填镜像内旧页面，首页/排行榜数据一致
    log('服务启动 %s:%d | 缓存状态: %s' % (args.host, args.port,
        '已存在 %sKB (%sh前)' % (st.get('offlineKB'), st.get('offlineAgeHours'))
        if st['hasOffline'] else '不存在，页面首次走在线 GitHub'))
    log('管理界面: /admin | 认证: 密码%s | 调度器: %s'
        % ('（环境变量已覆盖）' if os.environ.get('ADMIN_TOKEN') else '随机强密码，见 data/admin_token.txt',
           '关闭' if args.no_scheduler else '开启（时间可在管理界面调整）'))

    # 内置调度器：接管 crontab 的 md 同步与 Star/Forks 抓取
    if not args.no_scheduler:
        start_scheduler()

    # 首次部署无缓存 → 后台立即抓；缓存过旧(>6h)也后台刷新
    if not args.no_autosync:
        if not st['hasOffline'] or st.get('offlineAgeHours', 0) > 6:
            run_sync(args=['--if-stale', '6'])

    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    # 后台补齐期目录归档（按需生成的图标早期没写期目录，避免与统计数字不一致）
    threading.Thread(target=repair_icon_archive, daemon=True).start()
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        log('服务停止')
    finally:
        srv.server_close()


if __name__ == '__main__':
    main()
