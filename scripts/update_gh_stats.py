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
PROGRESS_FILE = os.path.join(HERE, 'stats_progress.json')
HTML_FILE = os.path.join(ROOT, 'projects.html')
HDR_FILE = os.path.join(HERE, '.hdr.tmp')
BODY_FILE = os.path.join(HERE, '.body.tmp')

BATCH = 20
DELAY = 6.5
MARK_START = '/*HG_STATS_START*/'
MARK_END = '/*HG_STATS_END*/'


def log(*a):
    print(*a, flush=True)


def fetch(url):
    """用 curl 抓取,分离 header / body,避免代理返回多段头导致解析错乱。"""
    subprocess.run(['curl', '-s', '-D', HDR_FILE, '-o', BODY_FILE, '-m', '30', url],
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


def write_html(stats, repos):
    """把快照写回 projects.html,原子替换,写坏时保留原文件。"""
    html = open(HTML_FILE, encoding='utf-8').read()
    i = html.find(MARK_START)
    j = html.find(MARK_END)
    if i < 0 or j < 0 or j <= i:
        raise RuntimeError('projects.html 中找不到 HG_STATS 标记,拒绝写入')
    payload = json.dumps(stats, separators=(',', ':'), ensure_ascii=False)
    new_html = html[:i + len(MARK_START)] + payload + html[j:]
    tmp = HTML_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8', newline='') as f:
        f.write(new_html)
    os.replace(tmp, HTML_FILE)
    log('写回完成: 快照 %d 个仓库,清单 %d 个' % (len(stats), len(repos)))


def main():
    force = '--force' in sys.argv[1:]
    repos = json.load(open(REPOS_FILE, encoding='utf-8'))
    stats = {}
    if not force and os.path.exists(PROGRESS_FILE):
        try:
            stats = json.load(open(PROGRESS_FILE, encoding='utf-8'))
        except Exception:
            stats = {}
    todo = repos if force else [r for r in repos if r.lower() not in stats]
    if force:
        stats = {}
    log('仓库清单 %d,已抓 %d,待抓 %d' % (len(repos), len(stats), len(todo)))

    start = time.time()
    for i in range(0, len(todo), BATCH):
        chunk = todo[i:i + BATCH]
        q = ' '.join('repo:' + r for r in chunk)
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
            log('第 %d 批返回异常: %s' % (i // BATCH, msg[:120]))
            time.sleep(20)
        if not ok:
            log('第 %d 批重试 8 次仍失败,跳过' % (i // BATCH))
        json.dump(stats, open(PROGRESS_FILE, 'w', encoding='utf-8'), separators=(',', ':'))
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
    if len(stats) >= len(repos) * 0.9:
        write_html(stats, repos)
    else:
        log('快照覆盖率不足 90%%,跳过写回(保留页面现有数据)')


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        log('ERROR', repr(e))
        sys.exit(1)
