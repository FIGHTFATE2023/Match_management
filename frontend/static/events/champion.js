/* 全站冠军庆祝：仅展示冻结结果，关闭记录按赛事、账号和结果版本隔离。 */
(() => {
  const dialog = document.querySelector('#champion-dialog');
  if (!dialog) return;
  const initial = JSON.parse(document.querySelector('#champion-state').textContent);
  let latest = initial, polling = false, manualRequested = false, shown = '', activeResult = '', persisted = '';
  let returnFocus = null, syncedResult = '';
  const key = result => `champion-dismissed:${dialog.dataset.eventId}:${dialog.dataset.viewer}:${result}`;
  function persistDismissal() {
    if (!activeResult || persisted === activeResult) return;
    persisted = activeResult;
    try { localStorage.setItem(key(activeResult),'1'); } catch (_) { /* 服务端仍记录当前账号偏好。 */ }
    if (latest?.result === activeResult) latest.dismissed = true;
    fetch(dialog.dataset.dismissUrl,{method:'POST',credentials:'same-origin',keepalive:true,
      headers:{'Content-Type':'application/json','X-Requested-With':'XMLHttpRequest'},
      body:JSON.stringify({csrf:dialog.dataset.csrf,result:activeResult})}).catch(() => {});
  }
  function openCelebration(data,manual=false) {
    if (!data?.finalized || !data.champions.length || dialog.open) return;
    if (document.querySelector('dialog[open]')) return;
    if (!manual) {
      if (shown === data.result || data.dismissed) return;
      try { if (localStorage.getItem(key(data.result))) return; } catch (_) {}
    }
    dialog.querySelector('[data-champion-winner]').textContent = data.champions.map(champion => champion.name).join('、');
    dialog.querySelector('#champion-dialog-title').textContent = data.champions.length > 1 ? '本次比赛并列冠军是' : '比赛冠军是';
    const rosters = dialog.querySelector('[data-champion-rosters]');
    rosters.replaceChildren(); rosters.hidden = !data.is_team;
    dialog.querySelector('[data-champion-divider]').hidden = !data.is_team;
    if (data.is_team) data.champions.forEach(champion => {
      const section = document.createElement('section');
      if (data.champions.length > 1) { const heading = document.createElement('h3'); heading.textContent = champion.name; section.append(heading); }
      const list = document.createElement('ul');
      champion.members.forEach(name => { const member = document.createElement('li'); member.textContent = name; list.append(member); });
      section.append(list); rosters.append(section);
    });
    const confetti = dialog.querySelector('.champion-confetti'); confetti.replaceChildren();
    for (let i=0;i<24;i++) {
      const piece = document.createElement('i');
      piece.style.setProperty('--x',`${(i*43)%100}%`);
      piece.style.setProperty('--delay',`${(i%6)*.12}s`);
      piece.style.setProperty('--rotate',`${i*31}deg`);
      confetti.append(piece);
    }
    returnFocus = document.activeElement;
    activeResult = data.result; shown = data.result; persisted = '';
    dialog.showModal();
  }
  async function paint(data,manual=false) {
    latest = data;
    if (dialog.open && (!data.finalized || activeResult !== data.result)) dialog.close();
    if (data.finalized && !initial.finalized && document.querySelector('#results') && syncedResult !== data.result) {
      await window.EventPartial.refresh();
      syncedResult = data.result;
    }
    openCelebration(data,manual);
  }
  async function check(manual=false) {
    manualRequested ||= manual;
    if (polling || document.hidden) return;
    polling = true;
    try {
      const response = await fetch(dialog.dataset.stateUrl,{credentials:'same-origin',cache:'no-store'});
      if (response.ok && !response.redirected) await paint(await response.json(),manualRequested);
    } catch (_) { /* 网络恢复后继续读取当前赛事，不提前宣布冠军。 */ }
    finally { polling = false; manualRequested = false; }
  }
  dialog.querySelectorAll('[data-champion-close]').forEach(button => button.addEventListener('click',() => dialog.close()));
  dialog.addEventListener('close',() => {
    persistDismissal();
    if (returnFocus?.isConnected) returnFocus.focus({preventScroll:true});
  });
  document.addEventListener('click',event => { if (event.target.closest('[data-champion-open]')) check(true); });
  window.addEventListener('focus',() => check());
  document.addEventListener('visibilitychange',() => check());
  paint(initial).catch(() => {}); check(); setInterval(check,5000);
})();
