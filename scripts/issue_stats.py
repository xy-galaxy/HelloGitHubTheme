#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""按期统计与抓取：解析每期 md 的项目/图标，统计图标与 Star/Forks 覆盖率。

用法：
    python3 scripts/issue_stats.py                 # 输出各期覆盖统计 JSON
    python3 scripts/issue_stats.py --issues 128    # 指定期数（逗号分隔或 N-M 范围）
    python3 scripts/issue_stats.py --detail 128    # 查看某一期的项目明细

统计口径：
    - 项目数：md 中 `N、[名称](链接)：描述` 的条目
    - 图标：条目的首图 URL，按 md5[:12] 查 data/icons/.index/webp|svg 是否已缓存
    - Star/Forks：条目的 GitHub 仓库 key（owner/repo 小写），查 projects.html 的 GH_STATS
"""
import argparse
import hashlib
import json
import os
import re
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, 'data')
MD_DIR = os.path.join(DATA, 'md')
ICON_WEBP = os.path.join(DATA, 'icons', '.index', 'webp')
ICON_SVG = os.path.join(DATA, 'icons', '.index', 'svg')
MANIFEST = os.path.join(DATA, 'manifest.json')
HTML = os.path.join(ROOT, 'projects.html')

RE_ITEM = re.compile(r'^(\d+)、\[([^\]]+)\]\(([^)]+)\)：(.*)$')
RE_IMG = re.compile(r'<img\s+src=[\'"]([^\'"]+)[\'"]', re.I)
GH_RE = re.compile(r'^(?:https?://)?(?:www\.)?github\.com/([^/]+)/([^/?#]+)', re.I)


def real_url(url):
    """解开 hellogithub.com 的 target= 跳转，返回真实项目地址（与前端 targetUrl 一致）。"""
    u = url or ''
    if 'target=' in u:
        try:
            u = urllib.parse.parse_qs(urllib.parse.urlparse(u).query).get('target', [u])[0]
        except Exception:
            m = re.search(r'[?&]target=([^&]+)', u)
            if m:
                u = urllib.parse.unquote(m.group(1))
    return u


def repo_key(url):
    """从项目链接提取 owner/repo；兼容 hellogithub.com 的 target= 跳转链接。"""
    m = GH_RE.match(real_url(url))
    return (m.group(1) + '/' + m.group(2)).lower() if m else ''


def icon_base(url):
    return hashlib.md5(url.encode('utf-8')).hexdigest()[:12]


def icon_kind(key, issue=None):
    """项目图标缓存类型：'webp'(真实图/头像) / 'svg'(identicon 兜底) / ''(无)。
    返回 (kind, bytes)。

    传 issue 时要求该期目录里也有这个文件——删除某期图标后应立刻反映为未缓存，
    不能因为全局 .index 仍被其他期共用而误判。"""
    if not key:
        return '', 0
    b = icon_base(key)
    issue_dir = os.path.join(DATA, 'icons', str(int(issue))) if issue is not None else None
    for ext, flat in (('webp', ICON_WEBP), ('svg', ICON_SVG)):
        p = os.path.join(flat, b + '.' + ext)
        try:
            if not (os.path.exists(p) and os.path.getsize(p) > 50):
                continue
        except OSError:
            continue
        if issue_dir:
            q = os.path.join(issue_dir, ext, b + '.' + ext)
            try:
                if not (os.path.exists(q) and os.path.getsize(q) > 50):
                    continue
            except OSError:
                continue
        return ext, os.path.getsize(p)
    return '', 0


def project_icon_key(r):
    """项目的图标键：有配图取首图 URL，否则取项目主页地址（与前端 identUrl 一致）。"""
    return r['img'] or real_url(r['url'])


def load_gh_stats():
    """从 projects.html 解析 GH_STATS 快照。"""
    try:
        s = open(HTML, encoding='utf-8').read()
        i = s.index('/*HG_STATS_START*/') + len('/*HG_STATS_START*/')
        j = s.index('/*HG_STATS_END*/', i)
        return json.loads(s[i:j].strip())
    except Exception:
        return {}


def md_files():
    """返回 {期数: 本地 md 路径}（中文版优先）。"""
    out = {}
    try:
        names = os.listdir(MD_DIR)
    except OSError:
        return out
    for f in names:
        m = re.match(r'HelloGitHub(\d+)\.md$', f)
        if m:
            out[int(m.group(1))] = os.path.join(MD_DIR, f)
    return out


def parse_issue(num, path):
    """解析一期 md，返回项目列表 [{seq,name,url,img,repo}]。"""
    try:
        lines = open(path, encoding='utf-8').read().splitlines()
    except Exception:
        return []
    rows = []
    for i, line in enumerate(lines):
        m = RE_ITEM.match(line)
        if not m:
            continue
        seq, name, url = int(m.group(1)), m.group(2).strip(), m.group(3).strip()
        img = ''
        for nxt in lines[i + 1:i + 6]:
            # 只在「本项目」范围内找图：遇到下一条目或分类标题就停止，
            # 否则无图项目会把下一个项目的配图算成自己的（导致图标覆盖数虚高）
            if RE_ITEM.match(nxt) or nxt.lstrip().startswith('### '):
                break
            im = RE_IMG.search(nxt)
            if im:
                img = im.group(1)
                break
        rows.append({'seq': seq, 'name': name, 'url': url, 'img': img,
                     'repo': repo_key(url)})
    return rows


def icon_cached(url):
    if not url:
        return False
    b = icon_base(url)
    return (os.path.exists(os.path.join(ICON_WEBP, b + '.webp')) or
            os.path.exists(os.path.join(ICON_SVG, b + '.svg')))


def load_sites():
    """data/sites.json：{owner/repo: {"site": url, "at": ts}}；读不到返回 {}。"""
    try:
        with open(os.path.join(DATA, 'sites.json'), encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def collect(stats, detail_nums=None):
    """统计各期覆盖率。detail_nums 不为空时在结果里附带项目明细。

    图标按「每个项目都有图标」口径统计：有配图用首图，无配图用项目主页地址
    （对应 owner 头像或 identicon），与前端 /api/icon 的缓存键保持一致。"""
    files = md_files()
    gh = load_gh_stats()
    sites = load_sites()
    result = []
    for num in sorted(files, reverse=True):
        rows = parse_issue(num, files[num])
        n_webp = n_svg = photos = 0
        seen, total_bytes = set(), 0
        for r in rows:
            if r['img']:
                photos += 1
            key = project_icon_key(r)
            kind, size = icon_kind(key, num)
            if kind == 'webp':
                n_webp += 1
            elif kind == 'svg':
                n_svg += 1
            if key and key not in seen:
                seen.add(key)
                total_bytes += size
        icon_ok = n_webp + n_svg
        with_repo = [r for r in rows if r['repo']]
        star_ok = sum(1 for r in with_repo if r['repo'] in gh)
        site_ok = sum(1 for r in with_repo if (sites.get(r['repo']) or {}).get('site'))
        item = {
            'issue': num,
            'projects': len(rows),
            'images': len(rows), 'icons': icon_ok,
            'webp': n_webp, 'svg': n_svg, 'photos': photos,
            'iconKB': round(total_bytes / 1024, 1),
            'repos': len(with_repo), 'stars': star_ok, 'sites': site_ok,
            'full': (icon_ok == len(rows) and star_ok == len(with_repo)),
        }
        if detail_nums and num in detail_nums:
            item['items'] = [{
                'seq': r['seq'], 'name': r['name'], 'url': r['url'],
                'img': r['img'], 'icon': bool(icon_kind(project_icon_key(r), num)[0]),
                'iconKind': icon_kind(project_icon_key(r), num)[0],
                'repo': r['repo'], 'star': r['repo'] in gh,
            } for r in rows]
        result.append(item)
    return result


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--issues', metavar='N', help='只输出指定期数，逗号分隔或 N-M 范围')
    ap.add_argument('--detail', metavar='N', help='输出指定期数的项目明细')
    args = ap.parse_args()

    detail_nums = set()
    if args.detail:
        for part in args.detail.split(','):
            try:
                detail_nums.add(int(part))
            except ValueError:
                pass
    data = collect(None, detail_nums)
    if args.issues:
        want = set()
        for part in args.issues.split(','):
            if '-' in part:
                a, b = part.split('-', 1)
                try:
                    want.update(range(int(a), int(b) + 1))
                except ValueError:
                    pass
            else:
                try:
                    want.add(int(part))
                except ValueError:
                    pass
        data = [d for d in data if d['issue'] in want]
    print(json.dumps({'ok': True, 'issues': data}, ensure_ascii=False))


if __name__ == '__main__':
    main()
