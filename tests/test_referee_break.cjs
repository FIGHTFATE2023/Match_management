const assert=require('node:assert/strict'),fs=require('node:fs'),{spawnSync}=require('node:child_process');
const {JSDOM}=require('../.local/partial-ui-tests/node_modules/jsdom');
const fixture=spawnSync('.venv/Scripts/python.exe',['-c',`import sys,json
sys.path.insert(0,'tests')
from test_referee_break import RefereeBreakTests
from test_live import patch_room_conversion
t=RefereeBreakTests();t.setUp()
try:
 patch_room_conversion(t);t.service.add_live_feed(t.eid,'1','6',admin=True)
 def live():return dict(html=t.client.get(t.base+'/live').get_data(as_text=True),ctx=t.client.get(t.base+'/live/info').get_json())
 before=t.html();live_before=live();on=t.command('start_break',set_id=t.sid,set_version=t.score()['version']);paused=t.html();live_on=live()
 off=t.command('end_break',set_id=t.sid,set_version=t.score()['version']);resumed=t.html();live_off=live()
 print(json.dumps(dict(before=before,paused=paused,resumed=resumed,on=on,off=off,url=t.base+'/referee',live_before=live_before,live_on=live_on,live_off=live_off),ensure_ascii=False))
finally:t.doCleanups()`],{encoding:'utf8',env:{...process.env,PYTHONIOENCODING:'utf-8'},maxBuffer:5*1024*1024});
assert.equal(fixture.status,0,fixture.stderr);const data=JSON.parse(fixture.stdout);
const flush=async()=>{for(let i=0;i<8;i++)await new Promise(r=>setImmediate(r));};
(async()=>{
 const dom=new JSDOM(data.before,{url:'https://test.local'+data.url,runScripts:'outside-only',pretendToBeVisual:true});
 const w=dom.window,d=w.document,intervals=[],timers=[],posts=[];let html=data.before;
 let now=data.on.score_set.break_started_at*1000;w.Date.now=()=>now;
 w.scrollTo=()=>{};w.setInterval=(fn,ms)=>{intervals.push({fn,ms});return intervals.length;};w.setTimeout=(fn,ms)=>{timers.push({fn,ms});return timers.length;};w.clearTimeout=()=>{};
 w.fetch=async(url,options)=>{
  if(options?.method==='POST') {
   posts.push({url:String(url),body:options.body});const on=String(url).endsWith('/start_break');html=on?data.paused:data.resumed;
   return {ok:true,json:async()=>on?data.on:data.off};
  }
  return {ok:true,text:async()=>html};
 };
 for(const file of ['partial.js','referee-break.js','referee.js'])w.eval(fs.readFileSync('frontend/static/events/'+file,'utf8'));
 assert.equal(w.RefereeBreak.format(0),'00分00秒');assert.equal(w.RefereeBreak.format(3599),'59分59秒');assert.equal(w.RefereeBreak.format(3600),'60分00秒');assert.equal(w.RefereeBreak.format(6001),'100分01秒');assert.equal(w.RefereeBreak.format(7200),'120分00秒');
 d.querySelector('[data-referee-break]').click();await flush();
 assert.equal(posts.length,1);assert.match(posts[0].url,/start_break$/);
 assert.equal(d.querySelector('[data-referee-break]').textContent,'结束休息');
 assert.ok(d.querySelector('[data-referee-set]').classList.contains('is-on-break'));
 assert.equal(d.querySelector('[data-referee-undo]').disabled,true);
 now+=61000;intervals.find(i=>i.ms===1000).fn();
 assert.equal(d.querySelector('[data-referee-break-clock] time').textContent,'01分01秒');
 d.querySelector('[data-referee-add]').click();await flush();
 assert.equal(posts.length,1,'frozen score click never submits a point');
 assert.equal(d.getElementById('referee-modal').hidden,false);assert.match(d.getElementById('referee-modal-title').textContent,/结束中场休息/);
 d.getElementById('referee-modal-back').click();await flush();assert.equal(posts.length,1);
 d.querySelector('[data-referee-add]').click();d.getElementById('referee-modal-confirm').click();await flush();
 assert.equal(posts.length,2);assert.match(posts[1].url,/end_break$/);assert.equal(d.getElementById('referee-modal').hidden,true);
 assert.equal(d.querySelector('[data-referee-break]').textContent,'中场休息');assert.equal(d.querySelector('[data-referee-break-clock]').hidden,true);
 const live=d.createElement('section');live.id='live-panel';live.innerHTML='<div id="live-stage"></div><div class="live-scoreboard"></div>';d.body.appendChild(live);
 w.RefereeBreak.syncLive(live,data.on.score_set.break_started_at);
 const overlay=live.querySelector('.live-break-stage');assert.ok(overlay);assert.equal(overlay.hidden,false);assert.ok(live.classList.contains('is-on-break'));
 w.RefereeBreak.syncLive(live,null);assert.ok(overlay.classList.contains('is-resuming'));
 assert.equal(overlay.classList.contains('is-leaving'),false,'continue message stays visible before curtains leave');
 assert.equal(overlay.querySelector('[data-break-title]').textContent,'比赛继续');
 assert.equal(overlay.querySelector('[data-break-clock]').hidden,true);
 const resume=timers.find(t=>t.ms===1000);assert.ok(resume);
 const count=timers.length;w.RefereeBreak.syncLive(live,null);assert.equal(timers.length,count,'repeated sync does not restart the one-second continue phase');
 resume.fn();assert.ok(overlay.classList.contains('is-leaving'));
 assert.ok(overlay.querySelector('.break-curtain.is-upper'));assert.ok(overlay.querySelector('.break-curtain.is-lower'));
 timers.find(t=>t.ms===600).fn();assert.equal(overlay.hidden,true);
 w.RefereeBreak.syncLive(live,data.on.score_set.break_started_at);w.RefereeBreak.syncLive(live,null);
 const interrupted=timers.filter(t=>t.ms===1000).at(-1);
 w.RefereeBreak.syncLive(live,data.on.score_set.break_started_at+1);interrupted.fn();
 assert.equal(overlay.hidden,false);assert.equal(overlay.querySelector('[data-break-title]').textContent,'中场休息');
 assert.equal(overlay.classList.contains('is-leaving'),false,'a stale exit cannot hide a newly started break');
 dom.window.close();console.log('Rest UI: start/end commands, frozen score confirmation yes/no, red state, cumulative-minute timer and full-player curtains exit passed.');
 const liveDom=new JSDOM(data.live_before.html,{url:'https://test.local'+data.url.replace('/referee','/live'),runScripts:'outside-only',pretendToBeVisual:true});
 const lw=liveDom.window,ld=lw.document,liveTicks=[],liveTimers=[];let liveState=data.live_before.ctx;
 lw.setInterval=(fn,ms)=>{liveTicks.push({fn,ms});return liveTicks.length;};lw.setTimeout=(fn,ms)=>{liveTimers.push({fn,ms});return liveTimers.length;};lw.clearTimeout=()=>{};
 lw.fetch=async()=>({ok:true,json:async()=>liveState});
 for(const file of ['referee-break.js','live.js'])lw.eval(fs.readFileSync('frontend/static/events/'+file,'utf8'));
 await flush();assert.equal(ld.querySelector('.live-break-stage'),null);
 liveState=data.live_on.ctx;await liveTicks.find(t=>t.ms===2500).fn();await flush();
 assert.ok(ld.getElementById('live-panel').classList.contains('is-on-break'));
 assert.ok(ld.querySelector('.live-break-stage'));assert.equal(ld.querySelector('.live-break-stage').hidden,false);
 liveState=data.live_off.ctx;await liveTicks.find(t=>t.ms===2500).fn();await flush();
 assert.ok(ld.querySelector('.live-break-stage').classList.contains('is-resuming'));
 assert.equal(ld.querySelector('[data-break-title]').textContent,'比赛继续');
 liveTimers.find(t=>t.ms===1000).fn();assert.ok(ld.querySelector('.live-break-stage').classList.contains('is-leaving'));
 liveTimers.find(t=>t.ms===600).fn();assert.equal(ld.querySelector('.live-break-stage').hidden,true);
 liveDom.window.close();console.log('Live rest integration: real API pause state opens the full-player overlay and resume splits it away.');
})().catch(e=>{console.error(e);process.exit(1);});
