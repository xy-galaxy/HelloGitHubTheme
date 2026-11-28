#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓取项目官网地址：GitHub 仓库「About → Website」对应 API 的 homepage 字段。

用法：
    python scripts/fetch_sites.py                  # 从最新一期往前抓，受 API 限额约束会自动停
    python scripts/fetch_sites.py --issues 126-128 # 只抓指定期
    python scripts/fetch_sites.py --max 40         # 本次最多发 40 个请求
    python scripts/fetch_sites.py --refresh-days 90 # 超过 90 天的结果重抓
    GH_TOKEN=ghp_xxx python scripts/fetch_sites.py --all   # 带 token（5000/h）可全量

产物：
    data/sites.json  {owner/repo: {"site": "https://...", "at": 时间戳}}
    data/sites.js    window.HG_SITES = {"owner/repo": "https://..."}   （前端直接 <script> 引入）

说明：
    - 未认证 API 每小时只有 60 次，会读 X-RateLimit-Remaining，剩 3 次就停，下次继续（可断点续跑）；
    - 已经抓过的（包括「没有官网」这种空结果）会跳过，避免重复消耗限额；
    - 只有 homepage 为空也不算失败，照样记录时间戳，--refresh-days 之后才会重抓。
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
MD_DIR = os.path.join(ROOT, 'data', 'md')
OUT_JSON = os.path.join(ROOT, 'data', 'sites.json')
SITE_BODY = os.path.join(ROOT, 'data', '.sites_body.tmp')
SITE_HDR = os.path.join(ROOT, 'data', '.sites_hdr.tmp')
OUT_JS = os.path.join(ROOT, 'data', 'sites.js')

sys.path.insert(0, HERE)
try:
    import issue_stats as ist
except Exception:
    ist = None

RE_MD = re.compile(r'^HelloGitHub(\d{1,4})\.md$')


def md_files():
    try:
        names = [f for f in os.listdir(MD_DIR) if RE_MD.match(f)]
    except OSError:
        return []
    out = []
    for f in names:
        out.append((int(RE_MD.match(f).group(1)), os.path.join(MD_DIR, f)))
    out.sort(key=lambda x: -x[0])   # 新期优先
    return out


def collect_repos(issues=None):
    """返回 [(issue, repo)]，按期数从新到旧；同一仓库只保留最新一次出现。"""
    seen, out = set(), []
    for n, path in md_files():
        if issues and n not in issues:
            continue
        for it in (ist.parse_issue(n, path) if ist else []):
            k = (it.get('repo') or '').strip().lower()
            if not k or k in seen:
                continue
            seen.add(k)
            out.append((n, k))
    return out


def load_db():
    try:
        with open(OUT_JSON, encoding='utf-8') as f:
            d = json.load(f)
        return d if isinstance(d, dict) else {}
    except Exception:
        return {}


def save_db(db):
    tmp = OUT_JSON + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(db, f, ensure_ascii=False, indent=0, sort_keys=True)
    os.replace(tmp, OUT_JSON)
    sites = {k: v['site'] for k, v in db.items() if (v or {}).get('site')}
    js = 'window.HG_SITES=' + json.dumps(sites, ensure_ascii=False, separators=(',', ':')) + ';\n'
    tmp_js = OUT_JS + '.tmp'   # 同样原子写：中断不会留下截断的 JS 导致前端报错
    with open(tmp_js, 'w', encoding='utf-8') as f:
        f.write(js)
    os.replace(tmp_js, OUT_JS)


