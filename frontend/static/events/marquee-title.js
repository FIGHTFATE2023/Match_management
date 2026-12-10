/* 保留完整名称供指针查看；导航静态省略，赛事卡片自然换行。 */
(() => {
  function describe() {
    document.querySelectorAll('[data-marquee]').forEach(box => {
      const name = box.textContent.trim();
      if (name) box.title = name;
    });
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded',describe);
  else describe();
  document.addEventListener('partial-updated',describe);
})();
