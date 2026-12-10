const assert=require('node:assert/strict'),fs=require('node:fs'),{spawnSync}=require('node:child_process');
let JSDOM;try{({JSDOM}=require('jsdom'));}catch(_){({JSDOM}=require('../.local/partial-ui-tests/node_modules/jsdom'));}
const python=fs.existsSync('.venv/Scripts/python.exe')?'.venv/Scripts/python.exe':'.venv/bin/python';
const fixture=spawnSync(python,['-c',`import sys,json
sys.path.insert(0,'tests')
from test_nav_live import NavLiveTests
from event_runtime.errors import EventError
t=NavLiveTests();t.setUp()
try:
 def snapshot():return {'html':t.client.get(t.base+'/schedule').get_data(as_text=True),'revision':t.view()['revision']}
 payload={'match_id':t.source['id'],'entry_id':t.entry['id']}
 other=t.own()[1]
 pages=[snapshot()]
 t.service.command(t.eid,'unpublish_lineup',payload,person_id=t.captain);pages.append(snapshot())
 viewer=t.service.login(t.eid,'观众检查','1234')
 t.service.command(t.eid,'save_guess',{'kind':'set','project_id':other['projects'][0]['id'],'number':1,'pick':other['entry_a']},person_id=viewer)
 try:
  t.service.command(t.eid,'save_guess',{'kind':'set','project_id':t.source['projects'][0]['id'],'number':1,'pick':t.source['entry_a']},person_id=viewer)
  raise AssertionError('Withdrawn match accepted a guess')
 except EventError:pass
 t.service.command(t.eid,'publish_lineup',payload,person_id=t.captain);pages.append(snapshot())
 sid=t.start(t.source['projects'][0]);pages.append(snapshot())
 t.service.command(t.eid,'unpublish_lineup',payload,person_id=t.captain);pages.append(snapshot())
 t.finish(sid);pages.append(snapshot())
 print(json.dumps({'pages':pages,'base':t.base,'match':t.source['id'],'project':t.source['projects'][0]['id'],'other':other['id']},ensure_ascii=False))
finally:t.doCleanups()`],{encoding:'utf8',env:{...process.env,PYTHONIOENCODING:'utf-8'},maxBuffer:8*1024*1024});
assert.equal(fixture.status,0,fixture.stderr);
const data=JSON.parse(fixture.stdout);
(async()=>{
 const dom=new JSDOM(data.pages[0].html,{url:'https://test.local'+data.base+'/schedule',runScripts:'outside-only',pretendToBeVisual:true});
 const w=dom.window,d=w.document,intervals=[];
 w.scrollTo=()=>{};w.ResizeObserver=class{observe(){}disconnect(){}};w.setInterval=(fn,ms)=>{intervals.push({fn,ms});return intervals.length;};
 let incoming=data.pages[0];
 w.fetch=async url=>String(url).endsWith('/revision')?{ok:true,json:async()=>({revision:incoming.revision})}:{ok:true,text:async()=>incoming.html,url:w.location.href};
 for(const name of ['partial','runtime','schedule'])w.eval(fs.readFileSync('frontend/static/events/'+name+'.js','utf8'));
 const poll=intervals.find(x=>x.ms===1000).fn;
 const other=d.getElementById('schedule-match-'+data.other),otherProject=other.querySelector('[data-schedule-game]');
 assert.equal(d.querySelectorAll('[data-schedule-match]').length,6);
 d.querySelectorAll('[data-schedule-game]').forEach(card=>{
  assert.ok(card.querySelector('.score-card-body.is-pending'));
  assert.equal(card.querySelector('[data-score-center]'),null); // 未开赛卡片不再出现下方第二个 VS。
 });
 for(let i=1;i<data.pages.length;i++){
  incoming=data.pages[i];await poll();
  assert.equal(d.getElementById('schedule-match-'+data.other),other);
  assert.equal(other.querySelector('[data-schedule-game]'),otherProject);
  assert.equal(other.hidden,false);
  const affected=d.getElementById('schedule-match-'+data.match);
  if(i===1){assert.equal(affected,null);assert.equal(d.querySelectorAll('[data-schedule-match]').length,5);}
  else{
   assert.ok(affected);
   assert.equal(affected.querySelectorAll('[data-schedule-game]').length,i>=4?1:3);
   if(i>=3)assert.ok(d.getElementById('schedule-project-'+data.project).querySelector('[data-score-center] strong'));
  }
 }
 dom.window.close();
 console.log('Schedule withdrawal: only affected match/project cards hidden; unaffected nodes retained; played records and score centers preserved; unpublished VS duplication removed; unaffected guesses remain available');
})().catch(e=>{console.error(e);process.exitCode=1;});
