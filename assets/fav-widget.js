/* ===========================================================
   顶栏「我的收藏」组件（首页 / 详情页 / 排行榜页共用）
   用法：<link rel="stylesheet" href="assets/fav-widget.css">
         <script src="assets/fav-widget.js"></script>
   组件会自动把按钮插到「切换主题」按钮左侧。
   对外：window.FavWidget
     all()       -> 收藏数据对象（引用，页面可直接读写后调 refresh）
     count() has(key) toggle(entry,key) remove(key) clear()
     refresh()   重新渲染面板
     syncLang()  语言切换后刷新文案
     onChange(fn) 订阅变化 fn(kind,key)
   数据存 localStorage: hg_favs = { key: {url,name,cat,issue,img,tag,desc,stars,t} }
   =========================================================== */
(function (w, d) {
  'use strict';
  var KEY = 'hg_favs';
  var store = {};
  try { store = JSON.parse(localStorage.getItem(KEY) || '{}') || {}; } catch (e) { store = {}; }

  var STR = {
    zh: {
      title: '我的收藏', search: '搜索收藏',
      total: '共 {n} 个收藏', results: '{n} 个结果',
      empty: '还没有收藏', emptyHint: '在项目卡片上点星标，就会收进这里',
      noMatch: '没有匹配的收藏', noMatchHint: '换个关键词试试',
      remove: '取消收藏', issue: '第 {n} 期',
      justNow: '刚刚', hour: '{n} 小时前', yesterday: '昨天',
      day: '{n} 天前', week: '{n} 周前', month: '{n} 个月前'
    },
    en: {
      title: 'My favorites', search: 'Search favorites',
      total: '{n} saved', results: '{n} results',
      empty: 'No favorites yet', emptyHint: 'Star a project to save it here',
      noMatch: 'No matches', noMatchHint: 'Try another keyword',
      remove: 'Remove', issue: 'Issue {n}',
      justNow: 'Just now', hour: '{n}h ago', yesterday: 'Yesterday',
      day: '{n}d ago', week: '{n}w ago', month: '{n}mo ago'
    }
  };
  function lang() {
    try {
      var l = localStorage.getItem('hg-lang');
      if (l) return String(l).indexOf('en') === 0 ? 'en' : 'zh';
    } catch (e) { }
    return String(d.documentElement.lang || 'zh').toLowerCase().indexOf('en') === 0 ? 'en' : 'zh';
  }
  function t(k) { var m = STR[lang()] || STR.zh; return m[k] || STR.zh[k] || k; }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function save() { try { localStorage.setItem(KEY, JSON.stringify(store)); } catch (e) { } }

  var subs = [];
  function emit(kind, key) {
    for (var i = 0; i < subs.length; i++) { try { subs[i](kind, key); } catch (e) { } }
    try { d.dispatchEvent(new CustomEvent('favchange', { detail: { kind: kind, key: key, store: store } })); } catch (e) { }
  }

  function count() { return Object.keys(store).length; }
  function has(k) { return !!store[k]; }
  function remove(k) { if (!store[k]) return; delete store[k]; save(); emit('remove', k); render(); }
  function clear() { store = wipe(store); save(); emit('clear', ''); render(); }
  function wipe(o) { for (var k in o) { if (Object.prototype.hasOwnProperty.call(o, k)) delete o[k]; } return o; }
  /* 原地清空，保证外部持有的引用（各页 FAVS）始终有效 */
  function toggle(entry, key) {
    var added = !store[key];
    if (added) {
      var e = {}, c = entry || {};
      for (var p in c) { if (Object.prototype.hasOwnProperty.call(c, p)) e[p] = c[p]; }
      if (!e.t) e.t = Date.now();           /* 收藏时间：列表按它倒序 */
      store[key] = e;
    } else delete store[key];
    save(); emit(added ? 'add' : 'remove', key); render();
    return added;
  }

  /* 站内已归档图标（/data/icons/…、/api/icon?…）直接用，其余走按需生成接口 */
  function iconSrc(f) {
    var u = (f && (f.img || f.url)) || '';
    if (!u) return '';
    if (/^(data:|blob:)/i.test(u)) return u;
    if (u.charAt(0) === '/') return u;
    if (/(^|\/)api\/icon/i.test(u)) return u;
    try {
      if (location.protocol === 'file:') return u;
      return 'api/icon?url=' + encodeURIComponent(u) + '&v=3';
    } catch (e) { return u; }
  }

  var STAR_SVG = '<svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true">'
    + '<path d="M8 1.3l2 4.1 4.5.7-3.2 3.2.8 4.5L8 11.6 3.9 13.8l.8-4.5L1.5 6.1 6 5.4z"/></svg>';
  var X_SVG = '<svg viewBox="0 0 12 12" fill="none" stroke="currentColor" stroke-width="1.6" stroke-linecap="round">'
    + '<path d="M2.4 2.4l7.2 7.2M9.6 2.4L2.4 9.6"/></svg>';
  var MAG_SVG = '<svg class="fw-mag" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round" aria-hidden="true">'
    + '<circle cx="7" cy="7" r="4.6"/><path d="M10.4 10.4L14 14"/></svg>';
  var RING_STAR = '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round">'
    + '<path d="M10 3l2.2 4.5 5 .7-3.6 3.5.8 5L10 14.4 5.6 16.7l.8-5L2.8 8.2l5-.7z"/></svg>';
  var RING_MAG = '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linecap="round">'
    + '<circle cx="9" cy="9" r="5.4"/><path d="M13.2 13.2L17 17"/></svg>';

  /* ---------- 时间：相对可读（3 天前 / 昨天 / 1 周前） ---------- */
  function ago(ts) {
    if (!ts) return '';
    var diff = Date.now() - ts;
    if (!isFinite(diff) || diff < 0) return t('justNow');
    var h = 36e5, day = 864e5;
    if (diff < h) return t('justNow');
    if (diff < day) return t('hour').replace('{n}', Math.floor(diff / h));
    if (diff < 2 * day) return t('yesterday');
    if (diff < 7 * day) return t('day').replace('{n}', Math.floor(diff / day));
    if (diff < 30 * day) return t('week').replace('{n}', Math.floor(diff / (7 * day)));
    return t('month').replace('{n}', Math.floor(diff / (30 * day)));
  }

  /* ---------- 缩略图：图 + 首字母兜底（同名永远同色） ---------- */
  function hue(s) {
    var n = 0;
    for (var i = 0; i < s.length; i++) n += s.charCodeAt(i);
    return n % 5 + 1;
  }
  function thumbHTML(f, name) {
    var letter = String(name || '?').trim().charAt(0).toUpperCase() || '?';
    var src = iconSrc(f);
    return '<span class="fw-thumb fw-t' + hue(String(name || '')) + '">' + esc(letter)
      + (src ? '<img src="' + esc(src) + '" alt="" loading="lazy" onerror="this.remove()">' : '')
      + '</span>';
  }

  function itemHTML(k) {
    var f = store[k] || {};
    var name = f.name || k;
    /* 早期版本把简介拆成「首句 tag + 余下 desc」存过，这里无损拼回去 */
    var desc = (f.tag ? f.tag : '') + (f.desc || '');
    var bits = [];
    if (f.cat) bits.push(esc(f.cat));
    if (f.issue) bits.push(esc(t('issue').replace('{n}', f.issue)));
    var ml = bits.join(' · ');
    if (f.stars) ml += (ml ? ' · ' : '') + '<span class="fw-star">' + STAR_SVG + esc(f.stars) + '</span>';
    var agoTxt = ago(f.t);

    return '<div class="fw-row">'
      + '<a class="fw-item" href="' + esc(f.url || '#') + '"'
        + (f.url ? ' target="_blank" rel="noopener"' : '') + ' data-k="' + esc(k) + '">'
        + thumbHTML(f, name)
        + '<span class="fw-info">'
          + '<span class="fw-name">' + esc(name) + '</span>'
          + (desc ? '<span class="fw-desc">' + esc(desc) + '</span>' : '')
          + '<span class="fw-meta">'
            + '<span class="fw-ml">' + ml + '</span>'
            + (agoTxt ? '<span class="fw-mr">' + esc(agoTxt) + '</span>' : '')
          + '</span>'
        + '</span>'
      + '</a>'
      + '<button class="fw-rm" type="button" data-rm="' + esc(k) + '" title="' + esc(t('remove'))
      + '" aria-label="' + esc(t('remove')) + '">' + X_SVG + '</button>'
      + '</div>';
  }

  function emptyHTML() {
    return '<div class="fw-empty"><span class="ring">' + RING_STAR + '</span>'
      + '<p>' + esc(t('empty')) + '</p><small>' + esc(t('emptyHint')) + '</small></div>';
  }
  function noMatchHTML() {
    return '<div class="fw-empty compact"><span class="ring">' + RING_MAG + '</span>'
      + '<p>' + esc(t('noMatch')) + '</p><small>' + esc(t('noMatchHint')) + '</small></div>';
  }

  /* 只给真被截断的概括 / 简介挂原生 title —— tooltip 不受列表 overflow 裁剪 */
  function measure() {
    if (!list) return;
    var els = list.querySelectorAll('.fw-desc');
    for (var i = 0; i < els.length; i++) {
      var el = els[i];
      var cut = el.scrollWidth > el.clientWidth + 1 || el.scrollHeight > el.clientHeight + 1;
      if (cut) {
        if (el.getAttribute('title') !== el.textContent) el.title = el.textContent;
      } else if (el.hasAttribute('title')) {
        el.removeAttribute('title');
      }
    }
  }

  function bindRows() {
    if (!list) return;
    Array.prototype.forEach.call(list.querySelectorAll('[data-rm]'), function (b) {
      b.addEventListener('click', function (ev) {
        ev.preventDefault();
        ev.stopPropagation();
        var k = b.getAttribute('data-rm');
        var row = b.parentNode;
        if (!row) { remove(k); return; }
        row.classList.add('leaving');
        row.style.height = row.offsetHeight + 'px';
        setTimeout(function () {
          row.style.transition = 'height .18s ease,opacity .12s ease,padding .18s ease,margin .18s ease';
          row.style.overflow = 'hidden';
          row.style.height = '0px';
          row.style.marginTop = '0px';
          row.style.paddingTop = '0px';
          row.style.paddingBottom = '0px';
          setTimeout(function () { remove(k); }, 180);
        }, 60);
      });
    });
  }

  var wrap, btn, pop, list, input, sub;
  var q = '';          /* 当前搜索词（小写） */
  var opened = false;

  function label() {
    if (!btn) return;
    btn.title = t('title');
    btn.setAttribute('aria-label', t('title'));
    if (input) {
      input.placeholder = t('search');
      input.setAttribute('aria-label', t('search'));
    }
  }

  /* 命中范围：项目名 / 概括 / 简介 / 分类，全小写包含匹配 */
  function hit(f) {
    if (!q) return true;
    var hay = ((f.name || '') + ' ' + (f.desc || '') + ' ' + (f.cat || '')).toLowerCase();
    return hay.indexOf(q) > -1;
  }

  function render() {
    if (!list) return;
    var all = Object.keys(store);
    var total = all.length;

    /* 后收藏的在上；没有 t 的老数据沉到末尾（sort 稳定，保持原有相对顺序） */
    var ks = all.filter(function (k) { return hit(store[k] || {}); })
      .sort(function (a, b) { return ((store[b] || {}).t || 0) - ((store[a] || {}).t || 0); });

    if (sub) {
      sub.textContent = total && q
        ? t('results').replace('{n}', ks.length)
        : t('total').replace('{n}', total);
    }

    if (!total) {
      list.innerHTML = emptyHTML();
      list.classList.remove('scrollable');
      return;
    }
    if (!ks.length) {
      list.innerHTML = noMatchHTML();
      list.classList.remove('scrollable');
      return;
    }

    list.innerHTML = ks.map(itemHTML).join('');
    measure();
    bindRows();
    list.classList.toggle('scrollable', list.scrollHeight > list.clientHeight + 1);
  }

  function open(f) {
    if (!pop) return;
    var show = f === undefined ? !opened : !!f;
    if (show) {
      /* 每次打开都从干净状态开始，避免上次关键词把列表滤空 */
      if (q || (input && input.value)) { q = ''; if (input) input.value = ''; }
      opened = true;
      render();
      pop.hidden = false;
      btn.setAttribute('aria-expanded', 'true');
      /* 面板默认居中在按钮正下方；窄屏时夹在视口内，不让它撑出横向滚动条。
         要点：① 可用宽度取 documentElement.clientWidth（已扣掉纵向滚动条），
               用 innerWidth 会把右边界算进滚动条区域，正是横向滚动条的成因；
               ② 位置按 btn 的 rect + 面板 offsetWidth 解析计算，不依赖上一次的内联
               transform，重复打开也不会残留旧偏移。 */
      var pad = 8;
      var vw = d.documentElement.clientWidth || w.innerWidth;
      pop.style.maxWidth = Math.max(160, vw - pad * 2) + 'px';
      var pw = pop.offsetWidth;
      var br = btn.getBoundingClientRect();
      var want = br.left + br.width / 2 - pw / 2;   /* 居中时面板左边缘（视口坐标） */
      if (want + pw > vw - pad) want = vw - pad - pw;
      if (want < pad) want = pad;
      var dx = Math.round(want - (br.left + br.width / 2 - pw / 2));
      pop.style.transform = dx ? 'translateX(calc(-50% + ' + dx + 'px))' : 'translateX(-50%)';
      pop.classList.toggle('fw-shift', !!dx);
    } else {
      opened = false;
      pop.hidden = true;
      /* 清掉按上次视口算出的内联尺寸 / 偏移，下次打开重新量 */
      pop.style.maxWidth = '';
      pop.style.transform = '';
      pop.classList.remove('fw-shift');
      btn.setAttribute('aria-expanded', 'false');
    }
  }

  function mount() {
    if (wrap) return;
    /* 页面（服务端/静态 HTML）已预渲染骨架时直接复用：
       按钮在首屏 HTML 里就占了位置，F5 刷新不会先留空再插入导致顶栏整排左移 */
    var theme = d.getElementById('theme') || d.getElementById('themeBtn');
    var host = d.querySelector('.topactions .fw-wrap') || d.querySelector('.fw-wrap');
    if (host) {
      /* 保险：万一是旧版脚本插过一份，多余的清掉，只留一个按钮 */
      var allWrap = d.querySelectorAll('.fw-wrap');
      for (var i = allWrap.length - 1; i >= 0; i--) {
        if (allWrap[i] !== host && allWrap[i].parentNode) allWrap[i].parentNode.removeChild(allWrap[i]);
      }
      wrap = host;
      btn = host.querySelector('.fw-btn');
      pop = host.querySelector('.fw-pop');
      list = host.querySelector('.fw-list');
      input = host.querySelector('.fw-input');
      sub = host.querySelector('.fw-sub');
      if (!btn || !pop || !list || !input) {  /* 骨架残缺（旧版结构）：清掉重建成完整结构 */
        host.parentNode && host.parentNode.removeChild(host);
        wrap = btn = pop = list = input = sub = null;
      }
    }
    if (!wrap) {
      wrap = d.createElement('div');
      wrap.className = 'fw-wrap';
      wrap.innerHTML = '<button class="fw-btn" type="button" aria-haspopup="true" aria-expanded="false">'
        + '<svg viewBox="0 0 20 20" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" aria-hidden="true">'
        + '<path d="M10 2.4l2.4 4.9 5.4.8-3.9 3.8.9 5.4L10 14.7l-4.8 2.6.9-5.4L2.2 8.1l5.4-.8z"/></svg></button>'
        + '<div class="fw-pop" hidden><div class="fw-head">'
        + '<label class="fw-search">' + MAG_SVG
        + '<input class="fw-input" type="search" autocomplete="off" spellcheck="false"></label>'
        + '<span class="fw-sub"></span>'
        + '</div><div class="fw-list"></div></div>';
      btn = wrap.querySelector('.fw-btn');
      pop = wrap.querySelector('.fw-pop');
      list = wrap.querySelector('.fw-list');
      input = wrap.querySelector('.fw-input');
      sub = wrap.querySelector('.fw-sub');
      if (theme && theme.parentNode) theme.parentNode.insertBefore(wrap, theme);
      else (d.querySelector('.topactions') || d.body).appendChild(wrap);
    }
    label();

    btn.addEventListener('click', function (e) {
      e.preventDefault(); e.stopPropagation(); open();
    });

    /* 搜索：输入即过滤，无防抖 */
    input.addEventListener('input', function () {
      q = input.value.trim().toLowerCase();
      if (list) list.scrollTop = 0;
      render();
    });
    /* 输入框里按 Esc 只清关键词，不关面板 */
    input.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && input.value) {
        e.stopPropagation();
        input.value = '';
        q = '';
        render();
      }
    });

    d.addEventListener('click', function (e) {
      if (!pop || pop.hidden) return;
      if (wrap.contains(e.target)) return;
      open(false);
    }, true);

    w.addEventListener('resize', function () {
      if (pop && !pop.hidden) { open(false); }
      measure();
    });
    d.addEventListener('keydown', function (e) {
      if (e.key === 'Escape' && pop && !pop.hidden) { open(false); btn.focus(); }
    });

    render();
  }

  w.FavWidget = {
    all: function () { return store; },
    count: count,
    has: has,
    toggle: toggle,
    remove: remove,
    clear: clear,
    refresh: render,
    syncLang: function () { label(); render(); },
    onChange: function (fn) { if (typeof fn === 'function') subs.push(fn); }
  };

  if (d.readyState === 'loading') d.addEventListener('DOMContentLoaded', mount);
  else mount();
})(window, document);
