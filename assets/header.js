/* ===========================================================
   共用顶部栏脚本：主题切换图标（首页 / 排行榜 / 详情页）
   统一约定（以首页为准）：
     light -> 月亮（表示「点击进入深色」）
     dark  -> 太阳（表示「点击回到浅色」）
   三页都只写 <svg id="themeIcon">，图标内容由本文件负责，避免各写一份走形。
   =========================================================== */
(function () {
  var MOON = '<path d="M13.5 10.2A6 6 0 0 1 5.8 2.5a6 6 0 1 0 7.7 7.7z"/>';
  var SUN = '<circle cx="8" cy="8" r="3.2"/>'
          + '<path d="M8 1v1.4M8 13.6V15M1 8h1.4M13.6 8H15M3.1 3.1l1 1M11.9 11.9l1 1M12.9 3.1l-1 1M4.1 11.9l-1 1"/>';

  /** 把图标画到 <svg id="themeIcon"> 里；dark 为 true 画太阳，否则画月亮 */
  function icon(dark) {
    var el = document.getElementById('themeIcon');
    if (!el) return;
    el.innerHTML = dark ? SUN : MOON;
  }

  /** 按当前 html.dark 状态同步图标 */
  function sync() {
    icon(document.documentElement.classList.contains('dark'));
  }

  window.HGTheme = { icon: icon, sync: sync };

  /* 窄屏占位文案：390px 下搜索框可用宽度只剩约 100px，长占位会被截成「搜索项目名、简」。
     带 data-ph-short 的输入框在窄屏自动换成短文案；首页有自己的 i18n 逻辑，不加该属性即可。 */
  (function () {
    var mq = window.matchMedia('(max-width:560px)');
    function syncPh() {
      var list = document.querySelectorAll('[data-ph-short]');
      for (var i = 0; i < list.length; i++) {
        var el = list[i];
        if (!el.getAttribute('data-ph-long')) el.setAttribute('data-ph-long', el.placeholder);
        el.placeholder = mq.matches ? el.getAttribute('data-ph-short') : el.getAttribute('data-ph-long');
      }
    }
    if (mq.addEventListener) mq.addEventListener('change', syncPh);
    if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', syncPh);
    else syncPh();
  })();
})();
