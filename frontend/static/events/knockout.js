/* 按实际节点位置连接晋级路径；轮数、轮空和重置赛均来自服务器签表。 */
(() => {
  let boards = [...document.querySelectorAll('[data-bracket-board]')];
  const boundFrames = new WeakSet(), observedHeaders = new WeakSet();
  function syncHeaders(board) {
    const lane = board.closest?.('.knockout-lane');
    if (!lane) return;
    const panel = lane.closest('[data-knockout-stage]');
    const title = panel.querySelector(':scope > .standings-heading');
    const stage = panel.closest('.stage')?.querySelector(':scope > .sticky-stage');
    const caption = lane.querySelector(':scope > .panel-head');
    const header = lane.querySelector('.knockout-round-header');
    const labels = header?.querySelector('.knockout-round-labels');
    const frame = board.parentElement;
    if (!labels) return;
    panel.style.setProperty('--knockout-stage-height',`${stage?.getBoundingClientRect().height || 0}px`);
    panel.style.setProperty('--knockout-title-height',`${title?.getBoundingClientRect().height || 0}px`);
    lane.style.setProperty('--knockout-lane-height',`${caption?.getBoundingClientRect().height || 0}px`);
    const rounds = [...board.querySelectorAll('.knockout-round')];
    labels.style.gap = getComputedStyle(board.querySelector('.knockout-columns')).columnGap;
    rounds.forEach((round,index) => {
      if (labels.children[index]) labels.children[index].style.width = `${round.getBoundingClientRect().width}px`;
    });
    const height = rounds[0]?.querySelector('h5')?.getBoundingClientRect().height;
    if (height) lane.style.setProperty('--knockout-round-height',`${height}px`);
    header.style.width = `${frame.clientWidth}px`;
    const align = () => {
      const strip = lane.querySelector('.knockout-round-labels');
      if (strip) strip.style.transform = `translateX(${-frame.scrollLeft}px)`;
    };
    align();
    if (!boundFrames.has(frame)) { frame.addEventListener('scroll',align,{passive:true}); boundFrames.add(frame); }
    [title,stage,caption].filter(Boolean).forEach(node => {
      if (!observedHeaders.has(node)) { observer?.observe(node); observedHeaders.add(node); }
    });
  }
  function draw(board) {
    const svg = board.querySelector('.knockout-connections');
    const bounds = board.getBoundingClientRect();
    if (!bounds.width || !bounds.height) return;
    syncHeaders(board);
    // scrollWidth/Height 会包含旧 SVG 自身的溢出，缩放后不能据此定画布尺寸。
    svg.setAttribute('width', String(Math.ceil(bounds.width)));
    svg.setAttribute('height', String(Math.ceil(bounds.height)));
    svg.replaceChildren();
    const nodes = new Map([...board.querySelectorAll('[data-bracket-node]')].map(node => [node.dataset.bracketNode,node]));
    board.querySelectorAll('[data-bracket-source]').forEach(side => {
      const previous = nodes.get(side.dataset.bracketSource);
      if (!previous) return; // 跨胜/败者组的来源用卡片内链接标明。
      const from = previous.getBoundingClientRect(), to = side.getBoundingClientRect();
      const x1 = from.right - bounds.left, y1 = from.top + from.height / 2 - bounds.top;
      const x2 = to.left - bounds.left, y2 = to.top + to.height / 2 - bounds.top;
      if (x2 <= x1) return;
      const mid = (x1+x2)/2;
      const path = document.createElementNS('http://www.w3.org/2000/svg','path');
      path.setAttribute('d',`M ${x1} ${y1} H ${mid} V ${y2} H ${x2}`);
      path.setAttribute('class',side.dataset.bracketOutcome === 'loser' ? 'is-loser-path' : 'is-winner-path');
      svg.append(path);
    });
  }
  let pending = false;
  const requested = new Set();
  function queue(targets) {
    targets.forEach(board => requested.add(board));
    if (pending) return;
    pending = true;
    requestAnimationFrame(() => { pending = false; const targets = [...requested]; requested.clear(); targets.forEach(draw); });
  }
  function redraw() { queue(boards); }
  const observer = typeof ResizeObserver !== 'undefined' ? new ResizeObserver(entries => queue(entries ? entries.flatMap(entry => entry.target.matches?.('[data-bracket-board]') ? [entry.target] : boards) : boards)) : null;
  document.addEventListener('partial-updated', event => {
    const previous = boards;
    boards = [...document.querySelectorAll('[data-bracket-board]')];
    boards.filter(board => !previous.includes(board)).forEach(board => observer?.observe(board));
    const changed = event.detail?.changed;
    queue(boards.filter(board => !changed || changed.some(node => node === board || board.contains(node) || node.contains?.(board))));
  });
  boards.forEach(board => observer?.observe(board));
  window.addEventListener('resize',redraw);
  document.fonts?.ready.then(redraw);
  redraw();
})();
