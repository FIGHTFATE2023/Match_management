/* 每个榜单独立收起，标题和控制按钮始终可见。 */
(() => {
  let locatedHash = '', clearHighlight = null, cleanupTimer = null;
  function locatePoints() {
    if (!location.hash || locatedHash === location.hash) return;
    let id;
    try { id = decodeURIComponent(location.hash.slice(1)); } catch (_) { return; }
    const destination = document.getElementById(id);
    if (!destination || !destination.closest('#event-runtime')) return;
    let target = id === 'player-standings' ? destination.querySelector('[data-current-player], [data-points-empty]') || destination : destination;
    if (id === 'team-standings') {
      const rows = [...destination.querySelectorAll('[data-current-team]')];
      target = rows.filter(row => row.dataset.stageState === 'active').pop() || rows.pop() || destination.querySelector('[data-team-points-empty]') || destination;
    }
    window.EventSections?.reveal(target);
    // 打开目标及其祖先榜单，保留其他区块的折叠状态。
    document.querySelectorAll('[data-standings-toggle]').forEach(button => {
      const body = document.getElementById(button.getAttribute('aria-controls'));
      if (body && (body === target || body.contains(target))) {
        body.hidden = false;
        button.setAttribute('aria-expanded','true');
        button.setAttribute('aria-label','收起' + button.dataset.toggleLabel);
      }
    });
    for (let node = target.parentElement; node; node = node.parentElement) {
      if (node.tagName === 'DETAILS') node.open = true;
    }
    clearHighlight?.();
    const highlightClass = target.tagName === 'TR' ? 'standings-located-row' : 'standings-located';
    target.classList.add(highlightClass);
    target.setAttribute('data-standings-location','');
    target.setAttribute('tabindex','-1');
    target.focus({preventScroll:true});
    target.scrollIntoView({block:'center',inline:'nearest',behavior:'auto'});
    locatedHash = location.hash;
    clearHighlight = () => {
      clearTimeout(cleanupTimer);
      target.classList.remove(highlightClass);
      clearHighlight = null;
    };
    cleanupTimer = setTimeout(clearHighlight,1100);
  }
  const queueLocation = () => requestAnimationFrame(locatePoints);
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded',queueLocation,{once:true});
  else queueLocation();
  window.addEventListener('hashchange',() => { locatedHash = ''; queueLocation(); });
  document.addEventListener('partial-updated',queueLocation);
  document.addEventListener('click', event => {
    const detail = event.target.closest('[data-table-details]');
    if (detail) {
      const table = document.getElementById(detail.dataset.tableDetails);
      if (!table) return;
      const expanded = table.classList.toggle('show-details');
      detail.setAttribute('aria-expanded',String(expanded));
      detail.textContent = expanded ? '收起详细统计' : '显示详细统计';
      return;
    }
    const button = event.target.closest('[data-standings-toggle]');
    if (!button) return;
    const body = document.getElementById(button.getAttribute('aria-controls'));
    if (!body) return;
    const expanded = body.hidden;
    body.hidden = !expanded;
    button.setAttribute('aria-expanded', String(expanded));
    button.setAttribute('aria-label', (expanded ? '收起' : '展开') + button.dataset.toggleLabel);
  });
})();
