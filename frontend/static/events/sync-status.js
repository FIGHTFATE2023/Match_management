/* 只标记已确认读取的状态；重连不会重放任何写入。 */
(() => {
  const box = document.getElementById('event-sync-status');
  if (!box) return;
  const label = box.querySelector('.sync-state'), time = box.querySelector('.sync-time');
  const retry = box.querySelector('.sync-retry');
  let last = Date.now(), state = 'synced';
  function display(next) {
    state = next; box.dataset.state = next;
    const message = {synced:'已同步',offline:'连接中断，当前可能为旧赛况',reconnecting:'正在重新连接',delayed:'同步延迟，正在获取最新赛况'}[next];
    if (label.textContent !== message) label.textContent = message;
    retry.hidden = next === 'synced';
    retry.disabled = next === 'reconnecting';
    time.textContent = '最近获取 ' + new Date(last).toLocaleTimeString('zh-CN',{hour12:false});
  }
  const success = () => { last = Date.now(); display('synced'); };
  const failure = () => display('offline');
  const checking = () => { if (state !== 'synced') display('reconnecting'); };
  async function read(url, options = {}) {
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(),12000);
    try {
      const response = await fetch(url,{...options,signal:controller.signal});
      if (!response.ok) throw new Error('暂时无法获取最新赛况');
      // 超时覆盖响应体，避免网络半断开时轮询一直占用。
      const body = await response.text();
      return {ok:true,status:response.status,url:response.url,headers:response.headers,
        text:async () => body,json:async () => JSON.parse(body)};
    } catch (error) { failure(); throw error; }
    finally { clearTimeout(timer); }
  }
  function reconnect() {
    checking();
    document.dispatchEvent(new Event('event-sync-retry'));
  }
  retry.addEventListener('click',reconnect);
  window.addEventListener('offline',failure);
  window.addEventListener('online',reconnect);
  document.addEventListener('visibilitychange',() => { if (!document.hidden) reconnect(); });
  setInterval(() => { if (!document.hidden && ['synced','reconnecting'].includes(state) && Date.now() - last > 15000) display('delayed'); },5000);
  window.EventSync = {read,success,failure,checking};
  display(navigator.onLine === false ? 'offline' : 'synced');
})();
