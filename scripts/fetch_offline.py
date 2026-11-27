#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把 HelloGitHub 仓库的月刊 Markdown 增量同步到 data/md/，并生成 data/offline.js，
供 projects.html 直接 script 引入、零网络秒开使用。

图片不做本地缓存：卡片图标仍用 md 里的原始 URL 在线加载。

目录结构:
    data/
      manifest.json             元数据(文件清单/sha/生成时间)，用于增量判断
      md/HelloGitHubNNN.md      中文月刊(01..128)
      md/en/HelloGitHubNNN.md   英文月刊
      offline.js                window.HG_OFFLINE={md:{...}}，供浏览器直接 script 引入
      sync.log                  同步日志

用法:
    python3 scripts/fetch_offline.py                  # 刷新文件树 + 只下新增/变化的 md + 重建 offline.js
    python3 scripts/fetch_offline.py --if-stale 5     # 距上次同步不足 5 小时则跳过(定时任务幂等)
    python3 scripts/fetch_offline.py --force          # 忽略本地 sha，强制重抓全部 md
    python3 scripts/fetch_offline.py --offline        # 断网：用本地已有 md + 缓存文件树重建 offline.js

增量策略:
    - 每次运行都刷新 GitHub 文件树(发现新一期)，失败时回退到 .tree.json 缓存。
    - 对比 manifest.json 里每个文件的 sha：sha 未变且本地文件存在则跳过，
      新增或内容变化的才重新下载。
    - offline.js 采用临时文件 + 原子替换，避免服务端同步一半时被浏览器读到。
"""
import argparse
import json
import os
import re
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor, as_completed

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA = os.path.join(ROOT, 'data')
MD_DIR = os.path.join(DATA, 'md')
EN_DIR = os.path.join(MD_DIR, 'en')
MANIFEST = os.path.join(DATA, 'manifest.json')
OFFLINE_JS = os.path.join(DATA, 'offline.js')
TREE_CACHE = os.path.join(HERE, '.tree.json')

OWNER, REPO, BRANCH = '521xueweihan', 'HelloGitHub', 'master'
RE_MD = re.compile(r'^content/(en/)?HelloGitHub(\d+)\.md$')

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


def prior_shas():
    """读取上次 manifest 里的 path->sha，用于增量判断。"""
    if not os.path.exists(MANIFEST):
        return {}
    try:
        with open(MANIFEST, encoding='utf-8') as f:
            m = json.load(f)
        return {x['path']: x.get('sha', '') for x in m.get('files', [])}
    except Exception:
        return {}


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


def write_outputs(tree_sha, items, generated):
    manifest = {
        'version': 3,
        'treeSha': tree_sha,
        'generated': generated,
        'owner': OWNER, 'repo': REPO, 'branch': BRANCH,
        'mdCount': len(items),
        'files': [{'num': it['num'], 'en': it['en'], 'path': it['path'], 'sha': it['sha'],
                   'local': os.path.relpath(local_md_path(it), ROOT).replace('\\', '/')} for it in items],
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
    log('manifest.json %.1f KB | offline.js %.1f MB (%d md，缺失 %d)'
        % (os.path.getsize(MANIFEST) / 1024, os.path.getsize(OFFLINE_JS) / 1048576,
           len(md_text), len(missing)))
    if missing:
        log('缺失文件示例:', missing[:5])
    return len(md_text)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--force', action='store_true', help='忽略 sha 强制重抓全部 md')
    ap.add_argument('--if-stale', type=float, default=0, metavar='HOURS',
                    help='offline.js 比 HOURS 小时新则跳过(定时任务幂等)')
    ap.add_argument('--offline', action='store_true', help='断网：仅用本地已有 md 重建快照')
    args = ap.parse_args()

    if args.if_stale > 0 and os.path.exists(OFFLINE_JS):
        age_h = (time.time() - os.path.getmtime(OFFLINE_JS)) / 3600
        if age_h < args.if_stale:
            log('offline.js 距今 %.1f 小时 < %.1f，跳过同步' % (age_h, args.if_stale))
            return

    os.makedirs(MD_DIR, exist_ok=True)
    os.makedirs(EN_DIR, exist_ok=True)

    tree_sha, items = md_urls(refresh=not args.offline)
    log('文件树 sha=%s，md 文件 %d 个' % (tree_sha, len(items)))

    old = prior_shas()
    if args.offline:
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
    n = write_outputs(tree_sha, items, int(time.time()))
    log('完成：%d 个 md 已就绪（图片走原始 URL，不做本地缓存）' % n)


if __name__ == '__main__':
    main()
