(() => {
  const read = (url, options) => globalThis.EventSync ? globalThis.EventSync.read(url, options) : fetch(url, options);
  const root = document.querySelector('#event-runtime');
  if (!root) return;
  if (document.querySelector('[data-guess-page], [data-referee-page], [data-live-page]')) return; // 直播页由 live.js 单独同步标题与比分
  let revision = Number(root.dataset.revision), busy = false, dirty = false, polling = false, writeStamp = 0;
  const error = document.querySelector('#runtime-error');
  const update = document.querySelector('#runtime-update');
  const teamSync = root.hasAttribute('data-team-home') ? createTeamCardSync(root) : null;
  const schedulePage = root.hasAttribute('data-schedule-page');
  function openSettings(hash) {
    const target = document.getElementById(hash.slice(1));
    if (target?.matches('details.event-settings')) target.open = true;
  }
  if (location.hash) openSettings(location.hash);
  document.addEventListener('click', event => {
    const sectionLink = event.target.closest('.event-section-nav a');
    if (sectionLink) openSettings(sectionLink.hash);
    const button = event.target.closest('[data-guide-toggle]');
    if (!button) return;
    const body = document.getElementById(button.getAttribute('aria-controls'));
    if (!body) return;
    const expanded = body.hidden;
    body.hidden = !expanded;
    button.setAttribute('aria-expanded', String(expanded));
    button.setAttribute('aria-label', (expanded ? '收起' : '展开') + button.dataset.toggleLabel);
  });
  document.addEventListener('input', event => {
    const form = event.target.closest('form');
    if (form) { dirty = true; teamSync?.markDirty(form); }
  });
  document.querySelector('[data-refresh]')?.addEventListener('click', () => window.EventPartial?.refresh());
  document.addEventListener('submit', async event => {
    const form = event.target;
    const lineup = form.matches('[data-lineup-form]');
    if (!lineup && !form.matches('[data-score-form]')) return;
    event.preventDefault();
    if (busy) return;
    busy = true;
    const stamp = ++writeStamp;
    const submitted = lineup ? (teamSync ? teamSync.signature(form) : window.EventPartial.signature(form)) : null;
    const notice = lineup ? form.closest('[data-lineup-card]')?.querySelector('[data-lineup-notice]') : error;
    const cardId = lineup ? form.closest('[data-lineup-card]')?.id : null;
    const action = event.submitter?.getAttribute?.('formaction') || form.action;
    const showBatchResult = result => {
      if (result.published_count === undefined) return;
      const target = cardId ? document.querySelector(`#${cardId} [data-lineup-notice]`) : notice;
      if (target) {
        target.textContent = `已统一本阶段 ${result.published_count} 场并发布，保留 ${result.skipped_count} 场已有发布或比赛记录。`;
        target.classList?.remove('error');
        target.hidden = false;
      }
    };
    if (notice) notice.hidden = true;
    if (lineup) {
      dirty = true;
      teamSync?.markDirty(form);
      form.querySelectorAll('[aria-invalid]').forEach(select => select.removeAttribute('aria-invalid'));
    }
    const body = new FormData(form);
    body.set('request_id', crypto.randomUUID ? crypto.randomUUID() : `${Date.now()}-${Math.random()}`);
    try {
      const response = await fetch(action, {method:'POST', body, credentials:'same-origin', headers:{'X-Requested-With':'XMLHttpRequest'}});
      const result = await response.json();
      if (!response.ok || !result.ok) {
        if (lineup) {
          form.querySelectorAll('select[data-project-sequence]').forEach(select => {
            if ((result.issues || []).some(issue => issue.projects.includes(Number(select.dataset.projectSequence)) &&
                (!issue.names.length || issue.names.includes(select.value)))) select.setAttribute('aria-invalid', 'true');
          });
        }
        throw new Error(result.error || '操作未保存，请重试。');
      }
      if (lineup) {
        if (teamSync) {
          // A successful write is followed by a read of the saved card, with other drafts retained.
          teamSync.saved(form, submitted);
          try {
            const fresh = await teamSync.refresh(() => stamp === writeStamp);
            if (fresh !== null) revision = fresh;
          } catch (_) { /* The next poll retries synchronization; the saved data stays on the server. */ }
          showBatchResult(result);
          return;
        }
        dirty = false;
        const fresh = await window.EventPartial.refresh({savedForm:form,savedSignature:submitted,canApply:() => stamp === writeStamp});
        if (fresh !== null) revision = fresh;
        showBatchResult(result);
        return;
      }
      revision = result.revision;
      const score = result.score_set;
      const panel = score && document.querySelector(`[data-set="${score.id}"]`);
      if (panel) {
        panel.querySelector('[data-score-a]').textContent = score.score_a;
        panel.querySelector('[data-score-b]').textContent = score.score_b;
        panel.querySelectorAll('[name=set_version]').forEach(input => {input.value = score.version;});
        panel.querySelectorAll('[data-add-point]').forEach(button => {button.disabled = score.can_finish;});
        const finish = panel.querySelector('[data-finish-set]'); if (finish) finish.disabled = !score.can_finish;
        const switched = panel.querySelector('[data-switch-set]'); if (switched) switched.disabled = !score.switch_due;
      }
    } catch (failure) {
      if (notice) {
        notice.classList?.add('error');
        notice.textContent = failure.message + (lineup ? '\n本次填写已保留，请调整后重新保存。' : '');
        notice.hidden = false;
        if (lineup) { notice.scrollIntoView({block:'start', behavior:'smooth'}); notice.focus({preventScroll:true}); }
      }
    }
    finally { busy = false; }
  });
  async function synchronize() {
    if (busy || polling || document.hidden || window.EventPartial?.writing) return;
    polling = true;
    globalThis.EventSync?.checking();
    const stamp = writeStamp;
    try {
      const response = await read(root.dataset.revisionUrl, {credentials:'same-origin', cache:'no-store'});
      if (!response.ok) throw new Error('赛况连接中断');
      const state = await response.json();
      if (busy || stamp !== writeStamp) return;
      if (state.revision !== revision || window.EventPartial?.pending) {
        if (teamSync) {
          const fresh = await teamSync.refresh(() => !busy && stamp === writeStamp);
          if (fresh !== null) revision = fresh;
        } else if (schedulePage) {
          const snapshotUrl = new URL(root.dataset.syncUrl,location.href);
          snapshotUrl.searchParams.set('_revision',String(state.revision));
          const snapshotResponse = await read(snapshotUrl, {credentials:'same-origin', cache:'no-store'});
          if (!snapshotResponse.ok) throw new Error('赛况读取失败');
          const snapshot = new DOMParser().parseFromString(await snapshotResponse.text(), 'text/html');
          const fresh = snapshot.querySelector('#schedule-list');
          const freshRoot = snapshot.querySelector('#event-runtime');
          if (fresh && freshRoot && !busy && stamp === writeStamp) {
            const incomingRevision = Number(freshRoot.dataset.revision);
            // 旧快照不能使比分倒退，也不能被当作本次版本同步完成。
            if (incomingRevision < Number(state.revision) || incomingRevision < revision) return;
            const applied = window.EventPartial.apply(snapshot,{canApply:() => !busy && stamp === writeStamp});
            if (applied !== null) revision = applied;
          }
        } else {
          const fresh = await window.EventPartial.refresh({canApply:() => !busy && stamp === writeStamp});
          if (fresh !== null) revision = fresh;
        }
      }
      if (revision >= Number(state.revision)) globalThis.EventSync?.success();
    } catch (_) { globalThis.EventSync?.failure(); }
    finally { polling = false; }
  }
  document.addEventListener('event-sync-retry',synchronize);
  setInterval(synchronize, schedulePage ? 1000 : 2500);
  if (schedulePage) {
    document.addEventListener('visibilitychange', () => { if (!document.hidden) synchronize(); });
    window.addEventListener('focus',synchronize);
    window.addEventListener('pageshow',synchronize);
    window.addEventListener('online',synchronize);
  }

  function createTeamCardSync(runtime) {
    const drafts = new Set();
    const baseline = new Map();
    const cards = container => [...container.querySelectorAll('[data-lineup-card]')];
    const signature = form => JSON.stringify([...form.querySelectorAll('select')].map(select => [select.name, select.value]));
    const fingerprint = card => {
      const copy = card.cloneNode(true);
      copy.querySelectorAll('[name=request_id], [data-lineup-notice]').forEach(node => node.remove());
      return copy.outerHTML;
    };
    cards(runtime).forEach(card => {
      baseline.set(card.id, fingerprint(card));
      if (!card.querySelector('[data-lineup-notice]')?.hidden) {
        card.querySelectorAll('form[data-lineup-form][id]').forEach(form => drafts.add(form));
      }
    });

    function replaceCard(previous, next) {
      const focused = document.activeElement;
      let nextFocus = null;
      let retained = false;
      previous.querySelectorAll('details[id]').forEach(details => {
        const replacement = [...next.querySelectorAll('details[id]')].find(item => item.id === details.id);
        if (replacement) replacement.open = details.open;
      });
      previous.querySelectorAll('form[data-lineup-form][id]').forEach(form => {
        const wasDirty = drafts.delete(form);
        if (!wasDirty) return;
        const replacement = [...next.querySelectorAll('form[data-lineup-form][id]')].find(candidate => candidate.id === form.id);
        if (!replacement) return; // Locking or a role change removes controls that are no longer editable.
        const positions = new Map();
        const controls = [...replacement.querySelectorAll('select')];
        form.querySelectorAll('select').forEach(select => {
          const index = positions.get(select.name) || 0;
          positions.set(select.name, index + 1);
          const target = controls.filter(candidate => candidate.name === select.name)[index];
          if (!target || ![...target.options].some(option => option.value === select.value)) return;
          target.value = select.value;
          if (select.getAttribute('aria-invalid')) target.setAttribute('aria-invalid', 'true');
          if (select === focused) nextFocus = target;
          retained = true;
        });
        drafts.add(replacement);
      });
      if (retained) {
        const oldNotice = previous.querySelector('[data-lineup-notice]');
        const newNotice = next.querySelector('[data-lineup-notice]');
        if (oldNotice && newNotice && !oldNotice.hidden) {
          newNotice.textContent = oldNotice.textContent;
          newNotice.hidden = false;
        }
      }
      previous.replaceWith(next);
      nextFocus?.focus({preventScroll:true});
    }

    return {
      signature,
      markDirty(form) { if (form.matches('[data-lineup-form]') && form.id) drafts.add(form); },
      saved(form, submitted) { if (signature(form) === submitted) drafts.delete(form); },
      async refresh(canApply) {
        const response = await read(runtime.dataset.syncUrl, {credentials:'same-origin', cache:'no-store'});
        if (!response.ok) throw new Error('暂时无法同步赛况');
        const snapshot = new DOMParser().parseFromString(await response.text(), 'text/html');
        const freshRoot = snapshot.querySelector('#event-runtime');
        const incoming = snapshot.querySelector('#my-lineups');
        const current = document.querySelector('#my-lineups');
        if (!freshRoot || !incoming || !current) throw new Error('赛事身份已变化');
        if (!canApply() || Number(freshRoot.dataset.revision) < Number(runtime.dataset.revision)) return null; // Discard stale reads.
        const scheduleLink = runtime.querySelector('[data-schedule-link]');
        const nextScheduleLink = freshRoot.querySelector('[data-schedule-link]');
        const liveDot = scheduleLink?.querySelector('[data-schedule-live]');
        const nextLiveDot = nextScheduleLink?.querySelector('[data-schedule-live]');
        if (liveDot && nextLiveDot) {
          liveDot.hidden = nextLiveDot.hidden;
          scheduleLink.setAttribute('aria-label', nextScheduleLink.getAttribute('aria-label'));
        }
        const originals = new Map(cards(current).map(card => [card.id, card]));
        cards(incoming).forEach(next => {
          const previous = originals.get(next.id);
          const nextFingerprint = fingerprint(next);
          if (!previous) current.append(next);
          else if (baseline.get(next.id) !== nextFingerprint) replaceCard(previous, next);
          baseline.set(next.id, nextFingerprint);
          originals.delete(next.id);
        });
        originals.forEach((card, id) => {
          card.querySelectorAll('form[data-lineup-form]').forEach(form => drafts.delete(form));
          card.remove(); baseline.delete(id);
        });
        current.querySelectorAll('[data-lineup-empty]').forEach(node => node.remove());
        const empty = incoming.querySelector('[data-lineup-empty]');
        if (empty) current.append(empty);
        const roster = document.querySelector('#my-team');
        const newRoster = snapshot.querySelector('#my-team');
        if (roster && newRoster && roster.outerHTML !== newRoster.outerHTML) roster.replaceWith(newRoster);
        const status = runtime.querySelector('.hero .eyebrow');
        const newStatus = freshRoot.querySelector('.hero .eyebrow');
        if (status && newStatus) status.textContent = newStatus.textContent;
        const hero = runtime.querySelector('#runtime-hero');
        const newHero = freshRoot.querySelector('#runtime-hero');
        if (hero && newHero && hero.outerHTML !== newHero.outerHTML) hero.replaceWith(newHero);
        for (const id of ['event-overview', 'home-focus']) {
          const current = document.getElementById(id), next = snapshot.getElementById(id);
          if (current && next && current.outerHTML !== next.outerHTML) {
            const focusIndex = [...current.querySelectorAll('a')].indexOf(document.activeElement);
            current.replaceWith(next);
            if (focusIndex >= 0) next.querySelectorAll('a')[focusIndex]?.focus({preventScroll:true});
          }
        }
        const guide = document.querySelector('#event-guide');
        const newGuide = snapshot.querySelector('#event-guide');
        if (guide && newGuide) {
          const body = guide.querySelector('#event-guide-body');
          const nextBody = newGuide.querySelector('#event-guide-body');
          const nextToggle = newGuide.querySelector('[data-guide-toggle]');
          if (body && nextBody && nextToggle) {
            nextBody.hidden = body.hidden;
            nextToggle.setAttribute('aria-expanded', String(!body.hidden));
            nextToggle.setAttribute('aria-label', (body.hidden ? '展开' : '收起') + nextToggle.dataset.toggleLabel);
          }
          guide.querySelectorAll('details[id]').forEach(details => {
            const next = [...newGuide.querySelectorAll('details[id]')].find(item => item.id === details.id);
            if (next) next.open = details.open;
          });
          if (guide.outerHTML !== newGuide.outerHTML) {
            const focusId = guide.contains(document.activeElement) ? document.activeElement.id : null;
            guide.replaceWith(newGuide);
            if (focusId) document.getElementById(focusId)?.focus({preventScroll:true});
          }
        }
        runtime.dataset.revision = freshRoot.dataset.revision;
        return Number(freshRoot.dataset.revision);
      }
    };
  }
})();
