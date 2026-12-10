(() => {
  const exits = new WeakMap();
  function format(seconds) {
    const elapsed = Math.max(0, Math.floor(seconds));
    const pad = value => String(value).padStart(2, '0');
    return pad(Math.floor(elapsed / 60)) + '分' + pad(elapsed % 60) + '秒';
  }
  function sync(panel) {
    if (!panel) return;
    const started = Number(panel.dataset.breakStartedAt || 0);
    const stage = panel.querySelector('[data-break-stage]');
    const button = panel.querySelector('[data-referee-break]');
    panel.classList.toggle('is-on-break', Boolean(started));
    if (button) { button.textContent = started ? '结束休息' : '中场休息'; button.classList.toggle('is-active', Boolean(started)); button.setAttribute('aria-pressed', String(Boolean(started))); }
    panel.querySelectorAll('.referee-score-button small').forEach(node => { node.textContent = started ? '比分已冻结 · 点击可结束休息' : '点一次加 1 分'; });
    const clockBox = panel.querySelector('[data-referee-break-clock]');
    if (clockBox) { clockBox.hidden = !started; clockBox.querySelector('[data-break-clock]').textContent = format(Date.now() / 1000 - started); }
    if (!stage) return;
    if (started) {
      if (exits.has(stage)) {
        const pending = exits.get(stage);
        clearTimeout(pending.resume); clearTimeout(pending.exit); exits.delete(stage);
      }
      stage.hidden = false;
      stage.classList.remove('is-leaving', 'is-resuming');
      stage.querySelector('[data-break-title]').textContent = '中场休息';
      stage.querySelector('[data-break-kicker]').textContent = '稍作休整 · 蓄势再战';
      stage.querySelector('[data-break-hint]').textContent = '比分已冻结 · 稍后继续';
      stage.querySelector('[data-break-clock]').hidden = false;
      const elapsed = Date.now() / 1000 - started;
      stage.querySelector('[data-break-clock]').textContent = format(elapsed);
    } else if (!stage.hidden && !exits.has(stage)) {
      stage.classList.add('is-resuming');
      stage.querySelector('[data-break-title]').textContent = '比赛继续';
      stage.querySelector('[data-break-kicker]').textContent = '准备就绪 · 重返赛场';
      stage.querySelector('[data-break-hint]').textContent = '比分已解冻';
      stage.querySelector('[data-break-clock]').hidden = true;
      const pending = {};
      exits.set(stage, pending);
      pending.resume = setTimeout(() => {
        if (exits.get(stage) !== pending || panel.dataset.breakStartedAt) return;
        stage.classList.add('is-leaving');
        pending.exit = setTimeout(() => {
          if (exits.get(stage) !== pending || panel.dataset.breakStartedAt) return;
          exits.delete(stage);
          stage.hidden = true; stage.classList.remove('is-leaving', 'is-resuming');
        }, 600);
      }, 1000);
    }
  }
  function syncLive(panel, started) {
    panel.dataset.breakStartedAt = started || '';
    const stage = panel.querySelector('#live-stage');
    if (!stage) return;
    if (started && !stage.querySelector('[data-break-stage]')) {
      const overlay = document.createElement('div');
      overlay.className = 'referee-break-stage live-break-stage'; overlay.dataset.breakStage = '';
      overlay.innerHTML = '<div class="break-backdrop" aria-hidden="true"><div class="break-curtain is-upper" aria-hidden="true"></div><div class="break-curtain is-lower" aria-hidden="true"></div><div class="break-collapse-frame" aria-hidden="true"></div></div><div class="break-stage-content"><span class="break-stage-kicker" data-break-kicker>稍作休整 · 蓄势再战</span><div class="break-title-block"><strong data-break-title>中场休息</strong><div class="break-timer-panel"><time data-break-clock>00分00秒</time><span class="break-stage-hint" data-break-hint>比分已冻结 · 稍后继续</span></div></div><span class="break-resume-track" aria-hidden="true"></span></div>';
      overlay.setAttribute('role','status'); stage.appendChild(overlay);
    }
    sync(panel);
  }
  const update = () => {
    document.querySelectorAll('[data-referee-set]').forEach(sync);
    const live = document.getElementById('live-panel');
    if (live) syncLive(live, Number(live.dataset.breakStartedAt || 0));
  };
  window.RefereeBreak = {sync, syncLive, format};
  document.addEventListener('partial-updated', update);
  setInterval(update, 1000);
  update();
})();
