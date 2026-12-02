#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 HelloGitHub 仓库的月刊 Markdown 增量同步到 data/md/，并生成 data/offline.js，
供 projects.html 直接 script 引入、零网络秒开使用。

真实图标缓存:
    默认只抓取**最新一期**月刊项目的首图(--icon-issues 1，0=全部)，下载后压缩为
    256x256 WebP(q78) 存入 data/icons/，文件名为 URL md5 前 12 位 hex；卡片显示 86px，
    高分屏缩放下仍清晰。多源抓取(raw → gcore/cdn/testingcf jsdelivr 镜像)，GIF 取第一帧。
    已存在文件直接跳过(幂等、可断点续传)。下载失败的 URL 自动生成 SVG identicon 兜底
    (官方站风格：圆角像素块+间隙+舒适色板，同一 URL 恒定)。
    server.py 的 /api/icon 对遗漏 URL 按需缓存(下载压缩或 identicon 兜底)。
    依赖 Pillow 做压缩(GIF 首帧/尺寸压缩)；无 Pillow 时全部走 identicon。

目录结构:
    data/
      manifest.json             元数据(文件清单/sha/生成时间/icons 映射)，用于增量判断
      md/HelloGitHubNNN.md      中文月刊(01..128)
      md/en/HelloGitHubNNN.md   英文月刊
      icons/<期号>/webp|svg/<hash12>.ext  按期存储的图标（正本）
      icons/.index/webp|svg/              隐藏扁平索引（硬链接，供按 hash 查找）
      offline.js                window.HG_OFFLINE={md:{...}}，供浏览器直接 script 引入
      sync.log                  同步日志

用法:
    python3 scripts/fetch_offline.py                  # 刷新文件树 + 只下新增/变化的 md + 抓最新一期图标 + 重建 offline.js
    python3 scripts/fetch_offline.py --if-stale 5     # 距上次同步不足 5 小时则跳过(定时任务幂等)
    python3 scripts/fetch_offline.py --force          # 忽略本地 sha，强制重抓全部 md 与图标
    python3 scripts/fetch_offline.py --offline        # 断网：用本地已有 md + 缓存文件树重建 offline.js
    python3 scripts/fetch_offline.py --max-icons 50   # 只处理前 50 个图标(测试用)

增量策略:
    - 每次运行都刷新 GitHub 文件树(发现新一期)，失败时回退到 .tree.json 缓存。
    - 对比 manifest.json 里每个文件的 sha：sha 未变且本地文件存在则跳过，
      新增或内容变化的才重新下载。
    - offline.js 采用临时文件 + 原子替换，避免服务端同步一半时被浏览器读到。
