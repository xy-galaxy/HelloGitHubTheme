#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""批量抓取 GitHub Star/Fork,写回 projects.html 的 GH_STATS 区块。

用法:
    python scripts/update_gh_stats.py            # 断点续抓(跳过已完成)
    python scripts/update_gh_stats.py --force    # 强制全量重抓(定时任务用)

说明:
    - 仓库清单来自同目录 repos.json(全量 4305 个)。
    - 使用 GitHub 仓库搜索接口,每批 20 个仓库,未认证限流 10 次/分钟,
      脚本内置 6.5 秒间隔与限流等待,全量约 25~40 分钟。
    - 进度写入同目录 stats_progress.json,中途失败后重跑会跳过已完成仓库。
    - 抓完后原子替换 projects.html 中 /*HG_STATS_START*/ ... /*HG_STATS_END*/ 的内容。
"""
import json
import os
import re
import subprocess
import sys
import time
import urllib.parse

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
REPOS_FILE = os.path.join(HERE, 'repos.json')
DATA_DIR = os.path.join(ROOT, 'data')
PROGRESS_FILE = os.path.join(DATA_DIR, 'stats_progress.json')           # 进度持久化在 data/（Docker 挂卷）
OLD_PROGRESS_FILE = os.path.join(HERE, 'stats_progress.json')           # 旧版位置，首次运行自动迁移
HTML_FILE = os.path.join(ROOT, 'projects.html')
HDR_FILE = os.path.join(HERE, '.hdr.tmp')
BODY_FILE = os.path.join(HERE, '.body.tmp')
STATS_JSON = os.path.join(DATA_DIR, 'gh_stats.json')   # 持久化快照（Docker 里 data/ 是挂载卷，容器重建不丢）

# 配置 GH_TOKEN 后认证限流放宽(搜索 30 次/分钟、REST 5000 次/小时)，全量抓取更快更稳
GH_TOKEN = os.environ.get('GH_TOKEN') or os.environ.get('GITHUB_TOKEN') or ''

BATCH = 20
DELAY = 6.5
MARK_START = '/*HG_STATS_START*/'
MARK_END = '/*HG_STATS_END*/'


def log(*a):
    print(*a, flush=True)


def atomic_json(path, obj):
    """原子写 JSON：先写同目录临时文件再 os.replace，防止后台「终止执行」留下截断文件。"""
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(obj, f, separators=(',', ':'))
    os.replace(tmp, path)


def load_stats():
    """合并快照副本、旧版进度与当前进度：条数取并集，进度文件中的新值优先。"""
    out = {}
    for p in (STATS_JSON, OLD_PROGRESS_FILE, PROGRESS_FILE):
        try:
            with open(p, encoding='utf-8') as f:
                d = json.load(f)
            if isinstance(d, dict) and d:
                out.update(d)
        except Exception:
            pass
    if os.path.exists(OLD_PROGRESS_FILE):
        atomic_json(PROGRESS_FILE, out)   # 旧位置数据合并后迁移到持久目录
    return out


def _curl_cmd(extra):
    cmd = ['curl', '-s'] + extra
    if GH_TOKEN:
        cmd += ['-H', 'Authorization: Bearer ' + GH_TOKEN]
    return cmd


def fetch(url):
    """用 curl 抓取,分离 header / body,避免代理返回多段头导致解析错乱。"""
    subprocess.run(_curl_cmd(['-D', HDR_FILE, '-o', BODY_FILE, '-m', '30', url]),
                   capture_output=True)
    body = open(BODY_FILE, encoding='utf-8', errors='replace').read()
    head = open(HDR_FILE, encoding='utf-8', errors='replace').read()
    remaining = reset = None
    for line in head.splitlines():
        low = line.lower()
        if low.startswith('x-ratelimit-remaining:'):
            try:
                remaining = int(line.split(':', 1)[1].strip())
            except Exception:
                pass
        elif low.startswith('x-ratelimit-reset:'):
            try:
                reset = int(line.split(':', 1)[1].strip())
            except Exception:
                pass
    return body, remaining, reset


def fetch_rest(full):
    """单仓库 REST 查询（-L 跟随改名重定向），补搜索接口的漏。
    搜索 API 搜不到 fork 与已改名仓库，REST 端点两者都能拿到。
    返回 (star, fork, err)；err 为 None 表示成功。"""
    url = 'https://api.github.com/repos/' + urllib.parse.quote(full)
    for _ in range(4):
        subprocess.run(_curl_cmd(['-sL', '-D', HDR_FILE, '-o', BODY_FILE, '-m', '20',
                                  '-H', 'Accept: application/vnd.github+json', url]),
                       capture_output=True)
        body = open(BODY_FILE, encoding='utf-8', errors='replace').read()
        head = open(HDR_FILE, encoding='utf-8', errors='replace').read()
        reset = None
        for line in head.splitlines():
            if line.lower().startswith('x-ratelimit-reset:'):
                try:
                    reset = int(line.split(':', 1)[1].strip())
                except Exception:
                    pass
        try:
            d = json.loads(body)
        except Exception:
            d = {}
        if d.get('stargazers_count') is not None:
            return d['stargazers_count'], d.get('forks_count', 0), None
        low = str(d.get('message', '')).lower()
        if 'rate limit' in low:
            wait = max(reset - int(time.time()), 0) + 3 if reset else 65
            time.sleep(min(wait, 400))
            continue
        if 'not found' in low or e404(head):
            return None, None, 'not found'
        time.sleep(5)
    return None, None, 'error'


def e404(head):
    """curl -D 头部里是否 404/410。"""
    first = head.splitlines()[0] if head.splitlines() else ''
    return ' 404' in first or ' 410' in first


def write_html(stats, repos):
    """把快照写回 projects.html 与 data/gh_stats.json，原子替换；合并已有数据，绝不缩减。"""
    html = open(HTML_FILE, encoding='utf-8').read()
    i = html.find(MARK_START)
    j = html.find(MARK_END)
    if i < 0 or j < 0 or j <= i:
        raise RuntimeError('projects.html 中找不到 HG_STATS 标记,拒绝写入')
    try:
        old = json.loads(html[i + len(MARK_START):j].strip())
        if isinstance(old, dict):
            merged = dict(old)
            merged.update(stats)   # 新抓取值覆盖旧值，旧快照中本次没抓到的条目保留
            stats = merged
    except Exception:
        pass
    payload = json.dumps(stats, separators=(',', ':'), ensure_ascii=False)
    new_html = html[:i + len(MARK_START)] + payload + html[j:]
    tmp = HTML_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='') as f:
        f.write(new_html)
    os.replace(tmp, HTML_FILE)
    # 同时落盘到 data/gh_stats.json：Docker 里 data/ 是挂载卷，容器重建后排行榜数据不丢
    try:
        atomic_json(STATS_JSON, stats)
    except Exception as e:
        log('gh_stats.json 落盘失败: %r' % e)
    log('写回完成: 快照 %d 个仓库,清单 %d 个' % (len(stats), len(repos)))


def repos_for_issues(spec):
    """按期数解析 md，返回这些期的 GitHub 仓库列表。

    spec 形如 '128' 或 '125-128' 或 '125,127,128'。
    复用 issue_stats 的解析逻辑，避免规则漂移。
    """
    try:
        import issue_stats as ist
    except ImportError:
        sys.path.insert(0, HERE)
        import issue_stats as ist
    want = set()
    for part in spec.split(','):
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
    files = ist.md_files()
    repos = []
    for num in sorted(want, reverse=True):
        if num not in files:
            continue
        for r in ist.parse_issue(num, files[num]):
            if r['repo'] and r['repo'] not in repos:
                repos.append(r['repo'])
    return repos


def main():
    argv = sys.argv[1:]
    force = '--force' in argv
    issues = None
    if '--issues' in argv:
        i = argv.index('--issues')
        if i + 1 < len(argv):
            issues = argv[i + 1]
    all_repos = json.load(open(REPOS_FILE, encoding='utf-8'))
    repos = all_repos
    if issues:
        subset = repos_for_issues(issues)
        if not subset:
            log('指定期数未解析出仓库，已终止')
            return
        log('按期抓取 %s：解析出 %d 个仓库' % (issues, len(subset)))
        repos = subset   # 仅缩小本次抓取范围；stats 仍以全量持久快照为基础，绝不覆盖清空
        force = False
    stats = load_stats()
    # --force 表示强制重抓全部，但不再清空旧快照：失败仓库保留旧值，避免半途中断导致数据倒退
    todo = list(repos) if force else [r for r in repos if r.lower() not in stats]
    log('仓库清单 %d,已抓 %d,待抓 %d' % (len(all_repos), len(stats), len(todo)))

    start = time.time()
    for i in range(0, len(todo), BATCH):
        chunk = todo[i:i + BATCH]
        q = ' '.join('repo:' + r for r in chunk) + ' fork:true'   # 搜索默认不返回 fork，需显式包含
        url = 'https://api.github.com/search/repositories?q=' + urllib.parse.quote(q) + '&per_page=100'
        ok = False
        for attempt in range(8):
            body, remaining, reset = fetch(url)
            try:
                data = json.loads(body)
            except Exception:
                data = {}
            msg = str(data.get('message', ''))
            low = msg.lower()
            if 'rate limit' in low:
                wait = max(reset - int(time.time()), 0) + 3 if reset else 65
                log('触发限流,等待 %d 秒' % wait)
                time.sleep(min(wait, 400))
                continue
            if 'secondary rate' in low:
                log('触发次级限流,等待 90 秒')
                time.sleep(90)
                continue
            if data.get('total_count') is not None:
                for item in data.get('items', []):
                    name = (item.get('full_name') or '').lower()
                    if name:
                        stats[name] = [item.get('stargazers_count', 0), item.get('forks_count', 0)]
                ok = True
                if remaining is not None and remaining <= 2 and reset:
                    wait = max(reset - int(time.time()), 0) + 3
                    if wait > 0:
                        log('配额将尽,等待 %d 秒' % wait)
                        time.sleep(min(wait, 400))
                break
            # 仓库改名/删除会让 repo: 限定符失效，整批 422；重试无意义，交给 REST 补抓
            if 'validation failed' in low:
                log('第 %d 批含失效仓库名,跳过(稍后 REST 补抓)' % (i // BATCH))
                break
            log('第 %d 批返回异常: %s' % (i // BATCH, msg[:120]))
            time.sleep(20)
        if not ok:
            log('第 %d 批重试 8 次仍失败,跳过' % (i // BATCH))
        atomic_json(PROGRESS_FILE, stats)
        if (i // BATCH) % 10 == 0:
            log('进度 %d/%d,快照 %d,已用 %d 秒' %
                (i + len(chunk), len(todo), len(stats), round(time.time() - start)))
        time.sleep(DELAY)

    json.dump(stats, open(PROGRESS_FILE, 'w', encoding='utf-8'), separators=(',', ':'))
    missing = [r for r in repos if r.lower() not in stats]
    log('抓取结束: 快照 %d,缺失 %d,耗时 %d 秒' %
        (len(stats), len(missing), round(time.time() - start)))
    if missing:
        log('缺失示例: %s' % ', '.join(missing[:10]))
        # 搜索接口拿不到 fork 与被改名/转移的仓库，用 REST 单查补漏
        if len(missing) <= 120:
            log('REST 补抓 %d 个缺失仓库' % len(missing))
            fixed = 0
            for full in missing:
                star, fork, err = fetch_rest(full)
                if star is not None:
                    stats[full.lower()] = [star, fork]
                    fixed += 1
                else:
                    log('  补抓失败 %s (%s)' % (full, err))
                time.sleep(1.2)
            atomic_json(PROGRESS_FILE, stats)
            log('REST 补抓完成: 成功 %d / %d' % (fixed, len(missing)))
            missing = [r for r in repos if r.lower() not in stats]
            if missing:
                log('补抓后仍缺失 %d: %s' % (len(missing), ', '.join(missing[:10])))
    if stats and (issues or len(stats) >= len(all_repos) * 0.9):
        # 按期同步：stats 以全量持久快照为基础合并，写回不会清空其他期数据
        write_html(stats, all_repos)
    else:
        log('快照无数据或全量覆盖率不足 90%%,跳过写回(保留页面现有数据)')


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        log('ERROR', repr(e))
        sys.exit(1)
