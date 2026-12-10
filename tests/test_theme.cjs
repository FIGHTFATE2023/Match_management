const assert=require('node:assert/strict'),fs=require('node:fs'),{spawnSync}=require('node:child_process');
let JSDOM;try{({JSDOM}=require('jsdom'));}catch(_){({JSDOM}=require('../.local/partial-ui-tests/node_modules/jsdom'));}
const python=fs.existsSync('.venv/Scripts/python.exe')?'.venv/Scripts/python.exe':'.venv/bin/python';
const fixture=spawnSync(python,['-c',`import sys,json
sys.path.insert(0,'tests')
from test_runtime_interface import RuntimeInterfaceTests
t=RuntimeInterfaceTests();t.setUp()
try:
 index=t.client.get('/events/').get_data(as_text=True)
 login=t.client.get(t.base+'/login').get_data(as_text=True)
 t.login('队1甲');home=t.client.get(t.base).get_data(as_text=True)
 print(json.dumps(dict(index=index,login=login,home=home),ensure_ascii=False))
finally:t.doCleanups()`],{encoding:'utf8',env:{...process.env,PYTHONIOENCODING:'utf-8'},maxBuffer:4*1024*1024});
assert.equal(fixture.status,0,fixture.stderr);
const pages=JSON.parse(fixture.stdout),script=fs.readFileSync('frontend/static/events/theme.js','utf8');
function setup(html,saved,blocked=false){
 const dom=new JSDOM(html,{url:'https://events.test/events/',runScripts:'outside-only'}),w=dom.window;
 if(saved)w.localStorage.setItem('event-theme',saved);
 if(blocked)Object.defineProperty(w,'localStorage',{get(){throw new Error('Storage unavailable');}});
 w.eval(script);
 // 主题应在正文初始化前就已应用，避免跳转时闪回深色。
 assert.equal(w.document.documentElement.dataset.theme,saved==='light'?'light':'dark');
 w.document.dispatchEvent(new w.Event('DOMContentLoaded'));
 return {dom,w,d:w.document,button:w.document.querySelector('[data-theme-toggle]')};
}
for(const [name,html] of Object.entries(pages)){
 const s=setup(html);
 assert.equal(s.d.querySelectorAll('[data-theme-toggle]').length,1,name);
 assert.equal(s.button.type,'button');
 assert.equal(s.button.getAttribute('role'),'switch');
 assert.equal(s.button.getAttribute('aria-checked'),'true');
 assert.ok(s.button.querySelector('.theme-sun'));
 assert.ok(s.button.querySelector('.theme-moon'));
 assert.equal([...s.d.querySelectorAll('.head-actions a')].some(a=>a.textContent==='赛事列表'),false);
 assert.equal(s.d.documentElement.hasAttribute('data-theme-ready'),true);
 const form=s.d.querySelector('form'),input=form?.querySelector('input:not([type=hidden])');
 if(input){input.value='未保存内容';input.focus();}
 let submits=0;s.d.addEventListener('submit',()=>submits++);
 s.button.click();
 assert.equal(s.d.documentElement.dataset.theme,'light');
 assert.equal(s.button.getAttribute('aria-checked'),'false');
 assert.equal(s.button.title,'切换到深色模式');
 assert.equal(s.w.localStorage.getItem('event-theme'),'light');
 assert.equal(submits,0);
 if(input){assert.equal(input.value,'未保存内容');assert.equal(s.d.activeElement,input);}
 s.button.click();assert.equal(s.d.documentElement.dataset.theme,'dark');
 assert.equal(s.w.localStorage.getItem('event-theme'),'dark');
 s.dom.window.close();
}
const remembered=setup(pages.home,'light');
assert.equal(remembered.button.getAttribute('aria-checked'),'false');
remembered.w.dispatchEvent(new remembered.w.StorageEvent('storage',{key:'event-theme',newValue:'dark'}));
assert.equal(remembered.d.documentElement.dataset.theme,'dark');
assert.equal(remembered.button.getAttribute('aria-checked'),'true');
remembered.dom.window.close();
const blocked=setup(pages.index,null,true);blocked.button.click();
assert.equal(blocked.d.documentElement.dataset.theme,'light');blocked.dom.window.close();
console.log('Theme: real index/login/home pages, early restore, two-way toggle, persistence, tab sync, inaccessible storage fallback and intact forms passed');
