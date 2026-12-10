(() => {
  const read = (url, options) => globalThis.EventSync ? globalThis.EventSync.read(url, options) : fetch(url, options);
  const root = document.querySelector('[data-referee-page]');
  if (!root) return;
  const modal = document.querySelector('#referee-modal');
  const title = document.querySelector('#referee-modal-title');
  const text = document.querySelector('#referee-modal-text');
  const confirm = document.querySelector('#referee-modal-confirm');
  const back = document.querySelector('#referee-modal-back');
  const modalError = document.querySelector('#referee-modal-error');
  const error = document.querySelector('#runtime-error');
  let revision = Number(root.dataset.revision), busy = false, polling = false, stamp = 0;
  let mode = null, modalKey = null, dismissedFinish = null, previousFocus = null;
  const panel = () => document.querySelector('[data-referee-set]');
  const scoreKey = p => p && `${p.dataset.refereeSet}:${p.dataset.version}`;
  let saveState = 'idle';
  function saveFeedback(state, message) {
    saveState = state;
    const status = document.querySelector('#referee-save-status');
    if (status) { status.dataset.state = state; status.textContent = message; }
  }
  function closeModal() {
    modal.hidden = true; mode = null; modalKey = null;
    if (previousFocus?.id) document.getElementById(previousFocus.id)?.focus({preventScroll:true});
  }
  function showModal(nextMode) {
    const p = panel();
    if (!p || busy || (mode === nextMode && !modal.hidden)) return;
    mode = nextMode;
    modalKey = scoreKey(p);
    if (modal.hidden) previousFocus = document.activeElement;
    modalError.hidden = true;
    confirm.classList?.toggle('is-destructive',nextMode === 'cancel');
    const icon = document.querySelector('#referee-modal-icon');
    if (icon) icon.textContent = nextMode === 'cancel' ? '!' : nextMode === 'finish' ? '✓' : nextMode === 'resume-break' ? '▶' : '⇄';
    if (nextMode === 'resume-break') {
      title.textContent = '是否结束中场休息？';
      text.textContent = '当前比分已冻结。结束休息后可继续记分。';
      confirm.textContent = '是，结束休息'; back.textContent = '否，继续休息';
      modal.hidden = false; confirm.focus(); return;
    }
    title.textContent = nextMode === 'switch' ? '请换边' : nextMode === 'finish' ? '本小局结束' : '取消本小局比赛？';
    text.textContent = nextMode === 'switch' ? `有一方达到本局换边点 ${p.dataset.switchAt} 分，请提示双方换边。确认后，左右计分按钮将对调。` :
      nextMode === 'finish' ? '比分已满足本阶段结束条件，请核对双方比分并确认本小局结束。' :
      '取消后本小局恢复未开始状态，清除本局得分和换边状态。已完成的小局与出场安排保留，取消前的记录将归档。';
    confirm.textContent = nextMode === 'switch' ? '已完成对调，继续记分' : nextMode === 'finish' ? '确认本小局结束' : '确认取消本小局';
    back.textContent = nextMode === 'switch' ? '误记，回退一分' : nextMode === 'finish' ? '返回修改比分' : '继续比赛';
    modal.hidden = false;
    confirm.focus();
  }
  function reconcile() {
    const p = panel();
    if (!p) { closeModal(); return; }
    if (mode && modalKey !== scoreKey(p)) closeModal();
    window.RefereeBreak?.sync(p);
    const paused = Boolean(p.dataset.breakStartedAt);
    const cancelButton = p.querySelector('[data-referee-cancel]');
    if (cancelButton) cancelButton.disabled = paused;
    if (paused) {
      p.querySelectorAll('[data-referee-add]').forEach(button => { button.disabled = false; });
      p.querySelector('[data-referee-finish]').disabled = true;
      p.querySelector('[data-referee-undo]').disabled = true;
      if (mode && mode !== 'resume-break') closeModal();
      return;
    }
    if (mode === 'resume-break') closeModal();
    p.querySelectorAll('[data-referee-add]').forEach(button => { button.disabled = p.dataset.canFinish === 'true' || p.dataset.switchDue === 'true'; });
    p.querySelector('[data-referee-finish]').disabled = p.dataset.canFinish !== 'true';
    p.querySelector('[data-referee-undo]').disabled = p.dataset.canUndo !== 'true';
    if (p.dataset.switchDue === 'true') showModal('switch');
    else if (mode === 'switch') closeModal();
    if (p.dataset.switchDue !== 'true' && p.dataset.canFinish === 'true' && dismissedFinish !== scoreKey(p) && mode !== 'cancel') showModal('finish');
    else if (mode === 'finish' && p.dataset.canFinish !== 'true') closeModal();
  }
  async function refresh(valid = () => true, savedForm = null, savedSignature = undefined) {
    const response = await read(root.dataset.syncUrl, {credentials:'same-origin',cache:'no-store'});
    if (!response.ok) throw new Error('赛况同步失败，将自动重试。');
    const snapshot = new DOMParser().parseFromString(await response.text(),'text/html');
    const nextRoot = snapshot.querySelector('[data-referee-page]');
    if (!valid()) return false;
    if (!nextRoot) { globalThis.EventSync?.failure(); return false; }
    const focused = document.activeElement;
    // 场地与未保存的人员选择在同步时保留；已锁定的控件不恢复。
    const open = [...root.querySelectorAll('details[open]')].map(el => el.id).filter(Boolean);
    // 先撤销请求期间的临时禁用，再应用服务器的最新可用状态。
    // 否则结束比赛后，解锁会把下一场的按钮恢复为提交前的 disabled。
    if (busy) lock(false);
    try {
      window.EventPartial.apply(snapshot,{canApply:valid,savedForm,savedSignature});
    } finally {
      if (busy) lock(true);
    }
    open.forEach(id => { const el = document.getElementById(id); if (el?.tagName === 'DETAILS') el.open = true; });
    if (focused?.id && modal.hidden) document.getElementById(focused.id)?.focus({preventScroll:true});
    revision = Number(nextRoot.dataset.revision); root.dataset.revision = String(revision);
    return true;
  }
  function serveText(serve) {
    const p = panel();
    if (!p || !serve) return '';
    const label = p.dataset['teamLabel' + serve.server.toUpperCase()];
    return `${label}${serve.streak ? `连续得分，${label}换边，` : ''}由${serve.side}侧发球`;
  }
  function applyServe(serve, score) {
    const p = panel();
    if (!p) return;
    const scored = score
      ? Number(score.score_a) + Number(score.score_b) > Number(score.start_a) + Number(score.start_b)
      : Boolean(serve && serve.last);
    const hintBox = p.querySelector('[data-referee-serve]');
    if (!scored) {
      if (hintBox) hintBox.hidden = true;
      p.querySelectorAll('[data-referee-add]').forEach(button => button.classList?.remove('is-last-point'));
      return;
    }
    if (hintBox) hintBox.hidden = false;
    if (!serve) return;
    const hint = p.querySelector('[data-referee-serve-text]');
    if (hint) hint.textContent = serveText(serve);
    p.querySelectorAll('[data-referee-add]').forEach(button => {
      button.classList?.toggle('is-last-point', serve.last === button.dataset.side);
    });
  }
  function applyScore(score) {
    const p = panel();
    if (!p || p.dataset.refereeSet !== score.id) return;
    p.dataset.version = String(score.version);
    p.dataset.breakStartedAt = score.break_started_at ? String(score.break_started_at) : '';
    window.RefereeBreak?.sync(p);
    p.dataset.switchDue = String(score.switch_due);
    p.dataset.canFinish = String(score.can_finish);
    p.querySelectorAll('[name=set_version]').forEach(input => {input.value = score.version;});
    for (const side of ['a','b']) p.querySelector(`[data-referee-score="${side}"]`).textContent = score['score_'+side];
    p.querySelector('.referee-score-buttons').classList.toggle('is-swapped',Boolean(score.switched));
    p.dataset.canUndo = String(score.score_a + score.score_b > score.start_a + score.start_b);
    applyServe(score.serve, score);
  }
  function lock(locked) {
    root.setAttribute('aria-busy',String(locked));
    // 不改写规则禁用状态；仅在请求期间阻断再次提交。
    root.querySelectorAll('[data-referee-command] button,[data-referee-finish],[data-referee-cancel],[data-referee-break]').forEach(button => {
      if (locked) { button.dataset.wasDisabled = String(button.disabled); button.disabled = true; }
      else if (button.dataset.wasDisabled !== undefined) { button.disabled = button.dataset.wasDisabled === 'true'; delete button.dataset.wasDisabled; }
    });
    confirm.disabled = back.disabled = locked;
  }
  async function submit(form) {
    if (busy) return;
    busy = true; const currentStamp = ++stamp;
    lock(true); error.hidden = modalError.hidden = true;
    saveFeedback('saving', '保存中，请稍候…');
    const body = new FormData(form);
    const submitted = window.EventPartial.signature(form);
    body.set('request_id',crypto.randomUUID());
    let saved = false, rejected = false;
    try {
      const response = await fetch(form.action,{method:'POST',body,credentials:'same-origin',headers:{'X-Requested-With':'XMLHttpRequest'}});
      const result = await response.json();
      if (!response.ok || !result.ok) { rejected = true; throw new Error(result.error || '操作未保存，请重试。'); }
      saved = true;
      if (result.score_set) applyScore(result.score_set);
      if (['/mark_switched','/finish_set','/cancel_set','/start_break','/end_break'].some(action => form.action.endsWith(action))) closeModal();
      await refresh(() => currentStamp === stamp, form, submitted);
      saveFeedback('saved', '已保存');
    } catch (failure) {
      const target = modal.hidden ? error : modalError;
      target.textContent = saved ? '操作已保存，界面同步暂时失败，将自动重试。' : failure.message; target.hidden = false;
      saveFeedback(saved ? 'syncing' : 'error', saved ? '已保存，等待同步最新赛况' : rejected ? '保存失败，请核对提示后重试' : '保存未确认，请核对最新比分');
      // 版本冲突或丢失响应后重新读取真实状态，不自动重复记分。
      try {
        if (await refresh(() => currentStamp === stamp)) {
          saveFeedback(saved ? 'saved' : 'error', saved ? '已保存' : rejected ? '保存失败，已读取最新赛况' : '已读取最新赛况，请核对本次操作');
          if (saved) target.hidden = true;
        }
      } catch (_) { /* 下次轮询重试。 */ }
    } finally { busy = false; lock(false); reconcile(); }
  }
  async function scoreAction(action,extra = {}) {
    const p = panel(); if (!p || busy) return;
    if (!modal.hidden && modalKey !== scoreKey(p)) { closeModal(); reconcile(); return; }
    const form = document.createElement('form');
    const reference = p.querySelector('form[action$="/add_point"]');
    if (!reference) return;
    form.action = reference.action.replace(/add_point$/,action);
    for (const [name,value] of Object.entries({csrf:reference.querySelector('[name=csrf]').value,set_id:p.dataset.refereeSet,set_version:p.dataset.version,...extra})) {
      const input = document.createElement('input'); input.name = name; input.value = value; form.append(input);
    }
    await submit(form);
  }
  document.addEventListener('submit',event => {
    if (!event.target.matches('[data-referee-command]')) return;
    event.preventDefault();
    if (panel()?.dataset.breakStartedAt) { showModal('resume-break'); return; }
    if (!modal.hidden) return;
    return submit(event.target);
  });
  root.addEventListener('click',event => {
    if (event.target.closest('[data-referee-break]')) {
      event.preventDefault();
      scoreAction(panel()?.dataset.breakStartedAt ? 'end_break' : 'start_break');
      return;
    }
    if (panel()?.dataset.breakStartedAt && event.target.closest('[data-referee-add]')) {
      event.preventDefault(); showModal('resume-break'); return;
    }
    if (event.target.closest('[data-referee-cancel]')) showModal('cancel');
    if (event.target.closest('[data-referee-finish]')) showModal('finish');
  });
  confirm.addEventListener('click',() => scoreAction(mode === 'resume-break' ? 'end_break' : mode === 'switch' ? 'mark_switched' : mode === 'finish' ? 'finish_set' : 'cancel_set',{acknowledge:'yes'}));
  back.addEventListener('click',() => {
    if (mode === 'switch') scoreAction('undo_point');
    else { if (mode === 'finish') dismissedFinish = scoreKey(panel()); closeModal(); }
  });
  document.addEventListener('keydown',event => {
    if (modal.hidden) return;
    if (event.key === 'Escape') { event.preventDefault(); if (mode !== 'switch' && !busy) { if (mode === 'finish') dismissedFinish = scoreKey(panel()); closeModal(); } }
    if (event.key === 'Tab') { event.preventDefault(); (document.activeElement === confirm ? back : confirm).focus(); }
  });
  async function synchronize() {
    if (busy || polling || document.hidden) return;
    polling = true; globalThis.EventSync?.checking(); const currentStamp = stamp;
    try {
      const response = await read(root.dataset.revisionUrl,{credentials:'same-origin',cache:'no-store'});
      if (!response.ok) throw new Error('赛况连接中断');
      const state = await response.json();
      if (!busy && currentStamp === stamp && (state.revision !== revision || saveState === 'syncing')) {
        if (!await refresh(() => !busy && currentStamp === stamp)) return;
        if (saveState === 'syncing') {
          saveFeedback('saved', '已保存'); error.hidden = true;
        }
      }
      if (!busy && currentStamp === stamp) globalThis.EventSync?.success();
    } catch (_) { globalThis.EventSync?.failure(); }
    finally { polling = false; if (!busy) reconcile(); }
  }
  document.addEventListener('event-sync-retry',synchronize);
  setInterval(synchronize,2500);
  reconcile();
})();