def api_repo(repo, token=''):
    """查询单个仓库的 homepage。用 curl 走子进程（与 update_gh_stats.py 一致），
    避免 urllib 在部分 Windows 环境下证书校验失败。
    返回 (site, remaining)；site 为 None 表示触发限额，'404' 表示仓库不存在。"""
    url = 'https://api.github.com/repos/' + urllib.parse.quote(repo)
    body_file, hdr_file = SITE_BODY, SITE_HDR
    cmd = ['curl', '-sL', '-m', '20', '-D', hdr_file, '-o', body_file,
           '-H', 'Accept: application/vnd.github+json',
           '-H', 'User-Agent: HelloGitHubTheme-site-fetcher']
    if token:
        cmd += ['-H', 'Authorization: Bearer ' + token]
    cmd.append(url)
    subprocess.run(cmd, capture_output=True, timeout=40)
    head = open(hdr_file, encoding='utf-8', errors='replace').read()
    body = open(body_file, encoding='utf-8', errors='replace').read()
    left, status = None, 0
    for line in head.splitlines():
        ls = line.strip().lower()
        if ls.startswith('x-ratelimit-remaining:'):
            try:
                left = int(line.split(':', 1)[1].strip())
            except Exception:
                pass
        elif line.startswith('HTTP/'):
            try:
                status = int(line.split()[1])
            except Exception:
                pass
    if not body.strip():
        raise RuntimeError('curl 无响应')
    if status in (403, 429):
        return None, left
    data = json.loads(body)
    msg = str(data.get('message') or '')
    if status != 200 and 'rate limit' in msg.lower():
        return None, left
    if status == 404:
        return '404', left
    if status != 200:
        raise RuntimeError('HTTP %s %s' % (status, msg[:80]))
    return (data.get('homepage') or '').strip(), left


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--issues', default='', help='期数，如 128 或 126-128')
    ap.add_argument('--all', action='store_true', help='不限本次请求数（仍受 API 限额约束）')
    ap.add_argument('--max', type=int, default=0, help='本次最多请求多少个仓库')
    ap.add_argument('--refresh-days', type=int, default=90, help='超过多少天重抓，0=从不重抓')
    args = ap.parse_args()

    issues = set()
    if args.issues:
        for part in args.issues.split(','):
            part = part.strip()
            if not part:
                continue
            if '-' in part:
                a, b = part.split('-', 1)
                issues.update(range(int(a), int(b) + 1))
            else:
                issues.add(int(part))

    repos = collect_repos(issues or None)
    if not repos:
        print('没有可抓的仓库（检查 data/md 是否存在）')
        return 1

    db = load_db()
    now = int(time.time())
    todo = []
    for n, k in repos:
        v = db.get(k) or {}
        at = int(v.get('at') or 0)
        if v and args.refresh_days and now - at < args.refresh_days * 86400:
            continue
        if v and not args.refresh_days:
            continue
        todo.append((n, k))
    if args.max:
        todo = todo[:args.max]
    print('待抓 %d 个（已缓存 %d 个）' % (len(todo), len(db)))
    if not todo:
        return 0

    token = (os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN') or '').strip()
    ok = 0
    hit = 0
    left = None
    for i, (n, repo) in enumerate(todo, 1):
        try:
            site, left = api_repo(repo, token)
            if site == '404':
                db[repo] = {'site': '', 'at': now, 'err': 404}
                print('[%d/%d] %-46s -> 仓库不存在/已迁移' % (i, len(todo), repo))
                if i % 10 == 0:
                    save_db(db)
                continue
            if site is None:
                print('API 限额已用尽，先保存进度，稍后再跑（或设置 GH_TOKEN）')
                save_db(db)
                return 0
            db[repo] = {'site': site, 'at': now}
            ok += 1
            if site:
                hit += 1
                print('[%d/%d] %-46s -> %s' % (i, len(todo), repo, site))
            else:
                print('[%d/%d] %-46s -> (无官网)' % (i, len(todo), repo))
        except Exception as e:
            print('[%d/%d] %-46s -> 失败 %s（不缓存，下次重试）' % (i, len(todo), repo, e))
        if i % 10 == 0:
            save_db(db)
        try:
            if left is not None and int(left) <= 3:
                print('剩余配额 %s，先停，稍后继续' % left)
                break
        except Exception:
            pass

    save_db(db)
    print('完成：请求 %d 个，其中 %d 个有官网；累计缓存 %d 个 → %s' % (ok, hit, len(db), OUT_JS))
    return 0


if __name__ == '__main__':
    sys.exit(main())
