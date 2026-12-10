const assert=require('node:assert/strict'),fs=require('node:fs'),{spawnSync}=require('node:child_process');
let JSDOM;try{({JSDOM}=require('jsdom'));}catch(_){({JSDOM}=require('../.local/partial-ui-tests/node_modules/jsdom'));}
const python=fs.existsSync('.venv/Scripts/python.exe')?'.venv/Scripts/python.exe':'.venv/bin/python';
const fixture=spawnSync(python,['-c',`import sys,json
sys.path.insert(0,'tests')
from test_nav_live import NavLiveTests
t=NavLiveTests();t.setUp()
try:
 draft=t.own()[-1]
 t.service.command(t.eid,'unpublish_lineup',{'match_id':draft['id'],'entry_id':t.entry['id']},person_id=t.captain)
 before=t.client.get(t.base).get_data(as_text=True)
 sid=t.start(t.source['projects'][0]);started=t.client.get(t.base).get_data(as_text=True);start_revision=t.view()['revision']
 t.finish(sid);ended=t.client.get(t.base).get_data(as_text=True);end_revision=t.view()['revision']
 print(json.dumps(dict(before=before,started=started,ended=ended,start_revision=start_revision,end_revision=end_revision),ensure_ascii=False))
finally:t.doCleanups()`],{encoding:'utf8',env:{...process.env,PYTHONIOENCODING:'utf-8'},maxBuffer:4*1024*1024});
assert.equal(fixture.status,0,fixture.stderr);
const pages=JSON.parse(fixture.stdout);
(async()=>{
 const dom=new JSDOM(pages.before,{url:'https://test.local/home',runScripts:'outside-only',pretendToBeVisual:true});
 const w=dom.window,d=w.document,intervals=[];
 w.setInterval=fn=>{intervals.push(fn);return intervals.length;};
 let snapshot=pages.started,revision=pages.start_revision;
 w.fetch=async url=>String(url).endsWith('/revision')?{ok:true,json:async()=>({revision})}:{ok:true,text:async()=>snapshot};
 w.eval(fs.readFileSync('frontend/static/events/runtime.js','utf8'));
 const link=d.querySelector('[data-schedule-link]'),dot=link.querySelector('[data-schedule-live]');
 const form=d.querySelector('form[id^="bulk-lineup-"]'),select=form.querySelector('select');
 const details=form.closest('details');details.open=true;
 select.value=[...select.options].find(o=>o.value).value;select.focus();
 select.dispatchEvent(new w.Event('input',{bubbles:true}));
 const selected=select.value;
 assert.equal(dot.hidden,true);
 await intervals[0]();
 assert.equal(d.querySelector('[data-schedule-link]'),link);
 assert.equal(dot.hidden,false);
 assert.match(link.getAttribute('aria-label'),/正在进行/);
 assert.equal(d.querySelector('form[id^="bulk-lineup-"] select').value,selected);
 assert.equal(d.querySelector('.bulk-lineup-editor').open,true);
 snapshot=pages.ended;revision=pages.end_revision;
 await intervals[0]();
 assert.equal(dot.hidden,true);
 assert.equal(link.getAttribute('aria-label'),'查看赛程');
 assert.equal(d.querySelector('form[id^="bulk-lineup-"] select').value,selected);
 // 迟到的旧快照不能重新点亮已经结束的小局。
 snapshot=pages.started;revision=pages.start_revision;
 await intervals[0]();
 assert.equal(dot.hidden,true);
 assert.equal(Number(d.querySelector('#event-runtime').dataset.revision),pages.end_revision);
 dom.window.close();
 // 独立导航同步不依赖 runtime.js，也适用于直播、裁判台和竞猜各自的轮询。
 for (const page of ['live','referee','guess','standings']) {
  const dom=new JSDOM(pages.before,{url:'https://test.local/'+page,runScripts:'outside-only',pretendToBeVisual:true});
  const w=dom.window,d=w.document,ticks=[];
  const root=d.querySelector('#event-runtime');root.setAttribute('data-'+page+'-page','');
  const link=d.querySelector('[data-schedule-link]'),dot=link.querySelector('[data-schedule-live]');
  const input=d.querySelector('select');input.focus();const selected=input.value;
  let revision=Number(root.dataset.revision),snapshot=pages.before,reads=0,fail=false;
  w.setInterval=fn=>{ticks.push(fn);};
  w.fetch=async url=>{
   if(String(url).endsWith('/revision'))return {ok:!fail,json:async()=>({revision})};
   reads++;return {ok:true,text:async()=>snapshot};
  };
  const flush=async()=>{for(let i=0;i<5;i++)await new Promise(resolve=>setImmediate(resolve));};
  w.eval(fs.readFileSync('frontend/static/events/nav-live.js','utf8'));await flush();
  assert.equal(reads,0,'unchanged revision does not fetch a schedule snapshot');
  assert.equal(dot.hidden,true);
  revision=pages.start_revision;snapshot=pages.started;
  await ticks[0]();assert.equal(dot.hidden,false,page+' shows a new active match without navigating');
  assert.match(link.getAttribute('aria-label'),/正在进行/);
  dot.hidden=true;d.dispatchEvent(new w.Event('partial-updated'));
  assert.equal(dot.hidden,false,'slower content sync cannot overwrite newer navigation state');
  assert.equal(d.activeElement,input);assert.equal(input.value,selected);
  revision=pages.end_revision;snapshot=pages.started;
  await ticks[0]();assert.equal(dot.hidden,false,'stale snapshot is ignored and remains retryable');
  snapshot=pages.ended;fail=true;
  await ticks[0]();assert.equal(dot.hidden,false,'network failure preserves the last known state');
  fail=false;w.dispatchEvent(new w.Event('focus'));await flush();
  assert.equal(dot.hidden,true,'focus retries the same revision and clears the ended match');
  assert.equal(link.getAttribute('aria-label'),'查看赛程');
  assert.equal(d.querySelector('[data-schedule-link]'),link);
  assert.equal(Number(root.dataset.revision),Number(new w.DOMParser().parseFromString(pages.before,'text/html').querySelector('#event-runtime').dataset.revision),'navigation sync does not advance the page content revision');
  revision=pages.start_revision;snapshot=pages.started;
  await ticks[0]();assert.equal(dot.hidden,true,'old revision cannot relight the marker');
  dom.window.close();
 }
 console.log('Live navigation: real start/finish snapshots update marker and accessible label without replacing link or losing drafts; stale snapshots ignored');
})().catch(e=>{console.error(e);process.exitCode=1;});
