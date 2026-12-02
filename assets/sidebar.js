/* ===========================================================
   右侧信息栏组件（首页 / 排行榜页共用）
   —— 数据概览 / 排行榜 / 开源盲盒 / 小贴士 / 快捷入口
   —— 吸顶标题条（滚动到顶后逐条落定，顶栏隐藏时一起上移）
   —— 工具弹层 + 盲盒抽屉

   用法：
     HGSidebar.mount(document.getElementById('rightCol'), {
       lang:'zh',
       stats:[{v:'4,305',l:'个项目'}, ...],     // 3 或 4 个
       rank:[{label:'orca', href:'https://github.com/orca',
              stars:142700, starsText:'142.7k', title:'orca · 142700 Stars'}],
       tipsHtml:'…',                            // 小贴士正文（可含 <a>）
       rankHref:'/stars?lang=zh',
       pool:function(){ return [item…] },       // 有则启用盲盒抽屉
       onFav:function(item){…}, isFav:function(key){…},
       base:function(){ return 62; }            // 吸顶基准：顶栏隐藏时返回 0
     })
     之后可 HGSidebar.setData({...}) 局部更新，HGSidebar.sync() 重新对齐吸顶条。
   =========================================================== */
(function (w, d) {
  'use strict';

  /* ---------------- 图标 ---------------- */
  var ICO = {
    ov: '<svg class="tico" viewBox="0 0 20 20" aria-hidden="true"><rect x="2.6" y="10.6" width="3.8" height="6.2" rx="1.2" fill="#9cc7ff"/><rect x="8.1" y="6.6" width="3.8" height="10.2" rx="1.2" fill="#4d97ff"/><rect x="13.6" y="3" width="3.8" height="13.8" rx="1.2" fill="#1e6fe0"/></svg>',
    rank: '<svg class="tico" viewBox="0 0 20 20" aria-hidden="true"><path d="M6.3 2.6h7.4v4.3a3.7 3.7 0 0 1-7.4 0z" fill="#4d97ff"/><path d="M6.3 4.1H3.9v1.2a3.1 3.1 0 0 0 3 3.1M13.7 4.1h2.4v1.2a3.1 3.1 0 0 1-3 3.1" fill="none" stroke="#4d97ff" stroke-width="1.3" stroke-linecap="round"/><path d="M10 10.6v2.4" stroke="#1e6fe0" stroke-width="1.7" stroke-linecap="round"/><path d="M8.2 13h3.6l.6 3H7.6z" fill="#1e6fe0"/></svg>',
    tip: '<svg class="tico" viewBox="0 0 20 20" aria-hidden="true"><path d="M10 2.3a5 5 0 0 0-3 9.1c.4.3.7.8.8 1.3l.1.6h4.2l.1-.6c.1-.5.4-1 .8-1.3a5 5 0 0 0-3-9.1z" fill="#4d97ff"/><path d="M8.6 2.8a5 5 0 0 0-1.2 1.4 4.6 4.6 0 0 1 2.1 7.9c.1.3.2.6.2.9l.1.6h1.6l.1-.6c.1-.5.4-1 .8-1.3a5 5 0 0 0-3.7-8.9z" fill="#9cc7ff"/><rect x="8" y="14.2" width="4" height="1.6" rx=".8" fill="#1e6fe0"/><rect x="8.6" y="16.6" width="2.8" height="1.3" rx=".65" fill="#9cc7ff"/></svg>',
    gift: '<svg viewBox="0 0 20 20" aria-hidden="true"><path d="M10 5.6C7.9 5.6 5.6 4.9 5.6 3.3c0-.85.72-1.5 1.6-1.5 1.8 0 2.8 2.2 2.8 3.8z" fill="none" stroke="#2f6ff0" stroke-width="1.5" stroke-linejoin="round"/><path d="M10 5.6c2.1 0 4.4-.7 4.4-2.3 0-.85-.72-1.5-1.6-1.5-1.8 0-2.8 2.2-2.8 3.8z" fill="none" stroke="#2f6ff0" stroke-width="1.5" stroke-linejoin="round"/><rect x="2.9" y="8.9" width="14.2" height="8.7" rx="1.8" fill="#3b7cf6"/><rect x="1.7" y="5.6" width="16.6" height="3.4" rx="1.3" fill="#8ab8ff"/><rect x="8.7" y="5.6" width="2.6" height="12" fill="#eef5ff" opacity=".95"/></svg>',
    giftPath: '<path d="M10 5.6C7.9 5.6 5.6 4.9 5.6 3.3c0-.85.72-1.5 1.6-1.5 1.8 0 2.8 2.2 2.8 3.8z" fill="none" stroke="#2f6ff0" stroke-width="1.5" stroke-linejoin="round"/><path d="M10 5.6c2.1 0 4.4-.7 4.4-2.3 0-.85-.72-1.5-1.6-1.5-1.8 0-2.8 2.2-2.8 3.8z" fill="none" stroke="#2f6ff0" stroke-width="1.5" stroke-linejoin="round"/><rect x="2.9" y="8.9" width="14.2" height="8.7" rx="1.8" fill="#3b7cf6"/><rect x="1.7" y="5.6" width="16.6" height="3.4" rx="1.3" fill="#8ab8ff"/><rect x="8.7" y="5.6" width="2.6" height="12" fill="#eef5ff" opacity=".95"/>',
    spark: '<svg viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M8 1.6l1.5 3.9 3.9 1.5-3.9 1.5L8 12.4 6.5 8.5 2.6 7l3.9-1.5z"/></svg>',
    gem: '<svg class="tico" viewBox="0 0 20 20" aria-hidden="true"><path d="M4.2 3.4h11.6l2.4 3.8-8.2 9.4L1.8 7.2z" fill="#bcd8ff"/><path d="M10 16.6L1.8 7.2h5.1z" fill="#4d97ff"/><path d="M10 16.6l8.2-9.4h-5.1z" fill="#1e6fe0"/><path d="M6.9 7.2L10 16.6l3.1-9.4z" fill="#7fb4ff"/><path d="M4.2 3.4L6.9 7.2h6.2l2.7-3.8z" fill="#dbeaff"/></svg>',
    gemPath: '<path d="M4.2 3.4h11.6l2.4 3.8-8.2 9.4L1.8 7.2z" fill="#bcd8ff"/><path d="M10 16.6L1.8 7.2h5.1z" fill="#4d97ff"/><path d="M10 16.6l8.2-9.4h-5.1z" fill="#1e6fe0"/><path d="M6.9 7.2L10 16.6l3.1-9.4z" fill="#7fb4ff"/><path d="M4.2 3.4L6.9 7.2h6.2l2.7-3.8z" fill="#dbeaff"/>',
    star: '<svg viewBox="0 0 16 16" fill="currentColor"><path d="M8 1.3l2 4.1 4.5.7-3.2 3.2.8 4.5L8 11.6 3.9 13.8l.8-4.5L1.5 6.1 6 5.4z"/></svg>',
    arrow: '<svg class="rank-arrow" viewBox="0 0 16 16" width="14" height="14" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 3.5L10.5 8 6 12.5"/></svg>',
    nav: '<svg viewBox="0 0 20 20" aria-hidden="true"><defs><linearGradient id="hgNavStar" x1="0" y1="0" x2="1" y2="1"><stop offset="0" stop-color="#7fb4ff"/><stop offset="1" stop-color="#2f6ff0"/></linearGradient></defs><circle cx="10" cy="10" r="8.4" fill="none" stroke="#b9d4ff" stroke-width="1.2"/><path d="M10 3.4l1.55 4.05 4.05 1.55-4.05 1.55L10 14.6 8.45 10.55 4.4 9l4.05-1.55z" fill="url(#hgNavStar)"/></svg>',
    qq: '<svg viewBox="0 0 20 20" aria-hidden="true"><ellipse cx="10" cy="9.1" rx="4.7" ry="5.9" fill="#12b7f5"/><path d="M7.2 4.6c.5-.9 1.3-1.4 2.3-1.4l.55.02c1 .05 1.75.6 2.2 1.4" fill="none" stroke="#0d94cc" stroke-width="1.1" stroke-linecap="round"/><ellipse cx="10" cy="11.2" rx="2.9" ry="3.4" fill="#fff"/><circle cx="8.2" cy="7.6" r="1.25" fill="#fff"/><circle cx="11.8" cy="7.6" r="1.25" fill="#fff"/><circle cx="8.3" cy="7.7" r=".62" fill="#1b1b1b"/><circle cx="11.7" cy="7.7" r=".62" fill="#1b1b1b"/><path d="M8.9 8.8h2.2l-1.1 1.1z" fill="#f7a01c"/><ellipse cx="6.9" cy="14" rx="1.8" ry=".9" fill="#f7a01c"/><ellipse cx="13.1" cy="14" rx="1.8" ry=".9" fill="#f7a01c"/></svg>',
    fav: '<svg viewBox="0 0 20 20" width="13" height="13" fill="none" stroke="currentColor" stroke-width="1.5" stroke-linejoin="round" aria-hidden="true"><path d="M10 2.4l2.4 4.9 5.4.8-3.9 3.8.9 5.4L10 14.7l-4.8 2.6.9-5.4L2.2 8.1l5.4-.8z"/></svg>',
    favOn: '<svg viewBox="0 0 20 20" width="13" height="13" fill="currentColor" aria-hidden="true"><path d="M10 2.4l2.4 4.9 5.4.8-3.9 3.8.9 5.4L10 14.7l-4.8 2.6.9-5.4L2.2 8.1l5.4-.8z"/></svg>'
  };

  /* ---------------- 默认文案（各页可用 cfg.labels 覆盖） ---------------- */
  var DICT = {
    zh: {
      overview: '数据概览', rank: '排行榜', blind: '开源盲盒', draw: '抽一个', tips: '小贴士',
      discover: '发现宝藏', discoverGo: '去看看',
      galaxy: '星云导航', qq: 'QQ 交流群', viewAll: '查看全部榜单', allBoards: '全部榜单',
      blindHint: '从 {n} 个项目里随机抽一个，连续抽不重复',
      lowStar: '只抽低星宝藏（<1000）', lowStarCheck: '只抽低星宝藏',
      again: '换一个', blindFound: '抽到了', favAdd: '收藏', favRemove: '已收藏',
      statsUnit: '个项目', close: '关闭'
    },
    en: {
      overview: 'Overview', rank: 'Leaderboard', blind: 'Blind box', draw: 'Draw', tips: 'Tips',
      discover: 'Hidden gems', discoverGo: 'Explore',
      galaxy: 'Navigator', qq: 'QQ Group', viewAll: 'View all boards', allBoards: 'All boards',
      blindHint: 'Draw one at random from {n} projects, no repeats',
      lowStar: 'Hidden gems only (<1000 stars)', lowStarCheck: 'Low-star only',
      again: 'Another', blindFound: 'You got', favAdd: 'Save', favRemove: 'Saved',
      statsUnit: 'projects', close: 'Close'
    }
  };

  var host = null, cfg = null, cards = [], bars = [], pillsBar = null, moreLinks = null;
  var RANK_VISIBLE = 6;      /* 右栏榜单固定可视 6 条，超出内部滚动 */
  var resizeBound = false;
  var L = DICT.zh;

  function $(id) { return d.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function t(key, vars) {
    var s = (cfg && cfg.labels && cfg.labels[key] != null) ? cfg.labels[key] : (L[key] || '');
    if (vars) for (var k in vars) s = s.split('{' + k + '}').join(vars[k]);
    return s;
  }

  /* ---------------- 结构 ---------------- */
  function discoverHref() {
    if (cfg && cfg.discoverHref) return cfg.discoverHref;
    return '/discover?lang=' + ((cfg && cfg.lang === 'en') ? 'en' : 'zh');
  }

  function markup() {
    var n = (cfg.stats || []).length;
    return ''
      + '<div class="rcard" id="ovCard">'
      + '<h3>' + ICO.ov + '<span>' + esc(t('overview')) + '</span></h3>'
      + (cfg.statsBtn
        ? '<button class="stats-btn" type="button" id="' + esc(cfg.statsBtn.id || '') + '">'
          + esc(cfg.statsBtn.label || '') + '</button>'
        : '')
      + '<div class="stats' + (n === 4 ? ' n4' : '') + '">' + statsHTML() + '</div>'
      + '</div>'
      + '<div class="rcard" id="rankCard">'
      + (cfg.rankHref === null || cfg.rankHref === false
        ? '<h3>' + ICO.rank + '<span>' + esc(t('rank')) + '</span></h3>'
        : '<h3><a class="rank-head" id="rankMore" href="' + esc(cfg.rankHref || '/stars') + '"'
          + ' title="' + esc(t('viewAll')) + '" aria-label="' + esc(t('viewAll')) + '">'
          + ICO.rank + '<span>' + esc(t('rank')) + '</span>'
          + '<span class="rank-more-txt">' + esc(t('allBoards')) + '</span></a></h3>')
      + '<div class="rank" id="rank"></div>'
      + '</div>'
      + '<div class="rcard blind-entry" id="linkCard">'
      + '<h3 class="blind-head" id="toolBlind" role="button" tabindex="0" aria-haspopup="dialog" title="' + esc(t('blind')) + '">'
      + ICO.gift + '<span class="blind-name">' + esc(t('blind')) + '</span>'
      + '<button class="blind-draw" id="blindDraw" type="button">' + ICO.spark + '<span>' + esc(t('draw')) + '</span></button>'
      + '</h3>'
      + '</div>'
      /* 发现宝藏页自己不再挂「发现宝藏」入口（cfg.hideDisc） */
      + (cfg.hideDisc ? '' :
        '<div class="rcard disc-entry" id="discCard">'
        + '<h3><a class="disc-head" id="discLink" href="' + esc(discoverHref()) + '"'
        + ' title="' + esc(t('discover')) + '">'
        + ICO.gem + '<span class="disc-name">' + esc(t('discover')) + '</span>'
        + '<span class="disc-go"><span class="disc-go-txt">' + esc(t('discoverGo')) + '</span></span>'
        + '</a></h3>'
        + '</div>')
      + '<div class="rcard" id="tipCard">'
      + '<h3>' + ICO.tip + '<span>' + esc(t('tips')) + '</span></h3>'
      + '<div class="tips"><div class="tip-data" id="tipData">' + (cfg.tipsHtml || '') + '</div></div>'
      + '</div>'
      + '<div class="link-pills" id="moreLinks">'
      + '<a class="lpill" href="' + esc(cfg.galaxyHref || 'https://www.xygalaxy.com/') + '" target="_blank" rel="noopener" title="' + esc(t('galaxy')) + '">'
      + ICO.nav + '<span>' + esc(t('galaxy')) + '</span></a>'
      + '<a class="lpill" href="' + esc(cfg.qqHref || '#') + '" target="_blank" rel="noopener" title="' + esc(t('qq')) + '">'
      + ICO.qq + '<span>' + esc(t('qq')) + '</span></a>'
      + '</div>';
  }

  function statsHTML() {
    return (cfg.stats || []).map(function (s) {
      return '<div><b>' + esc(s.v) + '</b><span>' + esc(s.l) + '</span></div>';
    }).join('');
  }

  var _rankHTML = null;
  function renderRank() {
    var el = $('rank'); if (!el) return;
    var arr = cfg.rank || [];
    if (!arr.length) { el.innerHTML = ''; el.style.maxHeight = ''; el.classList.remove('scroll'); _rankHTML = ''; return; }
    var max = 0;
    for (var i = 0; i < arr.length; i++) max = Math.max(max, +arr[i].stars || 0);
    var html = arr.map(function (x, i) {
      var pct = max > 0 ? Math.max(4, Math.round((+x.stars || 0) / max * 100)) : 0;
      return '<a href="' + esc(x.href) + '" target="_blank" rel="noopener" title="' + esc(x.title || x.label) + '">'
        + '<div class="top"><span class="nm"><span class="no">' + (i + 1) + '</span>' + esc(x.label) + '</span>'
        /* rankIcon:false → 只显示数值（如点击量），不套 Star 图标 */
        + '<span class="st">' + (cfg.rankIcon === false ? '' : ICO.star) + esc(x.starsText) + '</span></div>'
        + '<div class="rbf"><i style="width:' + pct + '%"></i></div></a>';
    }).join('');
    /* 超过 8 条时：卡片高度仍锁 8 行，列表内部滚动（无滚动条），
       滚到末尾可以看到「查看更多」按钮 */
    if (cfg.rankAll && arr.length > RANK_VISIBLE) {
      html += '<a class="rank-all" href="' + esc(cfg.rankAll) + '"'
        + ' title="' + esc(t('viewAll')) + '" aria-label="' + esc(t('viewAll')) + '">'
        + esc(t('allBoards')) + ICO.arrow + '</a>';
    }
    /* 内容没变就不重写 DOM：切语言/重复 setData 时进度条不会重绘（重绘会闪一下） */
    if (html === _rankHTML) return;
    _rankHTML = html;
    el.innerHTML = html;
    clampRank(el);
  }

  /* 把榜单容器高度锁在「前 RANK_VISIBLE 条」的高度，超出部分内部滚动 */
  function clampRank(el) {
    if (!el) return;
    el.style.maxHeight = '';
    el.classList.remove('scroll');
    var items = el.querySelectorAll('a:not(.rank-all)');
    if (items.length <= RANK_VISIBLE) return;
    var r0 = items[0].getBoundingClientRect();
    var rLast = items[RANK_VISIBLE - 1].getBoundingClientRect();
    var h = Math.round(rLast.bottom - r0.top);
    if (h > 0) { el.style.maxHeight = h + 'px'; el.classList.add('scroll'); }
  }

  function render() {
    if (!host) return;
    var ov = $('ovCard');
    if (ov) {
      var st = ov.querySelector('.stats');
      if (st) {
        st.className = 'stats' + ((cfg.stats || []).length === 4 ? ' n4' : '');
        st.innerHTML = statsHTML();
      }
    }
    var more = $('rankMore');
    if (more) {
      more.href = cfg.rankHref || '/stars';
      more.title = t('viewAll'); more.setAttribute('aria-label', t('viewAll'));
    }
    var tips = $('tipData');
    if (tips) tips.innerHTML = cfg.tipsHtml || '';
    var nm = host.querySelector('.blind-name');
    if (nm) nm.textContent = t('blind');
    var dr = host.querySelector('#blindDraw span');
    if (dr) dr.textContent = t('draw');
    var blindHead = $('toolBlind');
    if (blindHead) blindHead.title = t('blind');
    var discName = host.querySelector('.disc-name');
    if (discName) discName.textContent = t('discover');
    var discGo = host.querySelector('.disc-go-txt');
    if (discGo) discGo.textContent = t('discoverGo');
    var discLink = $('discLink');
    if (discLink) {
      discLink.href = discoverHref();
      discLink.title = t('discover');
    }
    renderRank();
    buildBars();
    updateStack();
  }

  /* ---------------- 吸顶标题条 ---------------- */
  function buildBars() {
    if (!host) return;
    cards = [].slice.call(host.querySelectorAll('.rcard'));
    moreLinks = $('moreLinks');
    /* 卡片数量变化时重建 */
    if (bars.length !== cards.length) {
      bars.forEach(function (b) { if (b.parentNode) b.parentNode.removeChild(b); });
      bars = cards.map(function () {
        var b = d.createElement('div');
        b.className = 'rbar';
        d.body.appendChild(b);
        return b;
      });
    }
    if (!pillsBar) {
      pillsBar = d.createElement('div');
      pillsBar.className = 'rbar rbar-pills';
      d.body.appendChild(pillsBar);
    }
    syncBars();
  }

  function syncBars() {
    if (!host) return;
    cards.forEach(function (c, i) {
      var h3 = c.querySelector(':scope > h3');
      var b = bars[i];
      if (!b) return;
      b.innerHTML = '';
      if (!h3) return;
      var clone = h3.cloneNode(true);
      clone.removeAttribute('id');
      clone.querySelectorAll('[id]').forEach(function (el) { el.removeAttribute('id'); });
      /* 吸顶条右侧专属信息 */
      var tag = c.id;
      if (tag === 'ovCard') {
        var n = (document.querySelector('#ovCard .stats b') || {}).textContent || '0';
        clone.insertAdjacentHTML('beforeend',
          '<span class="bar-extra bar-num"><span data-bar="ov">' + esc(n) + '</span><small>'
          + esc(((cfg.stats || [])[0] || {}).l || t('statsUnit')) + '</small></span>');
      } else if (tag === 'linkCard') {
        clone.innerHTML = '<a class="rank-head" href="#" data-bar="blind">'
          + '<svg class="tico" viewBox="0 0 20 20" aria-hidden="true">' + ICO.giftPath + '</svg>'
          + '<span>' + esc(t('blind')) + '</span>'
          + '<span class="bar-extra bar-blind-tail"><svg class="bar-gift" viewBox="0 0 16 16" fill="currentColor" aria-hidden="true"><path d="M8 1.6l1.5 3.9 3.9 1.5-3.9 1.5L8 12.4 6.5 8.5 2.6 7l3.9-1.5z"/></svg>'
          + '<span>' + esc(t('draw')) + '</span></span></a>';
      } else if (tag === 'tipCard') {
        var icon = clone.querySelector('.tico') ? clone.querySelector('.tico').outerHTML : '';
        var label = t('tips');
        clone.innerHTML = '<a class="rank-head" href="' + esc(cfg.ghHref || 'https://github.com/521xueweihan/HelloGitHub') + '" target="_blank" rel="noopener">'
          + icon + '<span>' + esc(label) + '</span>'
          + '<span class="bar-extra bar-gh">HelloGitHub<svg viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M6.5 3H3v10h10v-3.5M9.5 2.5H13.5v4M13.5 2.5L7.5 8.5"/></svg></span></a>';
      }
      b.appendChild(clone);   /* ← 必须真正塞进吸顶条，否则条子只有底色没有文字 */
    });
    if (moreLinks && pillsBar) {
      pillsBar.innerHTML = [].slice.call(moreLinks.querySelectorAll('.lpill')).map(function (a) {
        var c = a.cloneNode(true); c.className = 'rpill'; c.removeAttribute('id');
        return c.outerHTML;
      }).join('');
    }
  }

  function topBase() {
    if (cfg && typeof cfg.base === 'function') {
      var v = cfg.base();
      if (v === 0 || v === 62) return v;
    }
    var tb = d.querySelector('.topbar');
    if (!tb) return 62;
    return tb.getBoundingClientRect().bottom > 31 ? 62 : 0;
  }

  function updateStack() {
    if (!host || !cards.length) return;
    var show = !!cards[0].offsetParent && w.innerWidth > 1180;
    var base = topBase();
    var colRect = host.getBoundingClientRect();
    var firstRect = cards[0].getBoundingClientRect();
    var h3 = cards[0].querySelector(':scope > h3');
    var h3Rect = h3 ? h3.getBoundingClientRect() : null;
    var hTop = h3Rect ? h3Rect.top - firstRect.top : 16;
    var padTop = 12;
    var titleH = h3Rect ? Math.round(h3Rect.height) : 21;
    var band = padTop * 2 + titleH;
    var tops = cards.map(function (c) { return c.getBoundingClientRect().top; });
    var pillsRect = moreLinks ? moreLinks.getBoundingClientRect() : null;
    var x = Math.round(colRect.left), wid = Math.round(colRect.width);

    bars.forEach(function (b, i) {
      var pin = base + i * band;
      var track = tops[i] + hTop - padTop;
      var on = show && track <= pin + 0.5;
      var y = Math.round(on ? pin : track);
      if (b._h !== band || b._w !== wid) { b.style.height = band + 'px'; b.style.width = wid + 'px'; b._h = band; b._w = wid; }
      if (b._y !== y || b._x !== x) { b.style.transform = 'translate3d(' + x + 'px,' + y + 'px,0)'; b._y = y; b._x = x; }
      if (b.classList.contains('on') !== on) b.classList.toggle('on', on);
      if (b.dataset.on !== String(show)) { b.dataset.on = String(show); b.style.display = show ? 'flex' : 'none'; }
    });

    if (pillsRect && pillsBar) {
      var pH = band;
      var pinP = base + cards.length * band;
      var trackP = Math.round(pillsRect.top);
      var onP = show && trackP <= pinP + 0.5;
      var yP = Math.round(onP ? pinP : trackP);
      if (pillsBar._h !== pH) { pillsBar.style.height = pH + 'px'; pillsBar._h = pH; }
      if (pillsBar._w !== wid) { pillsBar.style.width = wid + 'px'; pillsBar._w = wid; }
      if (pillsBar._y !== yP || pillsBar._x !== x) { pillsBar.style.transform = 'translate3d(' + x + 'px,' + yP + 'px,0)'; pillsBar._y = yP; pillsBar._x = x; }
      if (pillsBar.classList.contains('on') !== onP) pillsBar.classList.toggle('on', onP);
      if (pillsBar.dataset.on !== String(show)) { pillsBar.dataset.on = String(show); pillsBar.style.display = show ? 'grid' : 'none'; }
    }
  }

  /* ---------------- 工具弹层（页内其他工具也可复用） ---------------- */
  var modalEls = null, toolOpen = false, lastFocus = null;

  function ensureModal() {
    if (modalEls && modalEls.mask && d.body.contains(modalEls.mask)) return modalEls;
    var mask = $('toolMask');
    if (!mask) {
      mask = d.createElement('div');
      mask.className = 'tool-mask'; mask.id = 'toolMask'; mask.hidden = true;
      mask.innerHTML = '<div class="tool-modal" role="dialog" aria-modal="true" aria-labelledby="toolTitle">'
        + '<button class="tool-close" id="toolClose" title="' + esc(t('close')) + '" aria-label="' + esc(t('close')) + '"><svg viewBox="0 0 16 16" width="15" height="15" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"><path d="M4 4l8 8M12 4l-8 8"/></svg></button>'
        + '<div class="tool-head"><h2 id="toolTitle"></h2><span id="toolSub"></span></div>'
        + '<div class="tool-body" id="toolBody"></div></div>';
      d.body.appendChild(mask);
    }
    /* 复用页面自带弹层时也要绑一次关闭行为 */
    if (!mask._hgBound) {
      mask._hgBound = true;
      mask.addEventListener('click', function (e) { if (e.target === mask) closeModal(); });
      var cb = mask.querySelector('#toolClose');
      if (cb) cb.addEventListener('click', closeModal);
    }
    modalEls = {
      mask: mask,
      title: d.getElementById('toolTitle'),
      sub: d.getElementById('toolSub'),
      body: d.getElementById('toolBody'),
      close: d.getElementById('toolClose'),
      modal: mask.querySelector('.tool-modal'),
      head: mask.querySelector('.tool-head')
    };
    return modalEls;
  }

  function openModal(title, sub, html, subExtra, modalClass) {
    var m = ensureModal();
    lastFocus = d.activeElement;
    m.title.textContent = title || '';
    m.sub.textContent = sub || '';
    var old = d.getElementById('toolSubExtra'); if (old) old.parentNode.removeChild(old);
    m.head.classList.toggle('with-extra', !!subExtra);
    m.modal.classList.toggle('blind-modal', modalClass === 'blind-modal');
    m.modal.classList.toggle('bare-modal', modalClass === 'bare-modal');
    if (subExtra) m.sub.insertAdjacentHTML('afterend', subExtra);
    m.body.innerHTML = html;
    m.mask.hidden = false; toolOpen = true;
    lockScroll(true);
    if (modalClass === 'bare-modal') { m.body.setAttribute('tabindex', '-1'); m.body.focus(); }
    else if (m.close) m.close.focus();
  }

  function closeModal() {
    var m = ensureModal();
    m.mask.hidden = true; toolOpen = false;
    lockScroll(false);
    if (lastFocus && lastFocus.focus) lastFocus.focus();
  }

  function lockScroll(on) {
    var html = d.documentElement, body = d.body;
    if (on) {
      var sw = w.innerWidth - html.clientWidth;
      body.style.overflow = 'hidden';
      if (sw > 0) body.style.paddingRight = sw + 'px';
    } else {
      body.style.overflow = '';
      body.style.paddingRight = '';
    }
  }

  /* ---------------- 开源盲盒 ---------------- */
  var BOX_KEY = 'hg_box_history', boxHistory = [], boxLow = false;
  try { boxHistory = JSON.parse(localStorage.getItem(BOX_KEY) || '[]') || []; } catch (e) { boxHistory = []; }
  function saveBox() { try { localStorage.setItem(BOX_KEY, JSON.stringify(boxHistory.slice(-40))); } catch (e) { } }

  function giftMarkup() {
    return '<div class="blind-hero">'
      + '<span class="gift-sparkle s1">✦</span><span class="gift-sparkle s2">✦</span>'
      + '<div class="giftbox"><div class="gift-bow l"></div><div class="gift-bow r"></div>'
      + '<div class="gift-body"></div><div class="gift-ribbon"></div><div class="gift-lid"></div></div>'
      + '</div>';
  }

  /* 候选池：函数 / 数组 / 接口地址 三种来源，统一走 Promise */
  var poolCache = null, poolReq = null;
  function loadPool() {
    if (!cfg || !cfg.pool) return Promise.resolve([]);
    if (typeof cfg.pool === 'function') {
      try { return Promise.resolve(cfg.pool() || []); } catch (e) { return Promise.resolve([]); }
    }
    if (typeof cfg.pool !== 'string') return Promise.resolve(cfg.pool);
    if (poolCache) return Promise.resolve(poolCache);
    if (!poolReq) {
      poolReq = (w.fetch ? fetch(cfg.pool) : Promise.reject())
        .then(function (r) { return r.json(); })
        .then(function (data) { poolCache = data || []; return poolCache; })
        .catch(function () { poolCache = []; return poolCache; });
    }
    return poolReq;
  }

  function openBlind(auto) {
    loadPool().then(function (items) {
      if (!items || !items.length) return;
      openBlindWith(items, auto);
    });
  }

  function openBlindWith(items, auto) {
    if (cfg.onDraw) cfg.onDraw();
    var extra = '<label class="sub-check" id="toolSubExtra" title="' + esc(t('lowStar')) + '">'
      + '<input type="checkbox" id="boxLow"' + (boxLow ? ' checked' : '') + '><span>' + esc(t('lowStarCheck')) + '</span></label>';
    openModal(t('blind'), t('blindHint', { n: items.length }),
      '<div class="blind-stage" id="blindStage">' + giftMarkup()
      + '<div class="blind-controls"><button class="draw-btn" id="boxDraw">' + ICO.spark + t('draw') + '</button></div></div>',
      extra, 'blind-modal');
    var bd = $('boxDraw'); if (bd) bd.addEventListener('click', drawBox);
    var bl = $('boxLow'); if (bl) bl.addEventListener('change', function (e) { boxLow = e.target.checked; });
    if (auto) setTimeout(drawBox, 150);
  }

  function drawBox() {
    loadPool().then(drawWith);
  }

  function drawWith(items) {
    if (!items || !items.length) return;
    var use = items.filter(function (x) { return !boxLow || x.low; });
    if (!use.length) use = items.slice();
    var stage = $('blindStage'); if (!stage) return;
    stage.innerHTML = giftMarkup();
    stage.classList.remove('drawing');
    void stage.offsetWidth;
    stage.classList.add('drawing');
    var btn = $('boxDraw') || $('boxAgain'); if (btn) btn.disabled = true;
    setTimeout(function () {
      var cand = use.filter(function (x) { return boxHistory.indexOf(x.k) < 0; });
      if (!cand.length) { boxHistory = []; cand = use; }
      var it = cand[Math.floor(Math.random() * cand.length)];
      boxHistory.push(it.k); saveBox();
      renderBox(it);
    }, 480);
  }

  function renderBox(it) {
    var stage = $('blindStage'); if (!stage) return;
    stage.classList.remove('drawing');
    var faved = !!(cfg.isFav && cfg.isFav(it.k));
    stage.innerHTML = '<div class="blind-card">'
      + '<div class="blind-card-top"></div>'
      + '<div class="reveal-tag">✦ ' + esc(t('blindFound')) + '</div>'
      + '<div class="blind-card-main">'
      + (it.img ? '<img class="blind-thumb" src="' + esc(it.img) + '" alt="" onerror="this.style.display=\'none\'">' : '')
      + '<div><a class="blind-nm" href="' + esc(it.url) + '" target="_blank" rel="noopener">' + esc(it.name) + '</a>'
      + '<div class="blind-badges">' + (it.cat ? '<span class="blind-pill">' + esc(it.cat) + '</span>' : '')
      + '<span class="blind-sub">' + esc(it.meta || '') + '</span></div></div></div>'
      + (it.desc ? '<div class="blind-desc">' + esc(it.desc) + '</div>' : '')
      + '<div class="blind-actions"><button class="draw-btn" id="boxAgain">' + esc(t('again')) + '</button>'
      + (cfg.onFav ? '<button class="ghost-btn' + (faved ? ' on' : '') + '" id="boxFav">' + (faved ? ICO.favOn : ICO.fav) + (faved ? esc(t('favRemove')) : esc(t('favAdd'))) + '</button>' : '')
      + '</div></div>';
    var ag = $('boxAgain'); if (ag) ag.addEventListener('click', drawBox);
    var fv = $('boxFav');
    if (fv) fv.addEventListener('click', function () {
      cfg.onFav(it);
      var on = !!(cfg.isFav && cfg.isFav(it.k));
      fv.classList.toggle('on', on);
      fv.innerHTML = (on ? ICO.favOn : ICO.fav) + (on ? esc(t('favRemove')) : esc(t('favAdd')));
    });
  }

  /* ---------------- 绑定 ---------------- */
  function bind() {
    var blindHead = $('toolBlind');
    if (blindHead) {
      blindHead.addEventListener('click', function (e) {
        if (e.target.closest('#blindDraw')) return;
        openBlind(false);
      });
      blindHead.addEventListener('keydown', function (e) {
        if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); openBlind(false); }
      });
    }
    var bd = $('blindDraw');
    if (bd) bd.addEventListener('click', function (e) { e.preventDefault(); e.stopPropagation(); openBlind(true); });
    /* 吸顶条里的盲盒入口（动态克隆，用委托） */
    if (!bind._delegated) {
      bind._delegated = true;
      d.addEventListener('click', function (e) {
        if (e.target.closest && e.target.closest('.rbar .rank-head[data-bar="blind"]')) {
          e.preventDefault(); openBlind(false);
        }
      });
      d.addEventListener('keydown', function (e) {
        if (toolOpen && e.key === 'Escape') closeModal();
      });
      var tick = false;
      w.addEventListener('scroll', function () {
        if (tick) return;
        tick = true;
        w.requestAnimationFrame(function () { tick = false; updateStack(); });
      }, { passive: true });
      w.addEventListener('resize', function () { updateStack(); });
    }
  }

  /* ---------------- 对外接口 ---------------- */
  /* 重绘整块骨架：换语言时标题/入口/小贴士全部重来。
     只换 render() 里的数据区是不够的——卡片标题、盲盒/宝藏入口、
     导航与 QQ 胶囊都写死在 markup() 里，必须整块重画。 */
  function paint() {
    if (!host) return;
    host.innerHTML = markup();
    _rankHTML = null;      /* DOM 已重建，缓存失效，否则 renderRank 会以为内容没变而跳过渲染 */
    bind();
    render();
  }

  function mount(el, conf) {
    if (!el) return null;
    host = el; cfg = conf || {};
    L = DICT[cfg.lang === 'en' ? 'en' : 'zh'];
    paint();
    if (typeof cfg.pool === 'string') loadPool();   /* 预热候选池，点开即可抽 */
    if (!resizeBound) {
      resizeBound = true;
      w.addEventListener('resize', function () {
        var r = $('rank');
        if (r) clampRank(r);
        updateStack();
      });
    }
    return API;
  }

  function setData(conf) {
    if (!cfg) return;
    var was = cfg.lang === 'en' ? 'en' : 'zh';
    for (var k in conf) if (Object.prototype.hasOwnProperty.call(conf, k)) cfg[k] = conf[k];
    var now = cfg.lang === 'en' ? 'en' : 'zh';
    L = DICT[now];
    /* 语言变了：整块重绘（否则标题停在旧语言，只有数据区跟着变） */
    if (now !== was) { paint(); return; }
    render();
  }

  var API = {
    mount: mount,
    setData: setData,
    sync: updateStack,
    openModal: openModal,
    closeModal: closeModal,
    openBlind: openBlind,
    isModalOpen: function () { return toolOpen; }
  };
  w.HGSidebar = API;
})(window, document);
