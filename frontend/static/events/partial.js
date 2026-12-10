/* 对比服务器快照，只更新变化的节点；客户端筛选、折叠及未保存表单留在原位。 */
(() => {
  const read = (url, options) => globalThis.EventSync ? globalThis.EventSync.read(url, options) : fetch(url, options);
  const scopeSelector = document.querySelector('#event-runtime') ? '#event-runtime' : 'main.admin-content';
  const scope = document.querySelector(scopeSelector);
  if (!scope) return;
  const baseline = new WeakMap(), signatures = new WeakMap(), drafts = new WeakSet(), deferred = new WeakSet();
  const volatile = new Set(['csrf', 'request_id', 'expected_revision']);
  let busy = false, reading = false, pending = false, writeVersion = 0, changes = new Set();
  const ignoredAttribute = (node, name) => name === 'data-revision' || name === 'data-partial-dirty' ||
    (node.nodeType === 1 && node.tagName === 'INPUT' && volatile.has(node.getAttribute('name')) && name === 'value');
  function signature(node) {
    if (signatures.has(node)) return signatures.get(node);
    // 子节点已经序列化，直接嵌入数组。再次 JSON.stringify 子签名会在每层
    // 重复转义引号与反斜杠，使完整赛程膨胀至数十亿字符并中断同步。
    const value = node.nodeType === 1
      ? '[' + JSON.stringify(node.tagName) + ',' + JSON.stringify([...node.attributes]
        .filter(attr => !ignoredAttribute(node, attr.name)).map(attr => [attr.name,attr.value]).sort()) +
        ',[' + [...node.childNodes].map(signature).join(',') + ']]'
      : JSON.stringify([node.nodeType, node.nodeValue]);
    signatures.set(node, value);
    return value;
  }
  function remember(current, source) {
    baseline.set(current, source);
    [...current.childNodes].forEach((child, index) => remember(child, source.childNodes[index]));
  }
  remember(scope, scope.cloneNode(true));
  const key = node => node.nodeType !== 1 ? '' : node.id || node.getAttribute('data-sync-key') ||
    (node.tagName === 'FORM' ? 'form:' + node.getAttribute('action') : '');
  const compatible = (a,b) => a.nodeType === b.nodeType && (a.nodeType !== 1 || a.tagName === b.tagName);
  function patch(current, incoming, savedForm) {
    const before = baseline.get(current);
    if (before && !deferred.has(current) && signature(before) === signature(incoming)) return;
    if (current.nodeType === 1 && current.tagName === 'FORM' && current !== savedForm &&
        (drafts.has(current) || current.dataset.partialDirty === 'true')) { deferred.add(current); return; }
    if (!compatible(current,incoming) || !before || current.nodeType === 1 && current.hasAttribute('data-partial-card')) {
      const fresh = incoming.cloneNode(true);
      remember(fresh, incoming);
      current.replaceWith(fresh);
      changes.add(fresh);
      return;
    }
    if (current.nodeType !== 1) {
      current.nodeValue = incoming.nodeValue; baseline.set(current,incoming); changes.add(current.parentElement); return;
    }
    const attributes = new Set([...before.attributes, ...incoming.attributes].map(attr => attr.name));
    for (const name of attributes) {
      if (ignoredAttribute(incoming,name) || name === 'open' && current.tagName === 'DETAILS') continue;
      if (before.getAttribute(name) === incoming.getAttribute(name)) continue;
      changes.add(current);
      if (incoming.hasAttribute(name)) current.setAttribute(name,incoming.getAttribute(name));
      else current.removeAttribute(name);
      if (name === 'value' && /^(INPUT|TEXTAREA)$/.test(current.tagName)) current.value = incoming.value;
      if (name === 'selected' && current.tagName === 'OPTION') current.selected = incoming.selected;
      if (name === 'checked' && current.tagName === 'INPUT') current.checked = incoming.checked;
    }
    const originals = [...current.childNodes], used = new Set();
    let cursor = current.firstChild;
    for (const next of incoming.childNodes) {
      const nextKey = key(next);
      let candidate = originals.find(node => !used.has(node) && (nextKey ? key(node) === nextKey : !key(node) && compatible(node,next)));
      if (!candidate) {
        candidate = next.cloneNode(true); remember(candidate,next);
        current.insertBefore(candidate,cursor);
        changes.add(candidate.nodeType === 1 ? candidate : current);
      } else {
        used.add(candidate);
        if (candidate !== cursor) current.insertBefore(candidate,cursor);
        const following = candidate.nextSibling;
        patch(candidate,next,savedForm);
        candidate = following ? following.previousSibling : current.lastChild;
      }
      cursor = candidate.nextSibling;
    }
    originals.forEach(node => { if (!used.has(node) && node.parentNode === current) { changes.add(current); node.remove(); } });
    baseline.set(current,incoming);
    if ([...current.childNodes].some(node => deferred.has(node))) deferred.add(current);
    else deferred.delete(current);
  }
  function apply(snapshot, options = {}) {
    if (options.canApply && !options.canApply()) return null;
    const next = snapshot.querySelector(scopeSelector);
    if (!next) throw new Error('当前登录状态或页面已变化，请重新进入。');
    const focus = document.activeElement;
    const focusId = focus?.id;
    const scroll = {x:window.scrollX,y:window.scrollY};
    const anchor = options.anchor?.isConnected ? options.anchor : focus?.closest?.('[id]');
    const anchorId = anchor?.id, anchorTop = anchor?.getBoundingClientRect().top;
    pending = false;
    changes = new Set();
    const savedForm = options.savedForm && (options.savedSignature === undefined || formSignature(options.savedForm) === options.savedSignature) ? options.savedForm : null;
    if (savedForm) { drafts.delete(savedForm); delete savedForm.dataset.partialDirty; }
    patch(scope,next,savedForm);
    pending = deferred.has(scope);
    if (next.dataset.revision !== undefined) scope.dataset.revision = next.dataset.revision;
    const csrf = next.querySelector('input[name="csrf"]')?.value;
    scope.querySelectorAll('input[name="csrf"]').forEach(input => { if (csrf) input.value = csrf; });
    scope.querySelectorAll('input[name="expected_revision"]').forEach(input => { input.value = scope.dataset.revision; });
    document.dispatchEvent(new CustomEvent('partial-updated',{detail:{changed:[...changes].filter(Boolean)}}));
    document.dispatchEvent(new Event('schedule-updated'));
    if (focusId && !focus?.isConnected) document.getElementById(focusId)?.focus({preventScroll:true});
    const restoredAnchor = anchorId && document.getElementById(anchorId);
    const delta = restoredAnchor && Number.isFinite(anchorTop) ? restoredAnchor.getBoundingClientRect().top - anchorTop : 0;
    window.scrollTo({left:scroll.x,top:scroll.y + delta,behavior:'instant'});
    return Number(next.dataset.revision);
  }
  async function refresh(options = {}) {
    const stamp = writeVersion;
    const response = await read(location.href,{credentials:'same-origin',cache:'no-store'});
    if (!response.ok || new URL(response.url || location.href).pathname !== location.pathname) throw new Error('暂时无法同步当前页面，请检查登录状态。');
    const snapshot = new DOMParser().parseFromString(await response.text(),'text/html');
    const result = apply(snapshot,{...options,canApply:() => stamp === writeVersion && (!options.canApply || options.canApply())});
    if (result !== null) globalThis.EventSync?.success();
    return result;
  }
  const formSignature = form => JSON.stringify([...new FormData(form)].filter(([name]) => !volatile.has(name)).map(([name,value]) => [name,typeof value === 'string' ? value : `${value.name}:${value.size}:${value.lastModified}`]));
  function feedback(form, submitter, message, failed = false) {
    const id = form.id;
    const stageId = form.closest('.stage')?.id || submitter?.closest('.stage')?.id ||
      (form.querySelector('[name="stage_id"]')?.value ? 'stage-' + form.querySelector('[name="stage_id"]').value : '');
    const container = id && document.getElementById(id) || stageId && document.getElementById(stageId) ||
      (form.isConnected && !form.hidden ? form : scope);
    let notice = container.querySelector('[data-partial-feedback]');
    if (!notice) { notice = document.createElement('div'); notice.dataset.partialFeedback = ''; notice.setAttribute('role','status'); container.append(notice); }
    notice.className = 'notice' + (failed ? ' error' : ''); notice.textContent = message;
  }
  document.addEventListener('input', event => {
    const form = event.target.closest('form');
    if (form && event.target.name && scope.contains(form)) drafts.add(form);
  });
  document.addEventListener('change', event => {
    const form = event.target.closest('form');
    if (form && event.target.name && scope.contains(form)) drafts.add(form);
  });
  document.addEventListener('submit', async event => {
    const form = event.target;
    if (event.defaultPrevented || !scope.contains(form) || form.matches('[data-lineup-form], [data-score-form], [data-referee-command]')) return;
    // name="action" 的表单控件会遮蔽 form.action，须直接读取 HTML 属性。
    const action = new URL(form.getAttribute('action') || location.href,location.href);
    if (action.origin !== location.origin || /\/(login|logout|change-password)(\/|$)/.test(action.pathname)) return;
    const get = (form.getAttribute('method') || 'get').toLowerCase() === 'get';
    if (get && action.pathname !== location.pathname) return;
    event.preventDefault();
    if (busy) return;
    busy = true; const stamp = ++writeVersion;
    const submitter = event.submitter;
    const submitted = formSignature(form);
    const anchor = form.closest('[data-partial-card]') || submitter?.closest('[data-partial-card]') || form.closest('[id]');
    const body = new FormData(form);
    if (submitter?.name) body.append(submitter.name,submitter.value);
    if (body.has('request_id')) body.set('request_id',crypto.randomUUID());
    let saved = false, savedMessage = '已保存。';
    if (submitter) submitter.disabled = true;
    try {
      if (get) {
        action.search = new URLSearchParams(body).toString();
        const response = await fetch(action,{credentials:'same-origin',cache:'no-store'});
        if (!response.ok) throw new Error('筛选暂时失败，请重试。');
        apply(new DOMParser().parseFromString(await response.text(),'text/html'),{savedForm:form,anchor});
        history.replaceState(null,'',action.pathname + action.search + location.hash);
      } else {
        const response = await fetch(action,{method:'POST',body,credentials:'same-origin',headers:{'X-Requested-With':'XMLHttpRequest'}});
        if ((response.headers.get('content-type') || '').includes('application/json')) {
          const result = await response.json();
          if (!response.ok || !result.ok) throw new Error(result.error || '操作未保存，请重试。');
          if (typeof result.message === 'string') savedMessage = result.message;
        } else {
          if (!response.ok) throw new Error('操作未保存，请重试。');
          const destination = new URL(response.url || action,location.href);
          if (destination.pathname !== location.pathname) { location.assign(destination.href); return; }
        }
        saved = true;
        await refresh({savedForm:form,savedSignature:submitted,anchor,canApply:() => stamp === writeVersion});
        feedback(form,submitter,form.isConnected && formSignature(form) !== submitted ? '已保存提交时的内容，后续修改尚未保存。' : savedMessage);
      }
    } catch (error) { feedback(form,submitter,saved ? '已保存，界面同步暂时失败，将自动重试。' : error.message,true); }
    finally { if (submitter?.isConnected) submitter.disabled = false; busy = false; }
  });
  window.EventPartial = {apply,refresh,signature:formSignature,get pending(){return pending;},get writing(){return busy;}};
  // 账号和赛事列表也使用同一套局部同步，筛选输入和未保存表单不会被轮询覆盖。
  if (scopeSelector === 'main.admin-content' && scope.querySelector('.data-table')) setInterval(async () => {
    if (busy || reading || document.hidden) return;
    reading = true; const stamp = writeVersion;
    try { await refresh({canApply:() => !busy && stamp === writeVersion}); } catch (_) { globalThis.EventSync?.failure(); }
    finally { reading = false; }
  },5000);
})();
