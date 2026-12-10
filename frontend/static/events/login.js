/* 分步登录：身份选择 -> 选手/观众表单（纯前端切换，校验交给后端） */
(function () {
  const card = document.querySelector('.login-card');
  const steps = {
    role: document.getElementById('step-role'),
    person: document.getElementById('step-person'),
    spectator: document.getElementById('step-spectator')
  };

  function show(name) {
    const target = steps[name] ? name : 'role';
    Object.keys(steps).forEach(function (key) {
      if (steps[key]) steps[key].hidden = key !== target;
    });
    if (target !== 'role') {
      const input = steps[target].querySelector('input[type="text"]');
      if (input) input.focus();
    }
  }

  document.querySelectorAll('[data-next]').forEach(function (button) {
    button.addEventListener('click', function () { show(button.dataset.next); });
  });
  document.querySelectorAll('[data-back]').forEach(function (button) {
    button.addEventListener('click', function () { show('role'); });
  });

  show(card ? card.dataset.initial : 'role');
})();
