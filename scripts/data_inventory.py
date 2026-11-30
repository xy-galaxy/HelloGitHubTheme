#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""数据管理：列出/删除缓存数据（md、图标、Star/Forks 快照、项目官网）。供管理界面调用，输出 JSON。

用法：
    python3 data_inventory.py                       # 输出全部清单
    python3 data_inventory.py --delete md:128       # 删除第128期中文 md（英文用 md:128:en / md:128:all）
    python3 data_inventory.py --delete icons:128    # 删除第128期图标（期目录 + 扁平硬链接）
    python3 data_inventory.py --delete stars:128    # 删除第128期仓库的 Star 快照
    python3 data_inventory.py --delete sites:128    # 删除第128期仓库的官网缓存（下次同步会重抓）
"""
import argparse
import json
import os
import re
import shutil
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, HERE)
import issue_stats as ist  # noqa: E402

DATA = os.path.join(ROOT, 'data')
MD_DIR = os.path.join(DATA, 'md')
ISSUES_DIR = os.path.join(DATA, 'icons')              # 期目录直接在 icons 根下
ICON_WEBP = os.path.join(ISSUES_DIR, '.index', 'webp')
ICON_SVG = os.path.join(ISSUES_DIR, '.index', 'svg')
MANIFEST = os.path.join(DATA, 'manifest.json')
HTML = os.path.join(ROOT, 'projects.html')


def _size_mtime(path):
    try:
        st = os.stat(path)
        return round(st.st_size / 1024, 1), int(st.st_mtime)
    except OSError:
        return 0, 0


def list_md():
    """列出所有 md 文件：{file, issue, lang, sizeKB, mtime}。"""
    out = []
    for lang, folder in (('zh', MD_DIR), ('en', os.path.join(MD_DIR, 'en'))):
        try:
            names = os.listdir(folder)
        except OSError:
            continue
        for f in names:
            m = re.match(r'HelloGitHub(\d+)\.md$', f)
            if not m:
                continue
            size, mt = _size_mtime(os.path.join(folder, f))
            out.append({'file': f, 'issue': int(m.group(1)), 'lang': lang,
                        'sizeKB': size, 'mtime': mt})
    out.sort(key=lambda x: (-x['issue'], x['lang']))
    return out


def list_icons():
    """按期列出图标缓存：{issue, webp, svg, sizeKB, files:[name...]}。"""
    out = []
    if not os.path.isdir(ISSUES_DIR):
        return out
    for num in os.listdir(ISSUES_DIR):
        try:
            n = int(num)
        except ValueError:
            continue
        d = os.path.join(ISSUES_DIR, num)
        if not os.path.isdir(d):
            continue
        files, total, nwebp, nsvg = [], 0, 0, 0
        for ext in ('webp', 'svg'):
            sub = os.path.join(d, ext)
            if not os.path.isdir(sub):
                continue
            for f in os.listdir(sub):
                fp = os.path.join(sub, f)
                sz, _ = _size_mtime(fp)
                files.append(ext + '/' + f)
                total += sz
                if ext == 'webp':
                    nwebp += 1
                else:
                    nsvg += 1
        out.append({'issue': n, 'webp': nwebp, 'svg': nsvg,
                    'sizeKB': round(total, 1), 'files': files})
    out.sort(key=lambda x: -x['issue'])
    return out


def list_stats():
    """Star/Forks 快照概况。"""
    gh = ist.load_gh_stats()
    size, mt = _size_mtime(HTML)
    repos_file = os.path.join(HERE, 'repos.json')
    repos = 0
    try:
        repos = len(json.load(open(repos_file, encoding='utf-8')))
    except Exception:
        pass
    return {'cached': len(gh), 'repos': repos, 'htmlSizeKB': size, 'htmlMtime': mt}


def _parse_spec(spec):
    """'125-128,130' -> {125,126,127,128,130}"""
    want = set()
    for part in str(spec).split(','):
        part = part.strip()
        if not part:
            continue
        if '-' in part:
            try:
                a, b = part.split('-', 1)
                want.update(range(int(a), int(b) + 1))
            except ValueError:
                pass
        else:
            try:
                want.add(int(part))
            except ValueError:
                pass
    return want


def delete_md(spec):
    """删除指定期 md。spec: N / N-M / N,M，可用 :en / :zh / :all 后缀指定语言。"""
    lang = 'all'
    nums_spec = spec
    if ':' in spec:
        nums_spec, lang = spec.rsplit(':', 1)
        if lang not in ('zh', 'en', 'all'):
            lang = 'all'
    want = _parse_spec(nums_spec)
    removed = []
    folders = []
    if lang in ('zh', 'all'):
        folders.append((MD_DIR, 'zh'))
    if lang in ('en', 'all'):
        folders.append((os.path.join(MD_DIR, 'en'), 'en'))
    for folder, l in folders:
        for n in want:
            fp = os.path.join(folder, 'HelloGitHub%03d.md' % n)
            if not os.path.exists(fp):
                # 兼容不补零的旧命名
                alt = os.path.join(folder, 'HelloGitHub%d.md' % n)
                if os.path.exists(alt):
                    fp = alt
                else:
                    continue
            try:
                os.remove(fp)
                removed.append('%s/%d' % (l, n))
            except OSError:
                pass
    # 重建 offline.js 快照（用本地剩余 md，无需联网）
    rebuilt = False
    try:
        import subprocess
        r = subprocess.run([sys.executable, os.path.join(HERE, 'fetch_offline.py'), '--offline'],
                           cwd=ROOT, capture_output=True, text=True, timeout=60,
                           env={**os.environ, 'PYTHONIOENCODING': 'utf-8'})
        rebuilt = (r.returncode == 0)
    except Exception:
        pass
    return {'removed': removed, 'rebuilt': rebuilt}


def delete_icons(spec):
    """删除指定期图标：期目录整体移除 + 扁平目录无引用者清理。"""
    want = _parse_spec(spec)
    removed = []
    for n in want:
        d = os.path.join(ISSUES_DIR, str(n))
        if os.path.isdir(d):
            # 记录要删的 hash，再从扁平目录判断是否有其他期引用
            hashes = set()
            for ext in ('webp', 'svg'):
                sub = os.path.join(d, ext)
                if os.path.isdir(sub):
                    for f in os.listdir(sub):
                        hashes.add(f)
            shutil.rmtree(d, ignore_errors=True)
            removed.append(str(n))
            # 扁平目录：仅当没有任何其他期目录引用该 hash 时删除
            for h in hashes:
                ext = h.rsplit('.', 1)[-1]
                flat = os.path.join(ICON_WEBP if ext == 'webp' else ICON_SVG, h)
                referenced = False
                if os.path.isdir(ISSUES_DIR):
                    for other in os.listdir(ISSUES_DIR):
                        if other == str(n):
                            continue
                        op = os.path.join(ISSUES_DIR, other, ext, h)
                        if os.path.exists(op):
                            referenced = True
                            break
                if not referenced and os.path.exists(flat):
                    try:
                        os.remove(flat)
                    except OSError:
                        pass
    # 重建 manifest 的 icons 映射：只保留仍存在的图标 URL
    try:
        m = json.load(open(MANIFEST, encoding='utf-8'))
        kept = {}
        for url, fname in (m.get('icons') or {}).items():
            ext = fname.rsplit('.', 1)[-1]
            if os.path.exists(os.path.join(ICON_WEBP if ext == 'webp' else ICON_SVG, fname)):
                kept[url] = fname
        m['icons'] = kept
        m['iconCount'] = len(kept)
        tmp = MANIFEST + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(m, f, ensure_ascii=False, indent=2)
        os.replace(tmp, MANIFEST)
    except Exception:
        pass
    return {'removedIssues': removed}


def delete_sites(spec):
    """删除指定期仓库的官网缓存（data/sites.json + data/sites.js）。

    清掉后这些仓库会被 fetch_sites.py 视为「还没抓过」，下次同步会重新请求官网地址。
    """
    want = _parse_spec(spec)
    files = ist.md_files()
    keys = set()
    for n in want:
        if n not in files:
            continue
        for r in ist.parse_issue(n, files[n]):
            if r.get('repo'):
                keys.add(r['repo'].strip().lower())
    if not keys:
        return {'ok': True, 'removedRepos': 0, 'before': _sites_len(), 'after': _sites_len()}
    before = _sites_len()
    data = {}
    fp = os.path.join(DATA, 'sites.json')
    try:
        data = json.load(open(fp, encoding='utf-8'))
    except Exception:
        data = {}
    for k in list(data.keys()):
        if k.strip().lower() in keys:
            data.pop(k, None)
    try:
        os.makedirs(DATA, exist_ok=True)
        tmp = fp + '.tmp'
        with open(tmp, 'w', encoding='utf-8') as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, fp)
    except Exception as e:
        return {'ok': False, 'error': str(e)}
    # 重新生成前端用的 sites.js
    try:
        js = {k: (v.get('site') or '') for k, v in data.items() if (v.get('site') or '').strip()}
        with open(os.path.join(DATA, 'sites.js'), 'w', encoding='utf-8') as f:
            f.write('window.HG_SITES=' + json.dumps(js, ensure_ascii=False, separators=(',', ':')) + ';\n')
    except Exception:
        pass
    return {'ok': True, 'removedRepos': before - len(data), 'before': before, 'after': len(data)}


def _sites_len():
    try:
        return len(json.load(open(os.path.join(DATA, 'sites.json'), encoding='utf-8')))
    except Exception:
        return 0


def delete_stars(spec):
    """删除指定期仓库的 Star 快照（从 projects.html 的 GH_STATS 移除）。"""
    want = _parse_spec(spec)
    files = ist.md_files()
    keys = set()
    for n in want:
        if n not in files:
            continue
        for r in ist.parse_issue(n, files[n]):
            if r['repo']:
                keys.add(r['repo'])
    gh = ist.load_gh_stats()
    before = len(gh)
    for k in keys:
        gh.pop(k, None)
    # 写回 projects.html
    try:
        s = open(HTML, encoding='utf-8').read()
        i = s.index('/*HG_STATS_START*/') + len('/*HG_STATS_START*/')
        j = s.index('/*HG_STATS_END*/', i)
        new = json.dumps(gh, ensure_ascii=False, separators=(',', ':'))
        s = s[:i] + '\n' + new + '\n' + s[j:]
        with open(HTML, 'w', encoding='utf-8') as f:
            f.write(s)
    except Exception as e:
        return {'ok': False, 'error': str(e)}
    # 同步清理进度文件，便于重抓
    try:
        prog = os.path.join(HERE, 'stats_progress.json')
        if os.path.exists(prog):
            d = json.load(open(prog, encoding='utf-8'))
            for k in keys:
                d.pop(k, None)
            with open(prog, 'w', encoding='utf-8') as f:
                json.dump(d, f, ensure_ascii=False)
    except Exception:
        pass
    return {'ok': True, 'removedRepos': len(keys), 'before': before, 'after': len(gh)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--delete', metavar='OP', help='删除操作，如 md:128 / icons:125-127 / stars:128 / sites:128')
    args = ap.parse_args()
    if args.delete:
        op = args.delete
        kind, _, spec = op.partition(':')
        if kind == 'md':
            result = delete_md(spec)
        elif kind == 'icons':
            result = delete_icons(spec)
        elif kind == 'stars':
            result = delete_stars(spec)
        elif kind == 'sites':
            result = delete_sites(spec)
        elif kind == 'all':
            # 删除全部：中英 md + 图标 + Star/Forks + 官网
            r_md = delete_md(spec + ':all' if ':' not in spec else spec)
            r_icons = delete_icons(spec)
            r_stars = delete_stars(spec)
            r_sites = delete_sites(spec)
            result = {'ok': True, 'md': r_md, 'icons': r_icons, 'stars': r_stars, 'sites': r_sites}
        else:
            result = {'ok': False, 'error': '未知删除类型: ' + kind}
        print(json.dumps({'ok': result.get('ok', True), 'op': op, 'result': result}, ensure_ascii=False))
        return
    data = {
        'ok': True,
        'md': list_md(),
        'icons': list_icons(),
        'stats': list_stats(),
        'totalIssues': len(ist.md_files()),
    }
    print(json.dumps(data, ensure_ascii=False))


if __name__ == '__main__':
    main()
