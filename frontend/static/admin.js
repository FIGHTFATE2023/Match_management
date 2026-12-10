/* 后台通用确认：编辑表单提交前确认、删除/启停按钮点击前确认。 */
(function () {
  'use strict';

  document.addEventListener('submit', function (event) {
    var form = event.target;
    var message = form.getAttribute && form.getAttribute('data-confirm');
    if (message && !window.confirm(message)) {
      event.preventDefault();
    }
  });

  document.addEventListener('click', function (event) {
    var target = event.target;
    var button = target && target.closest ? target.closest('[data-confirm-click]') : null;
    if (button) {
      var message = button.getAttribute('data-confirm-click');
      if (message && !window.confirm(message)) {
        event.preventDefault();
      }
    }
  });

  // 错误保留到用户主动关闭；只有成功消息自动收起。
  document.querySelectorAll('.flash-error').forEach(function (notice) {
    notice.setAttribute('role','alert');
    var close = document.createElement('button');
    close.type = 'button'; close.className = 'flash-close'; close.textContent = '关闭';
    close.setAttribute('aria-label','关闭错误提示');
    close.addEventListener('click',function () { notice.remove(); });
    notice.append(close);
  });
  var notices = document.querySelectorAll('.flash-ok');
  if (notices.length) {
    window.setTimeout(function () {
      notices.forEach(function (node) { node.style.opacity = '0'; });
      window.setTimeout(function () {
        notices.forEach(function (node) { if (node.parentNode) node.parentNode.removeChild(node); });
      }, 400);
    }, 4200);
  }
})();

// 切换账号表头筛选时，从第一页显示组合筛选结果。
document.addEventListener('change', function (event) {
  if (event.target.matches('[data-account-event-filter]') && event.target.form) {
    document.getElementById('account-team').value = '';
    event.target.form.requestSubmit();
  } else if (event.target.matches('[data-account-filter]') && event.target.form) {
    event.target.form.requestSubmit();
  }
});
