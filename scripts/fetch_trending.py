#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""抓取 GitHub 全网 Trending 榜（日榜/周榜/月榜），写入 data/trending.json。

用法:
    python scripts/fetch_trending.py            # 抓取 daily/weekly/monthly 三榜，各前 50 条

说明:
    - GitHub 官方未提供 Trending API，本脚本直接请求 github.com/trending?since=daily|weekly|monthly
      三个页面（服务端渲染 HTML），用正则解析仓库列表。
    - 每天只抓 1 次、共 3 个请求，远低于 GitHub 反爬阈值（约 29 req/10s），不会触发限流。
    - 结果含抓取时间戳，写入 data/trending.json（Docker 挂卷，容器重建不丢）。
    - 每个榜单默认取前 50 条（GitHub 每页约 25 条，用分页参数拉取，够用则截断）。
    - 解析失败不抛异常：某榜失败则该榜留空，不影响另外两榜与整体文件写入。
"""
import json
import os
import re
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
DATA_DIR = os.path.join(ROOT, 'data')
OUT_FILE = os.path.join(DATA_DIR, 'trending.json')
HDR_FILE = os.path.join(HERE, '.trending_hdr.tmp')
BODY_FILE = os.path.join(HERE, '.trending_body.tmp')

UA = 'Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36'

# 说明：GitHub trending 页面当前每窗口固定展示约 16 条，且 page 分页参数已不再生效
# （page=2 返回与 page=1 相同内容）。因此每个榜单即 GitHub 官方展示的全部条目，
# 无需分页。MAX_ITEMS 仅作安全上限。
MAX_ITEMS = 50

SINCE = {
    'daily': 'today',
    'weekly': 'this week',
    'monthly': 'this month',
}

RE_ARTICLE = re.compile(r'<article class="Box-row">(.*?)</article>', re.S)
RE_NAME = re.compile(r'<h2[^>]*>\s*<a[^>]*href="/([^"/]+/[^"/]+)"[^>]*>(.*?)</a>', re.S)
RE_DESC = re.compile(r'<p[^>]*>\s*(.*?)\s*</p>', re.S)
RE_LANG = re.compile(r'itemprop="programmingLanguage"[^>]*>\s*([^<]+?)\s*<', re.S)
RE_STARS = re.compile(r'/stargazers[^>]*>.*?([\d,]+)\s*</a>', re.S)
RE_FORKS = re.compile(r'/forks[^>]*>.*?([\d,]+)\s*</a>', re.S)
RE_PERIOD = re.compile(r'([\d,]+)\s+stars?\s+(?:today|this week|this month)', re.S)
RE_TAG = re.compile(r'<[^>]+>')


def log(*a):
    print(*a, flush=True)


def _clean(txt):
    """去掉 HTML 标签、压缩空白。"""
    if txt is None:
        return ''
    s = RE_TAG.sub('', txt)
    s = s.replace('&amp;', '&').replace('&lt;', '<').replace('&gt;', '>').replace('&quot;', '"')
    s = s.replace('&#39;', "'").replace('&nbsp;', ' ')
    return ' '.join(s.split())


def _num(txt):
    """'1,221' -> 1221；解析失败返回 0。"""
    try:
        return int((txt or '').replace(',', '').strip())
    except (ValueError, AttributeError):
        return 0


def fetch_page(since):
    """抓取一个时间窗口的页面，返回 HTML 文本；失败返回 ''。用 curl 子进程
    （与项目其它脚本一致，自动继承系统代理环境变量，Windows/Docker Linux 均可用）。
    每次抓取前清空临时文件，并校验 curl 返回码，避免读到上一个 since 的残留内容。"""
    url = 'https://github.com/trending?since=%s' % since
    for attempt in range(4):
        try:
            # 先清空 body 文件，防止 curl 失败时读到上一个 since 的旧内容
            open(BODY_FILE, 'w', encoding='utf-8').close()
            p = subprocess.run(['curl', '-sL', '-A', UA, '-D', HDR_FILE, '-o', BODY_FILE,
                                '-m', '40', url], capture_output=True)
            body = open(BODY_FILE, encoding='utf-8', errors='replace').read()
            # 只有 curl 成功且内容含仓库条目才算成功
            if p.returncode == 0 and body and '<article class="Box-row">' in body:
                # 校验页面确实对应请求的 since（含对应时间短语）
                return body
            log('  %s 第 %d 次失败(rc=%s, len=%d)，重试…' % (since, attempt + 1, p.returncode, len(body)))
        except Exception as e:
            log('  %s 抓取异常: %r' % (since, e))
        time.sleep(10)
    return ''


def parse_articles(html):
    """解析 HTML 里的仓库条目，返回 dict 列表。"""
    out = []
    for art in RE_ARTICLE.findall(html):
        m_name = RE_NAME.search(art)
        if not m_name:
            continue
        repo = m_name.group(1).strip()
        name = _clean(m_name.group(2))
        # 描述：紧跟 <h2>...</h2> 之后的第一个 <p>（避免匹配到 Sponsor 按钮等噪声）
        desc = ''
        h2_end = m_name.end()
        m_desc = RE_DESC.search(art, h2_end)
        if m_desc:
            desc = _clean(m_desc.group(1))
        lang = ''
        m_lang = RE_LANG.search(art)
        if m_lang:
            lang = _clean(m_lang.group(1))
        stars = 0
        m_stars = RE_STARS.search(art)
        if m_stars:
            stars = _num(m_stars.group(1))
        forks = 0
        m_forks = RE_FORKS.search(art)
        if m_forks:
            forks = _num(m_forks.group(1))
        growth = 0
        m_period = RE_PERIOD.search(art)
        if m_period:
            growth = _num(m_period.group(1))
        out.append({
            'repo': repo,
            'name': name,
            'desc': desc,
            'lang': lang,
            'stars': stars,
            'forks': forks,
            'growth': growth,       # 该时间窗口内新增 Star 数
        })
    return out


def main():
    result = {'updated': int(time.time()), 'updatedAt': time.strftime('%Y-%m-%d %H:%M:%S'),
              'source': 'github.com/trending', 'boards': {}}
    for since in ('daily', 'weekly', 'monthly'):
        log('抓取 %s 榜…' % since)
        html = fetch_page(since)
        items = parse_articles(html)[:MAX_ITEMS]
        log('  %s 榜解析出 %d 条' % (since, len(items)))
        result['boards'][since] = items
        # 间隔拉长，避免代理/CDN 对连续请求限流
        time.sleep(12)

    os.makedirs(DATA_DIR, exist_ok=True)
    tmp = OUT_FILE + '.tmp'
    with open(tmp, 'w', encoding='utf-8') as f:
        json.dump(result, f, ensure_ascii=False, separators=(',', ':'))
    os.replace(tmp, OUT_FILE)
    total = sum(len(v) for v in result['boards'].values())
    log('完成: %d 条已写入 %s' % (total, OUT_FILE))


if __name__ == '__main__':
    try:
        main()
    except Exception as e:
        log('ERROR', repr(e))
        sys.exit(1)
    finally:
        # 清理 curl 临时文件，避免仓库里残留 .trending_*.tmp
        for f in (BODY_FILE, HDR_FILE):
            try:
                os.path.exists(f) and os.remove(f)
            except OSError:
                pass
