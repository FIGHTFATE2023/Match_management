/* 分区与阶段的展示状态属于浏览器；实时数据更新不重置用户选择。 */
(() => {
  const panels = new Map(), stages = new Map();
  const controls = () => [...document.querySelectorAll('[data-stage-switch]')];
  function showPanel(group, id) {
    const available = [...document.querySelectorAll('[data-section-panel]')].filter(p => p.dataset.sectionPanel === group);
    if (!available.some(p => p.id === id)) id = available[0]?.id;
    available.forEach(p => { p.hidden = p.id !== id; });
    panels.set(group,id);
    controls().forEach(control => {
      const scope = document.getElementById(control.dataset.stageSwitch);
      if (scope?.dataset.sectionPanel === group) control.closest('.stage-switch').hidden = scope.id !== id;
    });
    document.querySelectorAll('[data-section-navigation]').forEach(nav => {
      if (nav.dataset.sectionNavigation !== group) return;
      nav.querySelectorAll('a[href^="#"]').forEach(link => {
        if (link.hash === '#' + id) link.setAttribute('aria-current','location');
        else link.removeAttribute('aria-current');
      });
    });
  }
  function selectStage(control, id, persist = false) {
    const scope = document.getElementById(control.dataset.stageSwitch);
    if (!scope) return;
    const available = [...scope.children].filter(p => p.hasAttribute('data-stage-panel'));
    if (id !== 'all' && !available.some(p => p.dataset.stagePanel === id)) {
      id = available.find(p => p.dataset.stageState === 'active')?.dataset.stagePanel || available.find(p => ['prepared','pending'].includes(p.dataset.stageState))?.dataset.stagePanel || available.at(-1)?.dataset.stagePanel || 'all';
    }
    available.forEach(p => { p.hidden = id !== 'all' && p.dataset.stagePanel !== id; });
    control.value = id; stages.set(scope.id,id);
    if (persist) {
      const url = new URL(location.href);
      url.searchParams.set('stage',id);
      history.replaceState(null,'',url.pathname + url.search + url.hash);
    }
  }
  function reveal(target) {
    if (!target) return;
    document.querySelectorAll('[data-anchor-navigation] a[href^="#"]').forEach(link => {
      const destination = document.getElementById(link.hash.slice(1));
      if (destination && (destination === target || destination.contains(target))) link.setAttribute('aria-current','location');
      else link.removeAttribute('aria-current');
    });
    const panel = target.closest('[data-section-panel]');
    if (panel) showPanel(panel.dataset.sectionPanel,panel.id);
    const stage = target.closest('[data-stage-panel]');
    if (stage) {
      controls().filter(c => c.dataset.stageSwitch === stage.parentElement.id).forEach(c => selectStage(c,stage.dataset.stagePanel));
      const toggle = stage.querySelector('[data-standings-toggle]');
      const body = toggle && document.getElementById(toggle.getAttribute('aria-controls'));
      if (body) {
        body.hidden = false; toggle.setAttribute('aria-expanded','true');
        toggle.setAttribute('aria-label','收起' + toggle.dataset.toggleLabel);
      }
    }
    for (let node = target; node; node = node.parentElement) {
      if (node.tagName === 'DETAILS') node.open = true;
    }
  }
  function hashTarget() {
    try { return document.getElementById(decodeURIComponent(location.hash.slice(1))); } catch (_) { return null; }
  }
  const observer = typeof ResizeObserver === 'undefined' ? null : new ResizeObserver(entries => {
    entries.forEach(({target}) => target.closest('#event-runtime')?.style.setProperty('--section-navigation-height',target.getBoundingClientRect().height + 'px'));
  });
  function refresh() {
    document.querySelectorAll('[data-section-navigation]').forEach(nav => showPanel(nav.dataset.sectionNavigation,panels.get(nav.dataset.sectionNavigation)));
    controls().forEach(control => selectStage(control,stages.get(control.dataset.stageSwitch) || new URLSearchParams(location.search).get('stage')));
    observer?.disconnect();
    document.querySelectorAll('.section-toolbar').forEach(bar => observer?.observe(bar));
    document.querySelectorAll('[data-anchor-navigation]').forEach(nav => {
      if (!nav.querySelector('[aria-current]')) nav.querySelector('a')?.setAttribute('aria-current','location');
    });
  }
  document.addEventListener('change',event => {
    if (event.target.matches('[data-stage-switch]')) selectStage(event.target,event.target.value,true);
  });
  document.addEventListener('click',event => {
    const link = event.target.closest('a[href^="#"]');
    if (!link || link.hash.length < 2) return;
    try { reveal(document.getElementById(decodeURIComponent(link.hash.slice(1)))); } catch (_) {}
  });
  window.addEventListener('hashchange',() => reveal(hashTarget()));
  document.addEventListener('partial-updated',refresh);
  window.EventSections = {reveal,refresh};
  refresh(); reveal(hashTarget());
})();
