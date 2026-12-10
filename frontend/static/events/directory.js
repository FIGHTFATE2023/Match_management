(() => {
  const root = document.querySelector('[data-directory]');
  if (!root) return;
  const input = root.querySelector('[data-directory-search]');
  const openCards = new Map();
  const searchCards = new Map();
  let lastNeedle = '';
  const normalize = value => value.normalize('NFKC').trim().toLocaleLowerCase();
  function apply() {
    const needle = normalize(input.value);
    if (needle !== lastNeedle) { searchCards.clear(); lastNeedle = needle; }
    const cards = [...root.querySelectorAll('[data-directory-card]')];
    let count = 0;
    cards.forEach(card => {
      card.hidden = !!needle && !normalize(card.dataset.search).includes(needle);
      if (!card.hidden) count++;
      const details = card.querySelector('details');
      if (!details) return;
      const teamMatch = normalize(card.dataset.entryName).includes(needle);
      card.querySelectorAll('[data-directory-member]').forEach(member => {
        member.hidden = !!needle && !teamMatch && !normalize(member.dataset.memberName).includes(needle);
      });
      details.open = needle ? (searchCards.get(card.id) ?? !card.hidden) : !!openCards.get(card.id);
    });
    const status = root.querySelector('[data-directory-count]');
    const message = `显示 ${count} / ${cards.length} ${root.dataset.directoryUnit}`;
    if (status.textContent !== message) status.textContent = message;
    root.querySelector('[data-directory-empty]').hidden = count !== 0 || cards.length === 0;
    root.querySelector('[data-directory-clear]').hidden = !input.value;
  }
  input.addEventListener('input',apply);
  root.addEventListener('click',event => {
    if (event.target.closest('[data-directory-clear]')) { input.value = ''; apply(); input.focus(); }
    const summary = event.target.closest('summary');
    if (summary) (normalize(input.value) ? searchCards : openCards).set(summary.closest('[data-directory-card]').id,!summary.parentElement.open);
  });
  document.addEventListener('partial-updated',apply);
  apply();
})();
