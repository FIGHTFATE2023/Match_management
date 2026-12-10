// 导航状态独立于各页的计分、竞猜和直播同步，不受表单编辑影响。
(() => {
  const root = document.querySelector('#event-runtime');
  const link = root?.querySelector('[data-schedule-link]');
  const dot = link?.querySelector('[data-schedule-live]');
  if (!dot || !root.dataset.revisionUrl) return;
  let revision = Number(root.dataset.revision), reading = false;
  let hidden = dot.hidden, label = link.getAttribute('aria-label');
  function render() {
    if (Number(root.dataset.revision) > revision) return;
    dot.hidden = hidden;
    link.setAttribute('aria-label', label);
  }

  async function synchronize() {
    if (reading || document.hidden) return;
    render();
    reading = true;
    try {
      const response = await fetch(root.dataset.revisionUrl, {credentials:'same-origin',cache:'no-store'});
      if (!response.ok) return;
      const state = await response.json();
      if (Number(state.revision) <= revision) return;
      const url = new URL(link.href, location.href);
      url.searchParams.set('_revision', String(state.revision));
      const page = await fetch(url, {credentials:'same-origin',cache:'no-store'});
      if (!page.ok) return;
      const snapshot = new DOMParser().parseFromString(await page.text(), 'text/html');
      const nextRoot = snapshot.querySelector('#event-runtime');
      const nextLink = nextRoot?.querySelector('[data-schedule-link]');
      const nextDot = nextLink?.querySelector('[data-schedule-live]');
      const nextRevision = Number(nextRoot?.dataset.revision);
      // 不让缓存或迟到的读取覆盖更新的赛事状态；失败后下一轮继续重试。
      if (!nextDot || !Number.isFinite(nextRevision) || nextRevision < Math.max(revision, Number(state.revision), Number(root.dataset.revision))) return;
      hidden = nextDot.hidden;
      label = nextLink.getAttribute('aria-label');
      revision = nextRevision;
      render();
    } catch (_) { /* 网络恢复后继续读取，不影响当前页操作。 */ }
    finally { reading = false; }
  }
  setInterval(synchronize, 2500);
  document.addEventListener('partial-updated', render);
  document.addEventListener('visibilitychange', () => { if (!document.hidden) synchronize(); });
  for (const event of ['focus','pageshow','online']) window.addEventListener(event, synchronize);
  synchronize();
})();
