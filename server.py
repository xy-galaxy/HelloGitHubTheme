#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""HelloGitHubPro 服务端入口（零第三方依赖，仅用 Python 标准库）。

职责:
    1. 托管 projects.html 与 data/offline.js（服务器本地缓存，秒开）。
    2. 启动时若缓存不存在则后台自动抓 GitHub 生成；首次部署无需预置 data/。
    3. 提供 /api/status 查看缓存状态、/api/refresh 手动触发同步。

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
import json
import os
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = os.path.dirname(os.path.abspath(__file__))
DATA = os.path.join(ROOT, 'data')
HTML = os.path.join(ROOT, 'projects.html')
OFFLINE_JS = os.path.join(DATA, 'offline.js')
MANIFEST = os.path.join(DATA, 'manifest.json')
SYNC_LOG = os.path.join(DATA, 'sync.log')
FETCH_SCRIPT = os.path.join(ROOT, 'scripts', 'fetch_offline.py')
PY = sys.executable or 'python3'
SYNC_TOKEN = os.environ.get('SYNC_TOKEN', '')

_lock = threading.Lock()
_state = {'running': False, 'lastResult': '', 'lastRun': 0}


def log(msg):
    line = time.strftime('[%Y-%m-%d %H:%M:%S] ') + str(msg)
    print(line, flush=True)
    try:
        os.makedirs(DATA, exist_ok=True)
        with open(SYNC_LOG, 'a', encoding='utf-8') as f:
            f.write(line + '\n')
    except Exception:
        pass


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

    def work():
        t0 = time.time()
        log('开始同步: ' + ' '.join(cmd))
        try:
            os.makedirs(DATA, exist_ok=True)
            with open(SYNC_LOG, 'a', encoding='utf-8') as lf:
                r = subprocess.run(cmd, cwd=ROOT, stdout=lf, stderr=subprocess.STDOUT)
            msg = '完成' if r.returncode == 0 else '失败(code=%d)' % r.returncode
        except Exception as e:
            msg = '异常: %r' % e
        with _lock:
            _state['running'] = False
            _state['lastResult'] = msg
            _state['lastRun'] = int(time.time())
        log('同步%s，耗时 %d 秒' % (msg, round(time.time() - t0)))

    threading.Thread(target=work, daemon=True).start()
    return True, '同步已启动'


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
        except Exception:
            pass
    return st


class Handler(BaseHTTPRequestHandler):
    server_version = 'HGPro/1.0'

    def _send(self, code, body, content_type, extra=None):
        if isinstance(body, str):
            body = body.encode('utf-8')
        self.send_response(code)
        self.send_header('Content-Type', content_type)
        self.send_header('Content-Length', str(len(body)))
        self.send_header('Cache-Control', 'no-cache')
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _file(self, path, content_type):
        if not os.path.exists(path):
            self._send(404, 'Not Found', 'text/plain; charset=utf-8')
            return
        with open(path, 'rb') as f:
            data = f.read()
        self._send(200, data, content_type)

    def do_GET(self):
        u = urlparse(self.path)
        path = u.path
        if path in ('/', '/projects.html', '/index.html'):
            self._file(HTML, 'text/html; charset=utf-8')
        elif path == '/data/offline.js':
            self._file(OFFLINE_JS, 'application/javascript; charset=utf-8')
        elif path == '/data/manifest.json':
            self._file(MANIFEST, 'application/json; charset=utf-8')
        elif path == '/api/status':
            self._send(200, json.dumps(cache_status(), ensure_ascii=False),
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

    def log_message(self, fmt, *a):
        # 只记录非静态资源请求，避免 access log 刷屏
        if '/data/' not in (a[0] if a else ''):
            super().log_message(fmt, *a)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--host', default='0.0.0.0')
    ap.add_argument('--port', type=int, default=8080)
    ap.add_argument('--no-autosync', action='store_true', help='启动时不自动同步缓存')
    args = ap.parse_args()

    if not os.path.exists(HTML):
        raise SystemExit('找不到 ' + HTML)

    st = cache_status()
    log('服务启动 %s:%d | 缓存状态: %s' % (args.host, args.port,
        '已存在 %sKB (%sh前)' % (st.get('offlineKB'), st.get('offlineAgeHours'))
        if st['hasOffline'] else '不存在，页面首次走在线 GitHub'))

    # 首次部署无缓存 → 后台立即抓；缓存过旧(>6h)也后台刷新
    if not args.no_autosync:
        if not st['hasOffline'] or st.get('offlineAgeHours', 0) > 6:
            run_sync(args=['--if-stale', '6'])

    srv = ThreadingHTTPServer((args.host, args.port), Handler)
    try:
        srv.serve_forever()
    except KeyboardInterrupt:
        log('服务停止')
    finally:
        srv.server_close()


if __name__ == '__main__':
    main()
