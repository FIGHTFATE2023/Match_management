/* Real Flask snapshots and the same polling/controller scripts as the schedule page. */
const assert=require('node:assert/strict'),fs=require('node:fs'),{spawnSync}=require('node:child_process');
let JSDOM;try{({JSDOM}=require('jsdom'));}catch(_){({JSDOM}=require('../.local/partial-ui-tests/node_modules/jsdom'));}
const python=fs.existsSync('.venv/Scripts/python.exe')?'.venv/Scripts/python.exe':'.venv/bin/python';
const fixture=spawnSync(python,['-c',`import sys,json
sys.path.insert(0,'tests')
from test_referee_desk import RefereeDeskTests
t=RefereeDeskTests();t.setUp()
try:
 first,second=t.create(chase=False)
 def snapshot(): return {'html':t.client.get(t.base+'/schedule').get_data(as_text=True),'revision':t.view()['revision']}
 pages=[snapshot()]
 sid=t.command('start_project',project_id=first,court='1号场')['set_id'];pages.append(snapshot())
 t.command('add_point',set_id=sid,side='b');pages.append(snapshot())
 t.command('add_point',set_id=sid,side='a');pages.append(snapshot())
 t.command('cancel_set',set_id=sid,set_version=2,acknowledge=True);pages.append(snapshot())
 base=t.base
 from test_event_runtime import configuration,planning
 eid=t.service.import_config(configuration(count=4,kinds=(planning.RR,)),True)['event_id']
 stage=t.service.view(eid,admin=True)['stages'][0]
 for action in ('prepare_stage','publish_stage'):t.service.command(eid,action,{'stage_id':stage['id']},admin=True)
 stage=t.service.view(eid,admin=True)['stages'][0]
 ref_a=t.service.login(eid,'裁判甲','1234');ref_b=t.service.login(eid,'裁判乙','1234')
 t.client.get('/events/'+eid+'/login')
 with t.client.session_transaction() as state:csrf=state['event_csrf']
 t.client.post('/events/'+eid+'/login',data={'csrf':csrf,'name':'裁判甲','pin':'1234'})
 def multi_snapshot():return {'html':t.client.get('/events/'+eid+'/schedule').get_data(as_text=True),'revision':t.service.revision(eid)['revision']}
 p1,p2=[m['projects'][0]['id'] for m in stage['matches'][:2]]
 s1=t.service.command(eid,'start_project',{'project_id':p1,'court':'1号场'},person_id=ref_a)['set_id']
 s2=t.service.command(eid,'start_project',{'project_id':p2,'court':'2号场'},person_id=ref_b)['set_id']
 multi=[multi_snapshot()]
 t.service.command(eid,'add_point',{'set_id':s1,'side':'a'},person_id=ref_a);multi.append(multi_snapshot())
 t.service.command(eid,'cancel_set',{'set_id':s1,'set_version':1,'acknowledge':True},person_id=ref_a);multi.append(multi_snapshot())
 print(json.dumps({'pages':pages,'base':base,'multi':multi,'multiBase':'/events/'+eid,'p1':p1,'p2':p2},ensure_ascii=False))
finally:t.doCleanups()`],{encoding:'utf8',env:{...process.env,PYTHONIOENCODING:'utf-8'},maxBuffer:8*1024*1024});
assert.equal(fixture.status,0,fixture.stderr);
const data=JSON.parse(fixture.stdout);
(async()=>{
 const dom=new JSDOM(data.pages[0].html,{url:'https://test.local'+data.base+'/schedule',runScripts:'outside-only',pretendToBeVisual:true});
 const w=dom.window,d=w.document,intervals=[],scrolls=[],errors=[];
 w.addEventListener('error',event=>errors.push(event.error));
 w.scrollTo=options=>scrolls.push(options);w.ResizeObserver=class{observe(){}disconnect(){}};
 w.setInterval=(fn,ms)=>{intervals.push({fn,ms});return intervals.length;};
 let incoming=data.pages[0],reads=0;
 w.fetch=async url=>String(url).endsWith('/revision')?{ok:true,json:async()=>({revision:incoming.revision})}:
  (reads++,{ok:true,text:async()=>incoming.html,url:w.location.href});
 for(const name of ['partial','runtime','schedule'])w.eval(fs.readFileSync('frontend/static/events/'+name+'.js','utf8'));
 await new Promise(resolve=>setImmediate(resolve));
 const poll=intervals.find(item=>item.ms===1000).fn;
 const root=d.getElementById('event-runtime'),filters=d.querySelector('.filter-panel'),search=d.getElementById('filter-q');
 const stage=d.querySelector('[data-stage-body]');d.querySelector('[data-stage-toggle]').click();
 assert.equal(d.getElementById('filter-extra').hidden,true);
 d.getElementById('filter-toggle').click();assert.equal(d.getElementById('filter-extra').hidden,false);
 d.getElementById('filter-toggle').click();search.focus();
 search.value='不存在的选手';search.dispatchEvent(new w.Event('input',{bubbles:true}));
 assert.equal(d.getElementById('live-zone').hidden,true);
 for(let i=1;i<data.pages.length;i++){
  incoming=data.pages[i];await poll();
  assert.deepEqual(errors,[]);
  assert.equal(Number(root.dataset.revision),incoming.revision,'poll must apply the new snapshot');
  assert.equal(d.getElementById('event-runtime'),root);assert.equal(d.querySelector('.filter-panel'),filters);
  assert.equal(d.activeElement,search);assert.equal(stage.hidden,true);assert.equal(d.getElementById('filter-extra').hidden,true);
  assert.equal(search.value,'不存在的选手');assert.equal(d.getElementById('filter-empty').hidden,false);
  if(i===4){assert.equal(d.getElementById('live-zone').hidden,true);continue;}
  assert.equal(d.getElementById('live-zone').hidden,false);
  assert.equal(d.querySelector('#live-zone [data-live-game]').hidden,false,'active filtering never hides the running match');
  assert.equal(d.getElementById('live-count').textContent,'1局');
  assert.match(d.querySelector('#live-zone [data-score-center]').textContent,i===1?/0\s*:\s*0/:i===2?/0\s*:\s*1/:/1\s*:\s*1/);
  assert.equal(d.querySelector('#live-zone .rally-table')?.rows[0].cells.length||1,i);
 }
 assert.equal(reads,4);assert.equal(scrolls.length,4);
 // 恢复可见/联网/焦点时立即检查；过期 HTML 不得覆盖版本或比分。
 incoming=data.pages[1];let requested=0;
 w.fetch=async url=>String(url).endsWith('/revision')?{ok:true,json:async()=>({revision:incoming.revision+10})}:
  (requested++,{ok:true,text:async()=>incoming.html});
 for(const target of ['focus','online','pageshow']){
  w.dispatchEvent(new w.Event(target));await new Promise(resolve=>setImmediate(resolve));
  assert.equal(Number(root.dataset.revision),data.pages[4].revision);
 }
 d.dispatchEvent(new w.Event('visibilitychange'));await new Promise(resolve=>setImmediate(resolve));
 assert.equal(requested,4);dom.window.close();
 // 多场比赛按项目编号更新，另一张卡片及其逐分记录不被重建。
 const multi=new JSDOM(data.multi[0].html,{url:'https://test.local'+data.multiBase+'/schedule',runScripts:'outside-only',pretendToBeVisual:true});
 const mw=multi.window,md=mw.document,clocks=[];let mpage=data.multi[0];
 mw.scrollTo=()=>{};mw.ResizeObserver=class{observe(){}disconnect(){}};mw.setInterval=fn=>clocks.push(fn);
 mw.fetch=async url=>String(url).endsWith('/revision')?{ok:true,json:async()=>({revision:mpage.revision})}:{ok:true,text:async()=>mpage.html};
 for(const name of ['partial','runtime','schedule'])mw.eval(fs.readFileSync('frontend/static/events/'+name+'.js','utf8'));
 await new Promise(resolve=>setImmediate(resolve));
 const unchanged=md.getElementById('live-project-'+data.p2),unchangedRecord=unchanged.querySelector('.score-records');
 const otherMatch=md.querySelector('[data-schedule-match]:last-child');
 for(const page of data.multi.slice(1)){
  mpage=page;await clocks[0]();
  assert.equal(md.getElementById('live-project-'+data.p2),unchanged);
  assert.equal(unchanged.querySelector('.score-records'),unchangedRecord);
  assert.equal(otherMatch.isConnected,true);
 }
 assert.equal(md.getElementById('live-project-'+data.p1),null);
 assert.equal(md.querySelectorAll('[data-live-game]').length,1);multi.window.close();
 console.log('Schedule polling: start, scores, rallies and cancellation synchronize in place; filters/folds/focus are retained');
})().catch(error=>{console.error(error);process.exit(1);});
