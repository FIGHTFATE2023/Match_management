/* 新增画面同步到列表后，用一秒边框提示定位新卡片。 */
(() => {
  const panel = document.querySelector('.live-admin-panel');
  if (!panel) return;
  const cards = () => panel.querySelectorAll('[data-live-feed-id]');
  let known = new Set([...cards()].map(card => card.dataset.liveFeedId));
  document.addEventListener('partial-updated', () => {
    const current = new Set();
    cards().forEach(card => {
      const id = card.dataset.liveFeedId;
      current.add(id);
      if (known.has(id)) return;
      card.classList.add('is-new-feed');
      card.addEventListener('animationend', () => card.classList.remove('is-new-feed'), {once:true});
    });
    known = current;
  });
})();
