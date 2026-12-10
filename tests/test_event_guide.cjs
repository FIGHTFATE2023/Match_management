const assert=require('node:assert/strict'),fs=require('node:fs'),{spawnSync}=require('node:child_process');
let JSDOM;try{({JSDOM}=require('jsdom'));}catch(_){({JSDOM}=require('../.local/partial-ui-tests/node_modules/jsdom'));}
const python=fs.existsSync('.venv/Scripts/python.exe')?'.venv/Scripts/python.exe':'.venv/bin/python';
const fixture=spawnSync(python,['-c',`import sys,json
sys.path.insert(0,'tests')
from test_runtime_interface import RuntimeInterfaceTests
t=RuntimeInterfaceTests();t.setUp()
try:
 t.admin('publish_stage',stage_id=t.stage)
 v=t.service.view(t.eid,admin=True);match=v['stages'][0]['matches'][0]
 for entry in v['entries']:
  payload={'match_id':match['id'],'entry_id':entry['id']}
  t.admin('save_lineup',**payload,assignments={'1':[entry['captain']]});t.admin('publish_lineup',**payload)
 t.login('队1甲');before=t.client.get(t.base+'/home').get_data(as_text=True)
 ref=t.service.login(t.eid,'裁判甲','1234')
 sid=t.service.command(t.eid,'start_project',{'project_id':match['projects'][0]['id'],'court':'测试'},person_id=ref)['set_id']
 for _ in range(11):t.service.command(t.eid,'add_point',{'set_id':sid,'side':'a'},person_id=ref)
 t.service.command(t.eid,'finish_set',{'set_id':sid},person_id=ref)
 after=t.client.get(t.base+'/home').get_data(as_text=True)
 print(json.dumps(dict(before=before,after=after,revision=t.service.view(t.eid,admin=True)['revision']),ensure_ascii=False))
finally:t.doCleanups()`],{encoding:'utf8',env:{...process.env,PYTHONIOENCODING:'utf-8'},maxBuffer:4*1024*1024});
assert.equal(fixture.status,0,fixture.stderr);const pages=JSON.parse(fixture.stdout);
(async()=>{
 const dom=new JSDOM(pages.before,{url:'https://test.local/home',runScripts:'outside-only',pretendToBeVisual:true});
 const w=dom.window,d=w.document,intervals=[];
 w.setInterval=fn=>{intervals.push(fn);return intervals.length;};
 w.fetch=async url=>String(url).endsWith('/revision')?{ok:true,json:async()=>({revision:pages.revision})}:{ok:true,text:async()=>pages.after};
 w.eval(fs.readFileSync('frontend/static/events/runtime.js','utf8'));
 const guide=d.getElementById('event-guide'),details=guide.querySelector('details'),summary=details.querySelector('summary');
 details.open=true;summary.focus();
 const toggle=d.getElementById('event-guide-toggle'),body=d.getElementById('event-guide-body');
 assert.equal(toggle.getAttribute('aria-expanded'),'false');
 assert.equal(body.hidden,true);
 toggle.click();assert.equal(body.hidden,false);
 toggle.focus();toggle.click();
 assert.equal(body.hidden,true);
 assert.equal(toggle.getAttribute('aria-label'),'展开比赛说明');
 assert.notEqual(guide.querySelector('.guide-stage .badge').textContent,'已完成');
 await intervals[0]();
 const next=d.getElementById('event-guide');
 assert.equal(next.querySelector('.guide-stage .badge').textContent,'已完成');
 assert.equal(next.querySelector('details').open,true);
 assert.equal(next.querySelector('#event-guide-body').hidden,true);
 assert.equal(next.querySelector('[data-guide-toggle]').getAttribute('aria-expanded'),'false');
 assert.equal(d.activeElement.id,toggle.id);
 next.querySelector('[data-guide-toggle]').click();
 assert.equal(next.querySelector('#event-guide-body').hidden,false);
 assert.equal(next.querySelector('[data-guide-toggle]').getAttribute('aria-label'),'收起比赛说明');
 dom.window.close();
 console.log('Event guide: stage status updates from real completed-match snapshot; detail expansion and keyboard focus retained');
})().catch(e=>{console.error(e);process.exitCode=1;});
