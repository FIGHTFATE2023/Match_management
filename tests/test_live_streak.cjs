const assert = require('node:assert/strict');
const fs = require('node:fs');
const {spawnSync} = require('node:child_process');
const {JSDOM} = require('../.local/partial-ui-tests/node_modules/jsdom');
const fixture = spawnSync('.venv/Scripts/python.exe', ['-c', `import sys,json
sys.path.insert(0,'tests')
from test_live import LiveCourtBindingTests
t=LiveCourtBindingTests();t.setUp()
try:
 t.person_session();t.add_feed();sid=t.start_on('1');url='/events/'+t.event+'/live'
 def context():return t.client.get(url+'/info?court=1').get_json()
 html=t.client.get(url+'?court=1').get_data(as_text=True);states=[context()]
 for side in ['a']*7+['b','b','a']:
  t.service.command(t.event,'add_point',{'set_id':sid,'side':side},person_id=t.ref)
  states.append(context())
 for _ in range(2):
  t.service.command(t.event,'undo_point',{'set_id':sid},person_id=t.ref);states.append(context())
 assert [s['matchup']['streak']['count'] for s in states]==[0,1,2,3,4,5,6,7,1,2,1,2,1]
 assert states[11]['matchup']['streak']=={'side':'b','count':2}
 print(json.dumps(dict(html=html,url=url,states=states),ensure_ascii=False))
finally:t.doCleanups()`], {encoding:'utf8',env:{...process.env,PYTHONIOENCODING:'utf-8'},maxBuffer:5*1024*1024});
assert.equal(fixture.status, 0, fixture.stderr);
const data = JSON.parse(fixture.stdout);
const flush = async () => { for (let i=0;i<6;i++) await new Promise(r=>setImmediate(r)); };
(async () => {
 const dom = new JSDOM(data.html,{url:'https://test.local'+data.url,runScripts:'outside-only',pretendToBeVisual:true});
 const w=dom.window,d=w.document,ticks=[];let state=data.states[0];
 w.setInterval=(fn,ms)=>{ticks.push({fn,ms});return ticks.length;};w.setTimeout=()=>1;w.clearTimeout=()=>{};
 w.fetch=async()=>({ok:true,json:async()=>structuredClone(state)});
 w.eval(fs.readFileSync('frontend/static/events/live.js','utf8'));await flush();
 const fires=()=>[...d.querySelectorAll('.live-streak-fire')];
 const update=async next=>{state=next;await ticks.find(t=>t.ms===2500).fn();await flush();};
 assert.equal(fires().length,0);
 for(let i=1;i<=7;i++) {
  await update(data.states[i]);
  if(i===1){assert.equal(fires().length,0,'one point has no streak flame');continue;}
  assert.equal(fires().length,1);
  assert.equal(fires()[0].parentElement.dataset.liveStreak,'a');
  assert.equal(fires()[0].dataset.level,String(Math.min(5,i-1)));
  const fire=fires()[0];await update(data.states[i]);
  assert.equal(fires()[0],fire,'unchanged polls preserve continuous flame animation');
 }
 await update(data.states[8]);assert.equal(fires().length,0,'opponent point extinguishes the previous streak');
 await update(data.states[9]);assert.equal(fires()[0].parentElement.dataset.liveStreak,'b');assert.equal(fires()[0].dataset.level,'1');
 await update(data.states[10]);assert.equal(fires().length,0);
 await update(data.states[11]);assert.equal(fires()[0].parentElement.dataset.liveStreak,'b','undo restores the actual preceding run');
 await update(data.states[12]);assert.equal(fires().length,0,'undo below two points extinguishes fire');
 // 双方在两次轮询间都有得分，以服务端逐分顺序为准。
 await update(data.states[7]);await update(data.states[9]);
 assert.equal(fires()[0].parentElement.dataset.liveStreak,'b');assert.equal(fires()[0].dataset.level,'1');
 const paused=structuredClone(data.states[9]);paused.matchup.break_started_at=Date.now()/1000;
 await update(paused);assert.equal(fires().length,1,'a rest does not invent a break in the scoring sequence');
 const newSet=structuredClone(data.states[0]);newSet.matchup.meta='第2小局';
 await update(newSet);assert.equal(fires().length,0,'a new set starts without inherited streaks');
 await update(data.states[9]);const idle=structuredClone(data.states[0]);idle.matchup=null;
 await update(idle);assert.equal(fires().length,0,'an idle court has no persistent flame');
 const missing=structuredClone(data.states[7]);delete missing.matchup.streak;
 await update(missing);assert.equal(fires().length,0,'unavailable history never guesses a streak');
 dom.window.close();
 // 页面重开时展示当前连得分状态，不需要继续等待两次新得分。
 const reopened = new JSDOM(data.html,{url:'https://test.local'+data.url,runScripts:'outside-only',pretendToBeVisual:true});
 const rw=reopened.window;rw.setInterval=()=>1;rw.setTimeout=()=>1;
 rw.fetch=async()=>({ok:true,json:async()=>data.states[7]});
 rw.eval(fs.readFileSync('frontend/static/events/live.js','utf8'));await flush();
 assert.equal(rw.document.querySelector('.live-streak-fire').dataset.level,'5');rw.close();
 console.log('Five streak tiers, cap at six, opponent interruption, ordered batched points, undo, rest, new set, idle court and reopening passed.');
})().catch(error=>{console.error(error);process.exit(1);});
