/* 在样式表加载前恢复主题，避免页面跳转时闪回默认配色。 */
(() => {
  const root = document.documentElement;
  const storageKey = 'event-theme';
  const valid = value => value === 'light' || value === 'dark';
  let theme = 'dark';
  try { const saved = localStorage.getItem(storageKey); if (valid(saved)) theme = saved; } catch (_) {}
  function apply(next) {
    theme = valid(next) ? next : 'dark';
    root.dataset.theme = theme;
    document.querySelectorAll('[data-app-theme-color]').forEach(meta => { meta.content = theme === 'light' ? '#ffffff' : '#151c26'; });
    document.querySelectorAll('[data-theme-toggle]').forEach(button => {
      button.setAttribute('aria-checked', String(theme === 'dark'));
      button.title = theme === 'dark' ? '切换到浅色模式' : '切换到深色模式';
    });
  }
  apply(theme);
  function initialize() {
    apply(theme);
    document.querySelectorAll('[data-theme-toggle]').forEach(button => button.addEventListener('click', () => {
      apply(theme === 'dark' ? 'light' : 'dark');
      try { localStorage.setItem(storageKey, theme); } catch (_) {}
    }));
    root.dataset.themeReady = '';
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', initialize, {once:true});
  else initialize();
  window.addEventListener('storage', event => { if (event.key === storageKey) apply(event.newValue); });
})();
