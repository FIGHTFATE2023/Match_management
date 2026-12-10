/* 返回顶部：页面可滚动且已离开顶端时显示，前后台共用同一份逻辑。 */
(function () {
  'use strict';
  var button = document.getElementById('back-to-top');
  if (!button) return;
  var reduceMotion = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

  function sync() {
    var scrollable = document.documentElement.scrollHeight - window.innerHeight;
    var threshold = Math.max(320, window.innerHeight / 2);
    button.hidden = !(scrollable > 120 && window.scrollY > threshold);
  }

  window.addEventListener('scroll', sync, { passive: true });
  window.addEventListener('resize', sync);
  button.addEventListener('click', function () {
    window.scrollTo({ top: 0, behavior: reduceMotion ? 'auto' : 'smooth' });
  });
  sync();
})();