"""
import argparse
import hashlib
import json
import os
import re
import subprocess
import time
import urllib.parse
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, 'data')
MD_DIR = os.path.join(DATA, 'md')
EN_DIR = os.path.join(MD_DIR, 'en')
ICON_DIR = os.path.join(DATA, 'icons')                # 图标根目录（直接按期分目录：icons/<期号>/）
ISSUES_DIR = ICON_DIR                                  # 期目录直接放根下：icons/<期号>/webp|svg/<hash>.ext
_INDEX_DIR = os.path.join(ICON_DIR, '.index')         # 隐藏扁平索引（硬链接，供按 hash 查找）
ICON_WEBP_DIR = os.path.join(_INDEX_DIR, 'webp')      # 隐藏索引 webp
ICON_SVG_DIR = os.path.join(_INDEX_DIR, 'svg')        # 隐藏索引 svg
MANIFEST = os.path.join(DATA, 'manifest.json')
OFFLINE_JS = os.path.join(DATA, 'offline.js')
TREE_CACHE = os.path.join(HERE, '.tree.json')

OWNER, REPO, BRANCH = '521xueweihan', 'HelloGitHub', 'master'
RE_MD = re.compile(r'^content/(en/)?HelloGitHub(\d+)\.md$')

# 图标参数：真实图标压缩缓存(256x256 WebP q78，高分屏(150%缩放)下 86px 卡片仍清晰) + 失败 URL 的 identicon 兜底
ICON_SIZE, ICON_QUALITY = 256, 78
ICON_WORKERS = int(os.environ.get('ICON_WORKERS', '32'))   # 图标下载并发数，可用环境变量覆盖
# identicon 兜底色板(色相)：与官方站兜底风格一致的舒适色系，按哈希选取
ICON_HUES = (174, 205, 140, 45, 18, 330, 268, 96)
# 与 projects.html 一致的解析规则：提取每个项目条目的首图 URL
RE_ITEM_MD = re.compile(r'^(\d+)、\[([^\]]+)\]\(([^)]+)\)：(.*)$')
RE_IMG_MD = re.compile(r'<img\s+src=[\'"]([^\'"]+)[\'"]', re.I)
RE_ICON_FILE = re.compile(r'^[0-9a-f]{12}\.(webp|svg)$')   # 兼容旧扁平目录清理
IMG_URL_RE = re.compile(r'\.(png|jpe?g|gif|webp|svg|bmp|ico)(?:[?#]|$)', re.I)
IMG_HOSTS = ('avatars.githubusercontent.com', 'raw.githubusercontent.com', 'jsdelivr.net')


def unwrap_target(u):
    """解开 hellogithub.com 的 target= 跳转，返回真实项目地址。"""
    u = u or ''
    if 'target=' in u:
        try:
            return urllib.parse.parse_qs(urllib.parse.urlparse(u).query).get('target', [u])[0]
        except Exception:
            m = re.search(r'[?&]target=([^&]+)', u)
            if m:
                return urllib.parse.unquote(m.group(1))
    return u


def looks_like_image_url(u):
    low = (u or '').lower()
    return bool(IMG_URL_RE.search(low) or any(h in low for h in IMG_HOSTS))
RE_RAW_URL = re.compile(r'^https?://raw\.githubusercontent\.com/([^/]+)/([^/]+)/([^/]+)/(.+)$')
RE_AVATAR = re.compile(r'^(https?://avatars\.githubusercontent\.com/u/\d+)\?(.*)$')
# github.com 的功能页不是用户/组织，不能拿来取头像
GH_RESERVED_HOME = {'features', 'topics', 'explore', 'marketplace', 'sponsors', 'settings', 'about',
                    'pricing', 'login', 'join', 'orgs', 'collections', 'trending', 'events', 'apps',
                    'codespaces', 'enterprise', 'security', 'readme', 'site', 'contact', 'search',
                    'notifications', 'new', 'pulls', 'issues', 'dashboard'}


def has_pillow():
    try:
        import PIL  # noqa: F401
        return True
    except ImportError:
        return False


HAS_PIL = has_pillow()

RAW_SRCS = [
    'https://gcore.jsdelivr.net/gh/{o}/{r}@{b}/{p}',
    'https://cdn.jsdelivr.net/gh/{o}/{r}@{b}/{p}',
    'https://testingcf.jsdelivr.net/gh/{o}/{r}@{b}/{p}',
    'https://raw.githubusercontent.com/{o}/{r}/{b}/{p}',
]
TREE_API = 'https://api.github.com/repos/{o}/{r}/git/trees/{b}?recursive=1'


def log(*a):
    print(time.strftime('[%Y-%m-%d %H:%M:%S]'), *a, flush=True)


def curl(url, out, max_time=30):
    """curl 抓到文件，返回 (是否成功, HTTP码)。"""
    try:
        r = subprocess.run(['curl', '-s', '-L', '-o', out, '-m', str(max_time),
                            '-w', '%{http_code}', url], capture_output=True, text=True)
        code = (r.stdout or '').strip()
        return (r.returncode == 0 and code.startswith('2'), code)
    except Exception:
        return (False, 'ERR')


def fetch_text(urls, max_time=30):
    """多源抓取文本，返回 (文本, 成功url)。"""
    tmp = os.path.join(HERE, '.fetch.tmp')
    for u in urls:
        ok, code = curl(u, tmp, max_time)
        if ok:
            try:
                with open(tmp, encoding='utf-8', errors='replace') as f:
                    return f.read(), u
            except Exception:
                pass
    return None, None


def get_tree(refresh=True):
    """获取文件树。默认联网刷新(发现新期数)；失败回退缓存。"""
    if not refresh and os.path.exists(TREE_CACHE):
        try:
            with open(TREE_CACHE, encoding='utf-8') as f:
                return json.load(f)
        except Exception:
            pass
    if refresh:
        txt, _ = fetch_text([TREE_API.format(o=OWNER, r=REPO, b=BRANCH)], 40)
        if txt:
            try:
                j = json.loads(txt)
                with open(TREE_CACHE, 'w', encoding='utf-8') as f:
                    json.dump(j, f, ensure_ascii=False)
                return j
            except Exception:
                pass
        log('警告：刷新文件树失败，回退本地缓存')
    if os.path.exists(TREE_CACHE):
        with open(TREE_CACHE, encoding='utf-8') as f:
            return json.load(f)
    raise RuntimeError('无法获取 GitHub 文件树，且无本地缓存')


def md_urls(refresh=True):
    j = get_tree(refresh)
    items = []
    for f in j.get('tree', []):
        m = RE_MD.match(f['path'])
        if not m:
            continue
        en, num = bool(m.group(1)), int(m.group(2))
        items.append({'num': num, 'en': en, 'path': f['path'], 'sha': f['sha']})
    items.sort(key=lambda x: (x['num'], x['en']))
    return j.get('sha', ''), items


def local_md_path(it):
    name = 'HelloGitHub%03d.md' % it['num']
    return os.path.join(EN_DIR if it['en'] else MD_DIR, name)


def prior_manifest():
    """读取上次 manifest 全量内容，用于增量判断。"""
    if not os.path.exists(MANIFEST):
        return {}
    try:
        with open(MANIFEST, encoding='utf-8') as f:
            return json.load(f)
    except Exception:
        return {}


def prior_shas():
    """读取上次 manifest 里的 path->sha，用于增量判断。"""
    return {x['path']: x.get('sha', '')
            for x in prior_manifest().get('files', [])}


def collect_images(items, max_issues=0, issue_nums=None, url_issues=None):
    """从中文月刊 md 提取每个项目的图标键（与前端解析规则一致）。

    有配图 → 首图 URL；无配图 → 项目主页地址（后续生成 identicon，访问时再升级为 owner 头像）。
    max_issues: 只解析最近 N 期(按期号取最大)；0 表示全部期数。
    issue_nums: 显式指定的期号集合，优先于 max_issues。
    url_issues: 可选 dict，回填 {url: 期号} 用于按期归档。"""
    zh_nums = sorted({it['num'] for it in items if not it['en']}, reverse=True)
    keep = set(issue_nums) if issue_nums else (set(zh_nums) if max_issues <= 0 else set(zh_nums[:max_issues]))
    urls, seen = [], set()

    def _add(u, num):
        if u and u not in seen:
            seen.add(u)
            urls.append(u)
        if u and url_issues is not None and u not in url_issues:
            url_issues[u] = num

    for it in items:
        if it['en'] or it['num'] not in keep:
            continue
        p = local_md_path(it)
        if not os.path.exists(p):
            continue
        try:
            with open(p, encoding='utf-8', errors='replace') as f:
                lines = f.read().splitlines()
        except Exception:
            continue
        for i, ln in enumerate(lines):
            m_item = RE_ITEM_MD.match(ln)
            if not m_item:
                continue
            item_url = unwrap_target(m_item.group(3).strip())
            hit = False
            for j in range(i + 1, min(i + 6, len(lines))):
                n = lines[j]
                if RE_ITEM_MD.match(n) or n.lstrip().startswith('### '):
                    break
                im = RE_IMG_MD.search(n)
                if im:
                    _add(im.group(1), it['num'])
                    hit = True
                    break
            if not hit and item_url.startswith('http'):
                _add(item_url, it['num'])   # 无配图：用项目主页地址兜底
    return urls


def icon_base(u):
    """图标文件名主体：URL 的 md5 前 12 位 hex。"""
    return hashlib.md5(u.encode('utf-8')).hexdigest()[:12]


def _issue_icon_files(num):
    """列出某一期缓存目录里已归档的图标文件名集合（webp / svg 均算）。"""
    out = set()
    for sub in ('webp', 'svg'):
        d = os.path.join(ISSUES_DIR, str(num), sub)
        try:
            for f in os.listdir(d):
                if RE_ICON_FILE.match(f):
                    out.add(f)
        except OSError:
            continue
    return out


def find_incomplete_issues(items):
    """找出图标不全的期号集合：该期任一项目的图标在本地缓存里既无 webp 也无 svg 才算缺。

    按期目录（icons/<期号>/）判断，与「数据管理」里按期展示的图标数量口径一致。"""
    url_issues = {}
    collect_images(items, 0, None, url_issues)   # 全部期数，回填 {url: 期号}
    by_issue = {}
    for u, num in url_issues.items():
        by_issue.setdefault(num, []).append(u)
    missing = set()
    for num, us in by_issue.items():
        have = _issue_icon_files(num)
        for u in us:
            base = icon_base(u)
            if (base + '.webp') not in have and (base + '.svg') not in have:
                missing.add(num)
                break
    return missing


def icon_sources(u):
    """同一图片的多源候选：GitHub 头像请求 64px 小图；raw 链接补 img5/main 变体与 jsdelivr 系镜像。

    官方新期数图片已迁移到 521xueweihan/img5@main，md 仍引用旧的 img@master 路径(新文件 404)，
    故对 img/master 的 URL 额外尝试 img5/main 变体。
    无配图项目传的是项目主页 URL，此时改取 owner 头像，避免只能用 identicon。"""
    urls = []
    if u.startswith('//'):
        u = 'https:' + u
    m = RE_AVATAR.match(u)
    if m:
        q = m.group(2)
        if re.search(r'(?:^|&)s=', q):
            q = re.sub(r'(^|&)s=\d+', r'\1s=64', q, count=1)
        else:
            q = (q + '&' if q else '') + 's=64'
        urls.append(m.group(1) + '?' + q)
    rm = RE_RAW_URL.match(u)
    if rm:
        o, r_, b, p = rm.groups()
        variants = [(o, r_, b)]
        if (o, r_, b) == ('521xueweihan', 'img', 'master'):
            variants.append((o, 'img5', 'main'))   # 新期数图片迁移到 img5/main
        # jsdelivr 系镜像排最前（国内直连 raw.githubusercontent.com 极慢，先耗超时再兜底会拖垮全量抓取），
        # raw.githubusercontent.com 只作最后兜底；最后才试原始 URL 本身(可能带镜像没有的查询参数)
        for vo, vr, vb in variants:
            for host in ('gcore.jsdelivr.net', 'testingcf.jsdelivr.net'):
                mu = 'https://%s/gh/%s/%s@%s/%s' % (host, vo, vr, vb, p)
                if mu not in urls:
                    urls.append(mu)
        for vo, vr, vb in variants:
            raw_u = 'https://raw.githubusercontent.com/%s/%s/%s/%s' % (vo, vr, vb, p)
            if raw_u not in urls:
                urls.append(raw_u)
        if u not in urls:
            urls.append(u)
    elif u not in urls:
        urls.append(u)   # 非仓库图片(如头像、第三方 CDN)：只能直接抓
    return urls


def _silent_remove(p):
    try:
        os.remove(p)
    except Exception:
        pass


def to_webp(src, dst):
    """用 Pillow 压成 256x256 WebP q78；GIF 只取第一帧(图标无需动画)。"""
    from PIL import Image
    with Image.open(src) as im:
        if getattr(im, 'is_animated', False):
            im.seek(0)
        im = im.convert('RGBA')
        im.thumbnail((ICON_SIZE, ICON_SIZE), Image.LANCZOS)
        im.save(dst, 'WEBP', quality=ICON_QUALITY)
    return True


def link_to_issue(src, issue, ext):
    """把扁平索引里的图标硬链接到 issues/<期号>/，按期归档且不额外占空间。"""
    if not issue:
        return
    try:
        d = os.path.join(ISSUES_DIR, str(int(issue)), ext)
        os.makedirs(d, exist_ok=True)
        dst = os.path.join(d, os.path.basename(src))
        if os.path.exists(dst):
            return
        try:
            os.link(src, dst)          # 硬链接：同一 inode，零额外空间
        except OSError:
            import shutil
            shutil.copyfile(src, dst)  # 跨盘/不支持时退化为复制
    except Exception:
        pass


def make_icon(u, force, issue=None):
    """下载真实图标并压缩为 256x256 WebP，返回文件名；失败返回 None(由调用方兜底)。

    正本存扁平索引供 /api/icon 按 hash 查找；同时硬链接到 issues/<期号>/ 归档。"""
    if not HAS_PIL:
        return None
    base = icon_base(u)
    name = base + '.webp'
    out = os.path.join(ICON_WEBP_DIR, name)
    if not force and os.path.exists(out) and os.path.getsize(out) > 80:
        link_to_issue(out, issue, 'webp')
        return name
    tmp = out + '.tmp'
    ok = False
    for d in icon_sources(u):
        good, _ = curl(d, tmp, 90)   # 大 GIF 可能数 MB，放宽超时(16 并发不影响整体)
        if good and os.path.exists(tmp) and os.path.getsize(tmp) > 50:
            ok = True
            break
    if not ok:
        _silent_remove(tmp)
        if os.path.exists(out) and os.path.getsize(out) <= 80:
            _silent_remove(out)   # 清理历史遗留的空/损坏文件，下次同步自动重试
        return None
    try:
        to_webp(tmp, out)
    except Exception:
        _silent_remove(tmp)
        _silent_remove(out + '.tmp')
        return None
    _silent_remove(tmp)
    link_to_issue(out, issue, 'webp')
    return name


def gen_icon_svg(u):
    """identicon 兜底(官方站风格)：URL 哈希确定性生成 128x128 SVG——
    圆角像素块 + 间隙 + 浅色底，色板取自 ICON_HUES，同一 URL 恒定。"""
    import colorsys
    d = hashlib.md5(u.encode('utf-8')).digest()
    hue = ICON_HUES[d[0] % len(ICON_HUES)]

    def rgb(l):
        return '#%02x%02x%02x' % tuple(round(c * 255) for c in colorsys.hls_to_rgb(hue, l, 0.42))

    size, pad, grid, gap = 128, 14, 5, 3
    cell = (size - 2 * pad - (grid - 1) * gap) / grid
    bits = int.from_bytes(d[1:16], 'big')
    rects = []
    for col in range(3):
        for row in range(grid):
            if (bits >> (col * grid + row)) & 1:
                for c in {col, grid - 1 - col}:
                    x = pad + c * (cell + gap)
                    y = pad + row * (cell + gap)
                    rects.append('<rect x="%.1f" y="%.1f" width="%.1f" height="%.1f" rx="%.1f"/>'
                                 % (x, y, cell, cell, cell * 0.18))
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 %d %d">'
            '<rect width="%d" height="%d" rx="%d" fill="%s"/><g fill="%s">%s</g></svg>'
            % (size, size, size, size, size * 0.16, rgb(0.93), rgb(0.48), ''.join(rects)))


def write_icon(u, issue=None):
    """生成本地 identicon 兜底图标(幂等)，返回文件名；异常返回 None。"""
    name = icon_base(u) + '.svg'
    out = os.path.join(ICON_SVG_DIR, name)
    try:
        if not (os.path.exists(out) and os.path.getsize(out) > 50):
            with open(out, 'w', encoding='utf-8') as f:
                f.write(gen_icon_svg(u))
        link_to_issue(out, issue, 'svg')
        return name
    except Exception:
        return None


def build_icons(urls, force, max_icons=0, url_issues=None):
    """全量抓取真实图标并压缩；失败 URL 自动生成 identicon 兜底。返回 {url: 文件名}。

    url_issues: {url: 期号}，抓取时把图标硬链接归档到 issues/<期号>/。"""
    os.makedirs(ICON_WEBP_DIR, exist_ok=True)
    os.makedirs(ICON_SVG_DIR, exist_ok=True)
    if max_icons > 0:
        urls = urls[:max_icons]
    icons = {}
    if not urls:
        return icons
    url_issues = url_issues or {}
    total_all = len(urls)          # 进度分母：图片 + 无配图项目的 identicon
    # 无配图项目传的是项目主页地址：直接本地生成 identicon，不发无谓的下载请求
    page_urls = [u for u in urls if not looks_like_image_url(u)]
    base_done = 0
    if page_urls:
        log('无配图项目 %d 个，生成本地 identicon' % len(page_urls))
        for u in page_urls:
            name = write_icon(u, url_issues.get(u))
            if name:
                icons[u] = name
        base_done = len(page_urls)
        urls = [u for u in urls if looks_like_image_url(u)]
        log('  图标 %d/%d 成功%d 失败%d' % (base_done, total_all, base_done, 0))
        if not urls:
            log('  图标 %d/%d 完成（成功 %d）' % (total_all, total_all, len(icons)))
            return icons
    failed = list(urls)
    if HAS_PIL:
        log('待抓取真实图标 %d 个（16 并发，已存在的自动跳过）' % len(urls))
        cnt = {'ok': 0, 'fail': 0}
        with ThreadPoolExecutor(max_workers=ICON_WORKERS) as ex:
            futs = {ex.submit(make_icon, u, force, url_issues.get(u)): u for u in urls}
            for i, fu in enumerate(as_completed(futs), 1):
                u = futs[fu]
                name = fu.result()
                if name:
                    icons[u] = name
                    cnt['ok'] += 1
                else:
                    cnt['fail'] += 1
                if i % 100 == 0 or i == len(urls):
                    log('  图标 %d/%d 成功%d 失败%d' %
                        (base_done + i, total_all, base_done + cnt['ok'], cnt['fail']))
        failed = [u for u in urls if u not in icons]
    else:
        log('无 Pillow，全部走 identicon 兜底')
    if failed:
        log('下载失败 %d 个，生成本地 identicon 兜底' % len(failed))
        for u in failed:
            name = write_icon(u, url_issues.get(u))
            if name:
                icons[u] = name
    log('  图标 %d/%d 完成（成功 %d）' % (total_all, total_all, len(icons)))
    return icons


def clean_orphan_icons(used):
    """清理已不存在的项目图标、旧格式残留与中断遗留的 .tmp/.fail（webp/svg 两级目录）。"""
    removed = 0
    for d, pat in ((ICON_WEBP_DIR, r'^[0-9a-f]{12}\.webp$'), (ICON_SVG_DIR, r'^[0-9a-f]{12}\.svg$')):
        try:
            for f in os.listdir(d):
                keep = (re.match(pat, f) and f in used)
                if not keep and (re.match(pat, f) or f.endswith(('.tmp', '.fail', '.webp', '.png', '.jpg', '.jpeg', '.svg'))):
                    _silent_remove(os.path.join(d, f))
                    removed += 1
        except Exception:
            pass
    # 根目录历史遗留文件
    try:
        for f in os.listdir(ICON_DIR):
            if os.path.isfile(os.path.join(ICON_DIR, f)):
                _silent_remove(os.path.join(ICON_DIR, f))
                removed += 1
    except Exception:
        pass
    if removed:
        log('清理孤儿/过期图标文件 %d 个' % removed)


def download_md(it, force, old_sha):
    out = local_md_path(it)
    changed = force or old_sha != it['sha']
    usable = os.path.exists(out) and os.path.getsize(out) > 200
    if usable and not changed:
        return 'skip'
    urls = [s.format(o=OWNER, r=REPO, b=BRANCH, p=it['path']) for s in RAW_SRCS]
    tmp = out + '.tmp'
    for u in urls:
        ok, code = curl(u, tmp, 30)
        if ok and os.path.exists(tmp) and os.path.getsize(tmp) > 200:
            os.replace(tmp, out)
            return 'ok'
    if os.path.exists(tmp):
        os.remove(tmp)
    if usable:
        return 'stale'   # 下载失败但本地有旧文件，继续用
    return 'fail'


def write_outputs(tree_sha, items, generated, icons, merge_icons=False):
    if merge_icons:
        # 指定期抓取：合并已有映射，避免丢失其他期的图标记录
        old = prior_manifest().get('icons', {})
        merged = dict(old)
        merged.update(icons)
        icons = merged
    manifest = {
        'version': 3,
        'treeSha': tree_sha,
        'generated': generated,
        'owner': OWNER, 'repo': REPO, 'branch': BRANCH,
        'mdCount': len(items),
        'iconCount': len(icons),
        'files': [{'num': it['num'], 'en': it['en'], 'path': it['path'], 'sha': it['sha'],
                   'local': os.path.relpath(local_md_path(it), ROOT).replace('\\', '/')} for it in items],
        'icons': icons,
    }
    tmp = MANIFEST + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(manifest, f, ensure_ascii=False, indent=1)
    os.replace(tmp, MANIFEST)

    # offline.js: 内嵌全部 md 文本(不含图片)，file:// / HTTP 下 script 标签均可加载
    md_text = {}
    missing = []
    for it in items:
        p = local_md_path(it)
        try:
            with open(p, encoding='utf-8', errors='replace') as f:
                md_text[it['path']] = f.read()
        except Exception:
            missing.append(it['path'])
    payload = {
        'version': 3, 'treeSha': tree_sha, 'generated': generated, 'md': md_text,
    }
    tmp = OFFLINE_JS + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        f.write('window.HG_OFFLINE=')
        json.dump(payload, f, ensure_ascii=False, separators=(',', ':'))
        f.write(';\n')
    os.replace(tmp, OFFLINE_JS)   # 原子替换：浏览器不会读到半截文件
    icon_kb = 0
    try:
        kb = 0
        for d in (ICON_WEBP_DIR, ICON_SVG_DIR):
            for n in set(icons.values()):
                p = os.path.join(d, n)
                if os.path.exists(p):
                    kb += os.path.getsize(p)
        icon_kb = round(kb / 1024)
    except Exception:
        pass
    log('manifest.json %.1f KB | offline.js %.1f MB (%d md，缺失 %d) | 图标 %d 个 / %d KB'
        % (os.path.getsize(MANIFEST) / 1024, os.path.getsize(OFFLINE_JS) / 1048576,
           len(md_text), len(missing), len(icons), icon_kb))
    if missing:
        log('缺失文件示例:', missing[:5])
    return len(md_text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--force', action='store_true', help='忽略 sha 强制重抓全部 md')
    ap.add_argument('--if-stale', type=float, default=0, metavar='HOURS',
                    help='offline.js 比 HOURS 小时新则跳过(定时任务幂等)')
    ap.add_argument('--offline', action='store_true', help='断网：仅用本地已有 md 重建快照')
    ap.add_argument('--icon-issues', type=int, default=1, metavar='N',
                    help='只抓取最近 N 期的图标(默认1=仅最新一期；0=全部期数)')
    ap.add_argument('--max-icons', type=int, default=0, metavar='N',
                    help='在期数限制内只处理前 N 个图标(0=全部，测试用)')
    ap.add_argument('--icons-only', action='store_true',
                    help='只抓图标不下载 md（用于管理界面手动补图标）')
    ap.add_argument('--issue-list', metavar='SPEC', default='',
                    help='只抓指定期数的图标，如 128 或 125-128 或 125,127（需配合 --icons-only）')
    ap.add_argument('--icons-missing', action='store_true',
                    help='自动检测图标不全的期数并只补抓这些期（配合 --icons-only；都齐全则直接退出）')
    args = ap.parse_args()

    if args.if_stale > 0 and not args.icons_only and os.path.exists(OFFLINE_JS):
        age_h = (time.time() - os.path.getmtime(OFFLINE_JS)) / 3600
        if age_h < args.if_stale:
            log('offline.js 距今 %.1f 小时 < %.1f，跳过同步' % (age_h, args.if_stale))
            return

    os.makedirs(MD_DIR, exist_ok=True)
    os.makedirs(EN_DIR, exist_ok=True)

    tree_sha, items = md_urls(refresh=not args.offline)
    log('文件树 sha=%s，md 文件 %d 个' % (tree_sha, len(items)))

    old = prior_shas()
    if args.offline or args.icons_only:
        todo = []
    elif args.force:
        todo = items
    else:
        todo = [it for it in items
                if old.get(it['path']) != it['sha']
                or not os.path.exists(local_md_path(it))
                or os.path.getsize(local_md_path(it)) <= 200]
    log('待下载 %d 个（新增或 sha 变化）' % len(todo))

    if todo:
        cnt = {'ok': 0, 'skip': 0, 'stale': 0, 'fail': 0}
        failed = []
        with ThreadPoolExecutor(max_workers=10) as ex:
            futs = {ex.submit(download_md, it, args.force, old.get(it['path'], '')): it for it in todo}
            for i, fu in enumerate(as_completed(futs), 1):
                it = futs[fu]
                r = fu.result()
                cnt[r] += 1
                if r == 'fail':
                    failed.append(it['path'])
                if i % 32 == 0 or i == len(todo):
                    log('  下载 %d/%d 新增%d 沿用旧%d 失败%d' %
                        (i, len(todo), cnt['ok'], cnt['stale'], cnt['fail']))
        if failed:
            log('失败文件(前10):', failed[:10])

    log('重建离线快照 ...')
    # 图标：全量抓取真实图片压缩缓存，失败 URL 落 identicon 兜底；遗漏 URL 由 /api/icon 按需补齐
    prev_icons = prior_manifest().get('icons', {})
    if args.offline:
        icons = prev_icons
        log('offline 模式：沿用已有图标 %d 个' % len(icons))
    else:
        issue_nums = None
        if args.issue_list:
            issue_nums = set()
            for part in args.issue_list.split(','):
                if '-' in part:
                    a, b = part.split('-', 1)
                    try:
                        issue_nums.update(range(int(a), int(b) + 1))
                    except ValueError:
                        pass
                else:
                    try:
                        issue_nums.add(int(part))
                    except ValueError:
                        pass
        if args.icons_missing:
            # 图标补抓：先算哪些期不全，只处理这些期；全齐则直接结束，不动 manifest
            issue_nums = find_incomplete_issues(items)
            log('图标补抓：%d 期图标不全 %s'
                % (len(issue_nums), ','.join(str(n) for n in sorted(issue_nums)) or '无'))
            if not issue_nums:
                log('各期图标均已齐全，无需补抓')
                return
        url_issues = {}
        urls = collect_images(items, args.icon_issues, issue_nums, url_issues)
        log('提取 %s 的图标 URL %d 个' %
            (('指定 %d 期' % len(issue_nums)) if issue_nums else ('全部' if args.icon_issues <= 0 else '最近 %d 期' % args.icon_issues), len(urls)))
        icons = build_icons(urls, args.force, args.max_icons, url_issues)
        if args.icon_issues == 0 and not issue_nums:
            clean_orphan_icons(set(icons.values()))
    n = write_outputs(tree_sha, items, int(time.time()), icons,
                      merge_icons=bool(issue_nums))
    log('完成：%d 个 md 已就绪，本地图标 %d 个（遗漏 URL 由 /api/icon 按需缓存，失败自动回退原始 URL）'
        % (n, len(icons)))


if __name__ == '__main__':
    main()
