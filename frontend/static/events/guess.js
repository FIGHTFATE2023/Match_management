(() => {
  const read = (url, options) => globalThis.EventSync ? globalThis.EventSync.read(url, options) : fetch(url, options);
  const root = document.querySelector('[data-guess-page]');
  if (!root) return;
  const runtime = document.querySelector('#event-runtime');
  let revision = Number(runtime.dataset.revision), writes = 0, writeStamp = 0, polling = false;
  function updatePick(card, pick) {
    card.querySelectorAll('[data-guess-choice]').forEach(button => button.setAttribute('aria-pressed', String(button.dataset.pick === pick)));
    card.querySelectorAll('[data-guess-cancel]').forEach(button => { button.hidden = !pick || (button.dataset.pick && button.dataset.pick !== pick); });
  }
  async function refresh() {
    if (writes) return;
    const stamp = writeStamp;
    const response = await read(root.dataset.syncUrl, {credentials:'same-origin', cache:'no-store'});
    if (!response.ok) throw new Error('竞猜赛况读取失败');
    const snapshot = new DOMParser().parseFromString(await response.text(), 'text/html');
    const nextRuntime = snapshot.querySelector('#event-runtime');
    const list = snapshot.querySelector('#schedule-list');
    const champion = snapshot.querySelector('#champion-guess');
    if (!nextRuntime || !list || !champion) { globalThis.EventSync?.failure(); return false; }
    if (writes || stamp !== writeStamp || Number(nextRuntime.dataset.revision) < revision) return false;
    const focusId = document.activeElement?.id;
    window.EventPartial.apply(snapshot);
    revision = Number(nextRuntime.dataset.revision);
    runtime.dataset.revision = String(revision);
    document.dispatchEvent(new Event('schedule-updated'));
    const focus = focusId && document.getElementById(focusId);
    if (focus && !focus.disabled) focus.focus({preventScroll:true});
    return true;
  }
  document.addEventListener('click', async event => {
    const button = event.target.closest('[data-guess-choice], [data-guess-cancel]');
    if (!button) return;
    const card = button.closest('[data-guess-card]');
    if (!card || card.dataset.locked === 'true' || card.dataset.busy === 'true') return;
    const cancel = button.hasAttribute('data-guess-cancel');
    const payload = {kind:card.dataset.kind};
    if (payload.kind === 'set' || payload.kind === 'project') payload.project_id = card.dataset.projectId;
    if (payload.kind === 'set') payload.number = Number(card.dataset.number);
    if (!cancel) payload.pick = button.dataset.pick;
    const notice = card.querySelector('.guess-message');
    let saved = false;
    card.dataset.busy = 'true'; writes++; writeStamp++;
    card.querySelectorAll('button').forEach(control => { control.disabled = true; });
    try {
      const response = await fetch(cancel ? root.dataset.cancelUrl : root.dataset.saveUrl, {
        method:'POST', credentials:'same-origin', headers:{'Content-Type':'application/json','X-Requested-With':'XMLHttpRequest'},
        body:JSON.stringify({csrf:root.dataset.csrf, request_id:crypto.randomUUID(), payload})
      });
      const data = await response.json();
      if (!response.ok || !data.ok) throw new Error(data.error || '竞猜未保存，请重试。');
      updatePick(card, data.pick);
      saved = true;
      notice.textContent = cancel ? '已取消竞猜。' : '竞猜已保存。';
    } catch (error) {
      notice.textContent = error.message || '暂时无法保存，请重试。';
    } finally {
      card.dataset.busy = 'false'; writes--;
      card.querySelectorAll('button').forEach(control => { control.disabled = card.dataset.locked === 'true'; });
      if (!writes && saved) { try { await refresh(); } catch (_) { /* 下次轮询同步保存结果。 */ } }
    }
  });
  async function synchronize() {
    if (writes || polling || document.hidden) return;
    polling = true; globalThis.EventSync?.checking();
    const stamp = writeStamp;
    try {
      const response = await read(runtime.dataset.revisionUrl, {credentials:'same-origin', cache:'no-store'});
      if (!response.ok) throw new Error('竞猜赛况读取失败');
      const state = await response.json();
      if (!writes && stamp === writeStamp) {
        if (state.revision !== revision && !await refresh()) return;
        globalThis.EventSync?.success();
      }
    } catch (_) { globalThis.EventSync?.failure(); }
    finally { polling = false; }
  }
  document.addEventListener('event-sync-retry',synchronize);
  setInterval(synchronize,2500);
})();
