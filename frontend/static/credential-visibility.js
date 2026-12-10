// 为验证码输入框提供独立的显示／隐藏操作，不改变值或校验规则。
(() => {
  let sequence = 0;
  function initialize() {
  document.querySelectorAll('input[type="password"]').forEach(input => {
    if (input.closest('.credential-field')) return;
    const label = input.labels?.[0]?.textContent.trim() || '验证码';
    if (!input.getAttribute('aria-label') && !input.getAttribute('aria-labelledby')) input.setAttribute('aria-label', label);
    if (!input.id) {
      let id;
      do { id = `credential-${++sequence}`; } while (document.getElementById(id));
      input.id = id;
    }
    const wrapper = document.createElement('span');
    wrapper.className = 'credential-field';
    const button = document.createElement('button');
    button.type = 'button';
    button.className = 'credential-visibility-toggle';
    button.setAttribute('aria-controls', input.id);
    button.setAttribute('aria-label', '显示' + label);
    button.setAttribute('aria-pressed', 'false');
    button.innerHTML = '<svg width="20" height="20" viewBox="0 0 24 24" aria-hidden="true" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round"><path d="M2 12s3.5-7 10-7 10 7 10 7-3.5 7-10 7S2 12 2 12Z"/><circle cx="12" cy="12" r="3"/><path class="credential-eye-slash" d="m3 3 18 18"/></svg>';
    const focused = document.activeElement === input;
    input.before(wrapper);
    wrapper.append(input, button);
    if (focused) input.focus({preventScroll:true});
    button.addEventListener('click', event => {
      event.preventDefault();
      const start = input.selectionStart, end = input.selectionEnd;
      const visible = input.type === 'password';
      input.type = visible ? 'text' : 'password';
      button.setAttribute('aria-label', (visible ? '隐藏' : '显示') + label);
      button.setAttribute('aria-pressed', String(visible));
      input.focus({preventScroll:true});
      if (typeof start === 'number' && typeof end === 'number') input.setSelectionRange(start, end);
    });
  });
  }
  document.addEventListener?.('partial-updated',initialize);
  initialize();
})();
