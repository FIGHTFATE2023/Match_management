(() => {
  const initialized = new WeakSet();
  function initialize() {
  document.querySelectorAll('[data-group-planner]').forEach(planner => {
    if (initialized.has(planner)) return;
    initialized.add(planner);
    const form = planner.closest('form');
    const stage = planner.closest('.stage');
    const input = planner.querySelector('input[name="groups"]');
    const original = input.value;
    let groups = JSON.parse(original), selected = '';
    const names = new Map(JSON.parse(planner.querySelector('[data-group-entries]').textContent).map(entry => [entry.id, entry.name]));
    const target = planner.querySelector('[data-group-target]');
    const swap = planner.querySelector('[data-group-swap]');
    const reset = planner.querySelector('[data-group-reset]');
    const status = planner.querySelector('[data-group-status]');
    const publish = stage.querySelector('[data-stage-publish]') || stage.querySelector('form[action$="/publish_stage"] button');
    const originalLayout = JSON.stringify(groups);
    function position(entry) {
      for (const [label, members] of Object.entries(groups)) {
        const index = members.indexOf(entry);
        if (index !== -1) return {label, index};
      }
      return null;
    }
    function render(message = '') {
      input.value = JSON.stringify(groups);
      const dirty = input.value !== originalLayout;
      form.dataset.partialDirty = String(dirty);
      planner.querySelectorAll('[data-group-members]').forEach(container => {
        const buttons = groups[container.dataset.groupLabel].map(entry => {
          const button = document.createElement('button');
          button.type = 'button'; button.className = 'group-entry';
          button.dataset.groupEntry = entry; button.textContent = names.get(entry) || '';
          button.setAttribute('aria-pressed', String(entry === selected));
          return button;
        });
        container.replaceChildren(...buttons);
      });
      const source = position(selected);
      planner.querySelector('[data-group-selected]').textContent = source
        ? `已选择：${source.label}组 · 第${source.index + 1}位 · ${names.get(selected)}` : '请先选择要调整的参赛方';
      const placeholder = document.createElement('option');
      placeholder.value = ''; placeholder.textContent = '请选择要交换位置的参赛方';
      target.replaceChildren(placeholder);
      for (const [label, members] of Object.entries(groups)) {
        const group = document.createElement('optgroup'); group.label = label + '组';
        members.forEach((entry, index) => {
          if (entry === selected) return;
          const option = document.createElement('option');
          option.value = entry; option.textContent = `第${index + 1}位 · ${names.get(entry)}`;
          group.append(option);
        });
        target.append(group);
      }
      target.disabled = !source; swap.disabled = true; reset.disabled = !dirty;
      if (publish) {
        publish.disabled = dirty;
        publish.title = dirty ? '请先保存或撤销分组调整，再发布赛程。' : '';
      }
      status.textContent = message || (dirty ? '分组已调整，请保存编排后再发布赛程。' : '当前分组已保存。');
    }
    planner.addEventListener('click', event => {
      const button = event.target.closest('[data-group-entry]');
      if (!button) return;
      selected = button.dataset.groupEntry;
      render();
      planner.querySelector(`[data-group-entry="${selected}"]`).focus();
    });
    target.addEventListener('change', () => { swap.disabled = !selected || !target.value || selected === target.value; });
    swap.addEventListener('click', () => {
      const a = position(selected), b = position(target.value);
      if (!a || !b || selected === target.value) return;
      const other = target.value;
      [groups[a.label][a.index], groups[b.label][b.index]] = [other, selected];
      render(`已交换 ${names.get(selected)} 与 ${names.get(other)} 的位置，请保存编排。`);
    });
    reset.addEventListener('click', () => { groups = JSON.parse(original); selected = ''; render('已撤销未保存的调整。'); });
    form.addEventListener('submit', () => { input.value = JSON.stringify(groups); });
    render();
  });
  document.querySelectorAll('[data-draw-planner]').forEach(planner => {
    if (initialized.has(planner)) return;
    initialized.add(planner);
    const slots = [...planner.querySelectorAll('[data-draw-slot]')];
    const form = planner.closest('form');
    const button = form.querySelector('button.primary');
    const status = planner.querySelector('[data-draw-status]');
    const entryCount = Number(planner.dataset.entryCount);

    function refresh() {
      const selected = slots.map(slot => slot.value).filter(value => value && value !== '__bye__');
      const unique = new Set(selected);
      const duplicate = unique.size !== selected.length;
      const byes = slots.filter(slot => slot.value === '__bye__').length;
      const excessByes = byes > slots.length - entryCount;
      slots.forEach(slot => {
        const repeated = slot.value && slot.value !== '__bye__' && selected.filter(value => value === slot.value).length > 1;
        slot.setCustomValidity(repeated ? '每名参赛方只能选择一次。' : excessByes && slot.value === '__bye__' ? '轮空数量超过本阶段空签数。' : '');
        if (repeated || excessByes && slot.value === '__bye__') slot.setAttribute('aria-invalid', 'true');
        else slot.removeAttribute('aria-invalid');
        [...slot.options].forEach(option => {
          option.disabled = option.value && option.value !== '__bye__' && option.value !== slot.value && unique.has(option.value);
        });
      });
      planner.querySelectorAll('.draw-pair').forEach(pair => {
        const sides = [...pair.querySelectorAll('[data-draw-slot]')];
        const labels = sides.map(slot => slot.value ? slot.options[slot.selectedIndex].textContent : '待选择');
        let text = labels.join(' VS ');
        if (sides.every(slot => slot.value === '__bye__')) text = '双方轮空 · 本场不比赛';
        else if (sides.every(slot => slot.value) && sides.some(slot => slot.value === '__bye__')) {
          text = labels[sides[0].value === '__bye__' ? 1 : 0] + ' · 首轮轮空晋级';
        }
        pair.querySelector('[data-draw-preview]').textContent = text;
      });
      button.disabled = slots.some(slot => !slot.value) || duplicate || excessByes || unique.size !== entryCount;
      status.classList.toggle('is-error', duplicate || excessByes);
      status.textContent = duplicate ? '参赛方重复，请调整签位。' : excessByes ? '轮空数量过多，请选择剩余参赛方。'
        : `已安排 ${unique.size}/${entryCount} 名参赛方，轮空 ${byes}/${slots.length - entryCount} 个。`
          + (button.disabled ? ' 请选择全部签位。' : ' 对阵已完整，可保存编排。');
    }
    planner.addEventListener('change', refresh);
    form.addEventListener('submit', event => {
      refresh();
      if (button.disabled) event.preventDefault();
    });
    refresh();
  });
  }
  document.addEventListener('partial-updated', initialize);
  initialize();
})();
