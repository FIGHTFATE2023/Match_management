(() => {
  const root = document.querySelector('[data-schedule-page], [data-guess-page]');
  if (!root) return;
  const teams = [...document.querySelectorAll('[data-filter="team"] input')];
  const kinds = [...document.querySelectorAll('[data-filter="event"] input')];
  let groupBoxes = [...document.querySelectorAll('[data-filter="group"] input')];
  const search = document.querySelector('#filter-q');
  const count = document.querySelector('#filter-count');
  const mine = document.querySelector('#filter-mine');
  const selection = document.querySelector('#filter-selected');
  const chips = document.querySelector('#filter-chips');
  const empty = document.querySelector('#filter-empty');
  const gameLabel = root.dataset.gameLabel || '项对局';
  const statusButtons = [...(document.querySelectorAll('[data-schedule-status]') || [])];
  const statusLabels = {running:'进行中',pending:'待开始',finished:'已结束'};
  let status = 'all';
  const matchExpansion = new Map();
  const collapsedGroups = new Set();
  const collapsedStages = new Set();
  function setExpanded(button, body, expanded) {
    body.hidden = !expanded;
    button.setAttribute('aria-expanded', String(expanded));
    button.setAttribute('aria-label', (expanded ? '收起' : '展开') + button.dataset.toggleLabel);
  }
  function restoreGroupExpansion() {
    document.querySelectorAll('[data-schedule-group]').forEach(group => {
      setExpanded(group.querySelector('[data-group-toggle]'), group.querySelector('[data-group-body]'), !collapsedGroups.has(group.dataset.groupKey));
    });
  }
  function restoreStageExpansion() {
    document.querySelectorAll('[data-schedule-stage]').forEach(stage => {
      const button = stage.querySelector?.('[data-stage-toggle]'), body = stage.querySelector?.('[data-stage-body]');
      if (button && body) setExpanded(button,body,!collapsedStages.has(stage.dataset.stageKey));
    });
  }
  function selected(boxes) { return new Set(boxes.filter(box => box.checked).map(box => box.value)); }
  const statusOf = state => state === 'running' ? 'running' : ['finished','void','not_required','bye'].includes(state) ? 'finished' : 'pending';
  const matchesStatus = card => status === 'all' || statusOf(card.dataset.state) === status;
  function restoreMatchExpansion() {
    document.querySelectorAll('[data-schedule-match]').forEach(match => {
      const button = match.querySelector('[data-match-toggle]'), body = match.querySelector('[data-match-body]');
      if (!button?.dataset.toggleLabel || !body?.hasAttribute?.('data-match-body')) return;
      const expanded = matchExpansion.get(match.dataset.matchId) ?? match.dataset.state !== 'finished';
      matchExpansion.set(match.dataset.matchId,expanded);
      setExpanded(button,body,expanded);
      const summary = match.querySelector('[data-match-summary]');
      if (summary) summary.hidden = expanded;
    });
  }
  function apply(writeUrl = true) {
    const teamValues = selected(teams), kindValues = selected(kinds), groupValues = selected(groupBoxes);
    const needle = search.value.trim().toLocaleLowerCase();
    statusButtons.forEach(button => button.setAttribute('aria-pressed',String(button.dataset.scheduleStatus === status)));
    if (mine) mine.setAttribute('aria-pressed', String(teamValues.size === 1 && teamValues.has(mine.dataset.entryId)));
    const selectionCount = teamValues.size + kindValues.size + groupValues.size;
    if (selection) selection.textContent = `${selectionCount ? `已选 ${selectionCount} 项` : '全部比赛'}${needle ? ' · 含搜索条件' : ''}`;
    if (chips) {
      chips.replaceChildren();
      const addChip = (text, clear) => {
        const button = document.createElement('button');
        button.type = 'button'; button.className = 'filter-chip';
        button.textContent = text + ' ×'; button.setAttribute('aria-label','移除筛选：' + text);
        button.addEventListener('click', () => { clear(); apply(); search.focus({preventScroll:true}); }); chips.append(button);
      };
      for (const [label, boxes] of [['参赛方',teams],['类别',kinds],['组别',groupBoxes]]) {
        boxes.filter(box => box.checked).forEach(box => addChip(label + '：' + (box.closest('label')?.textContent.trim() || box.value), () => { box.checked = false; }));
      }
      if (needle) addChip('搜索：' + search.value.trim(), () => { search.value = ''; });
      if (status !== 'all') addChip('状态：' + statusLabels[status], () => { status = 'all'; });
    }
    let shown = 0, games = 0, pending = 0, shownGroups = 0, waitingGroups = 0;
    const matchesFilter = card => (!teamValues.size || card.dataset.teams.split(' ').some(value => teamValues.has(value))) &&
      (!kindValues.size || JSON.parse(card.dataset.events).some(value => kindValues.has(value))) &&
      (!needle || card.dataset.search.toLocaleLowerCase().includes(needle));
    const matches = [...document.querySelectorAll('[data-schedule-match]')];
    matches.forEach(match => {
      const inGroup = !groupValues.size || groupValues.has(match.dataset.groupKey);
      let visible = false;
      match.querySelectorAll('[data-schedule-game], [data-schedule-pending]').forEach(card => {
        card.hidden = !inGroup || !matchesFilter(card) || !matchesStatus(card);
        if (!card.hidden) {
          visible = true;
          if (card.hasAttribute('data-schedule-game')) games++; else pending++;
        }
      });
      match.querySelectorAll('[data-schedule-summary]').forEach(card => {
        card.hidden = !inGroup || !matchesFilter(card) || !matchesStatus(card);
      });
      // Terminal matches with no played projects still belong in the complete draw.
      if (!match.querySelector('[data-schedule-game], [data-schedule-pending]')) {
        visible = inGroup && (!teamValues.size || match.dataset.teams.split(' ').some(value => teamValues.has(value))) &&
          !kindValues.size && matchesStatus(match) && (!needle || match.textContent.toLocaleLowerCase().includes(needle));
      }
      match.hidden = !visible;
      if (visible) shown++;
    });
    const groups = [...document.querySelectorAll('[data-schedule-group]')];
    groups.forEach(group => {
      const waiting = group.querySelector('[data-schedule-group-pending]');
      const inGroup = !groupValues.size || groupValues.has(group.dataset.groupKey);
      if (waiting) waiting.hidden = !inGroup || !matchesFilter(waiting) || !['all','pending'].includes(status);
      const visible = inGroup && ((waiting && !waiting.hidden) || [...group.querySelectorAll('[data-schedule-match]')].some(match => !match.hidden));
      group.hidden = !visible;
      if (visible) {
        shownGroups++;
        if (waiting && !waiting.hidden) waitingGroups++;
      }
    });
    document.querySelectorAll('[data-schedule-stage]').forEach(stage => {
      const blocks = [...stage.querySelectorAll('[data-schedule-match]'), ...stage.querySelectorAll('[data-schedule-group]')];
      stage.hidden = blocks.length > 0 && blocks.every(block => block.hidden);
    });
    count.textContent = groups.length
      ? `${shownGroups} / ${groups.length} 组 · ${shown} 场对阵 · ${games} ${gameLabel}${waitingGroups ? ` · ${waitingGroups} 组待发布` : ''}${pending ? ` · ${pending} 场待发布` : ''}`
      : `${shown} / ${matches.length} 场 · ${games} ${gameLabel}${pending ? ` · ${pending} 场待发布` : ''}`;
    // 顶部实时赛况独立于下方赛程筛选，始终展示当前所有正在进行的对局。
    const liveGames = [...document.querySelectorAll('[data-live-game]')];
    liveGames.forEach(card => { card.hidden = false; });
    const liveZone = document.querySelector('#live-zone');
    if (liveZone) {
      liveZone.hidden = liveGames.length === 0;
      document.querySelector('#live-count').textContent = `${liveGames.length}局`;
    }
    empty.hidden = shown > 0 || waitingGroups > 0 || (matches.length === 0 && groups.length === 0);
    if (writeUrl) {
      const params = new URLSearchParams();
      if (teamValues.size) params.set('teams', [...teamValues].join(','));
      if (kindValues.size) params.set('events', [...kindValues].join(','));
      if (groupValues.size) params.set('groups', [...groupValues].join(','));
      if (search.value.trim()) params.set('q', search.value.trim());
      if (status !== 'all') params.set('status',status);
      history.replaceState(null, '', location.pathname + (params.size ? '?' + params.toString() : '') + location.hash);
    }
  }
  const params = new URLSearchParams(location.search);
  const restore = (boxes, raw) => {
    const values = (raw || '').split(',');
    boxes.forEach(box => { box.checked = values.includes(box.value); });
  };
  restore(teams, params.get('teams') || params.get('team'));
  restore(kinds, params.get('events') || params.get('event'));
  restore(groupBoxes, params.get('groups'));
  search.value = params.get('q') || '';
  if (statusLabels[params.get('status')]) status = params.get('status');
  statusButtons.forEach(button => button.addEventListener('click',() => {
    status = button.dataset.scheduleStatus; apply();
  }));
  const boundGroups = new WeakSet();
  const bindGroups = () => groupBoxes.forEach(box => {
    if (boundGroups.has(box)) return;
    box.addEventListener('change', () => apply());
    boundGroups.add(box);
  });
  bindGroups();
  [...teams, ...kinds].forEach(box => box.addEventListener('change', () => apply()));
  search.addEventListener('input', () => apply());
  search.addEventListener('search', () => apply());
  mine?.addEventListener('click', () => {
    const active = selected(teams).size === 1 && selected(teams).has(mine.dataset.entryId);
    teams.forEach(box => { box.checked = !active && box.value === mine.dataset.entryId; });
    // 快捷入口打开完整的本人/本队赛程，避免遗留的异组或姓名条件遮住比赛。
    [...kinds, ...groupBoxes].forEach(box => { box.checked = false; });
    search.value = '';
    status = 'all';
    apply();
  });
  document.querySelector('#filter-clear').addEventListener('click', () => {
    [...teams, ...kinds, ...groupBoxes].forEach(box => { box.checked = false; });
    search.value = ''; status = 'all'; apply();
  });
  const filterToggle = document.querySelector('#filter-toggle');
  filterToggle.addEventListener('click', () => {
    const extra = document.querySelector('#filter-extra');
    setExpanded(filterToggle, extra, extra.hidden);
  });
  // 一场对阵含多个小对局时，右上角按钮折叠该场对局卡片。
  document.addEventListener('click', event => {
    const stageButton = event.target.closest('[data-stage-toggle]');
    if (stageButton) {
      const stage = stageButton.closest('[data-schedule-stage]');
      const body = stage?.querySelector('[data-stage-body]');
      if (!body) return;
      const expanded = body.hidden;
      setExpanded(stageButton,body,expanded);
      if (expanded) collapsedStages.delete(stage.dataset.stageKey); else collapsedStages.add(stage.dataset.stageKey);
      if (!expanded && stage.getBoundingClientRect().top < 0) stage.scrollIntoView({block:'start',behavior:'auto'});
      return;
    }
    const matchButton = event.target.closest('[data-match-toggle]');
    if (matchButton) {
      const match = matchButton.closest('[data-schedule-match]');
      const body = match && match.querySelector('[data-match-body]');
      if (body) {
        const expanded = body.hidden;
        matchExpansion.set(match.dataset.matchId,expanded);
        setExpanded(matchButton,body,expanded);
        const summary = match.querySelector('[data-match-summary]');
        if (summary) summary.hidden = expanded;
      }
      return;
    }
    // 委托点击，组卡片由赛况轮询替换后仍能操作。
    const button = event.target.closest('[data-group-toggle]');
    if (!button) return;
    const group = button.closest('[data-schedule-group]');
    const body = group.querySelector('[data-group-body]');
    const expanded = body.hidden;
    setExpanded(button, body, expanded);
    if (expanded) collapsedGroups.delete(group.dataset.groupKey); else collapsedGroups.add(group.dataset.groupKey);
    if (!expanded && group.getBoundingClientRect().top < 0) group.scrollIntoView({block:'start', behavior:'auto'});
  });
  // 阶段栏可能随屏幕宽度换行，组别栏紧贴其实际高度。
  const stageResize = new ResizeObserver(entries => entries.forEach(({target}) => {
    target.parentElement.style.setProperty('--schedule-stage-height', `${target.getBoundingClientRect().height}px`);
  }));
  const observeStages = () => {
    stageResize.disconnect();
    document.querySelectorAll('[data-schedule-stage] > .sticky-stage').forEach(header => stageResize.observe(header));
  };
  document.addEventListener('schedule-updated', () => {
    const savedGroups = [...selected(groupBoxes)].join(',');
    groupBoxes = [...document.querySelectorAll('[data-filter="group"] input')];
    restore(groupBoxes, savedGroups);
    bindGroups();
    restoreGroupExpansion();
    restoreStageExpansion();
    restoreMatchExpansion();
    apply(false);
    observeStages();
  });
  observeStages();
  restoreMatchExpansion();
  apply(false);
})();
