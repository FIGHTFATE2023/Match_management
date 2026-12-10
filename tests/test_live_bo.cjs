const assert=require('node:assert/strict'),fs=require('node:fs'),{spawnSync}=require('node:child_process');
const {JSDOM}=require('../.local/partial-ui-tests/node_modules/jsdom');
const fixture=spawnSync('.venv/Scripts/python.exe',['-c',`import sys,json,re
sys.path.insert(0,'tests')
from unittest.mock import patch
import test_live
from test_event_runtime import configuration,stage_options
t=test_live.LiveCourtBindingTests()
with patch('test_live.configuration',side_effect=lambda **kw:stage_options(configuration(**kw),best_of_sets='三局两胜 BO3')):t.setUp()
try:
 t.person_session();t.add_feed();sid=t.start_on('1');url='/events/'+t.event+'/live'
 def snapshot():
  ctx=t.client.get(url+'/info?court=1').get_json();html=t.client.get(url+'?court=1').get_data(as_text=True)
  embedded=json.loads(re.search(r'id="live-series-data">(.*?)</script>',html,re.S).group(1))
  assert all(item in embedded for item in ctx['series'])
  return dict(ctx=ctx,html=html)
 snapshots=[snapshot()]
 for side in ['a','b','a']:
  for _ in range(11):t.service.command(t.event,'add_point',{'set_id':sid,'side':side},person_id=t.ref)
  result=t.service.command(t.event,'finish_set',{'set_id':sid},person_id=t.ref)
  snapshots.append(snapshot());sid=result.get('set_id')
 assert snapshots[1]['ctx']['series'][0]['wins_a']==1
 assert snapshots[2]['ctx']['series'][0]['wins_b']==1
 assert snapshots[3]['ctx']['results'][0]['winner']=='a'
 print(json.dumps(dict(url=url,snapshots=snapshots),ensure_ascii=False))
finally:t.doCleanups()`],{encoding:'utf8',env:{...process.env,PYTHONIOENCODING:'utf-8'},maxBuffer:8*1024*1024});
assert.equal(fixture.status,0,fixture.stderr);
const data=JSON.parse(fixture.stdout),script=fs.readFileSync('frontend/static/events/live.js','utf8');
const flush=async()=>{for(let i=0;i<5;i++)await new Promise(r=>setImmediate(r));};
(async()=>{
 for(const legacy of [false,true]) {
  let state=data.snapshots[0];const dom=new JSDOM(state.html,{url:'https://test.local'+data.url+'?court=1',runScripts:'outside-only',pretendToBeVisual:true});
  const w=dom.window,d=w.document,timers=new Map(),ticks=[];let id=0;
  w.setInterval=fn=>{ticks.push(fn);return 1;};w.setTimeout=(fn,ms)=>{assert.ok([1000,2700,4000].includes(ms));timers.set(++id,{fn,ms});return id;};w.clearTimeout=n=>timers.delete(n);
  w.fetch=async url=>{
   if(String(url).includes('/info')) {const ctx=structuredClone(state.ctx);if(legacy){delete ctx.series;delete ctx.results;}return {ok:true,json:async()=>ctx};}
   return {ok:true,text:async()=>state.html};
  };
  w.eval(script);await flush();
  assert.equal(d.querySelector('[data-live-series="a"]').textContent,'0');
  assert.equal(d.querySelector('.live-outro'),null);
  for(let round=1;round<=3;round++) {
   state=data.snapshots[round];await ticks[0]();await flush();
   const overlay=d.querySelector('.live-outro');assert.ok(overlay);
   assert.match(overlay.querySelector('.live-outro-caption').textContent,new RegExp('BO3 · 第'+round+'小局'));
   assert.equal(overlay.querySelector('.live-outro-name').textContent,data.snapshots[0].ctx.matchup[round===2?'label_b':'label_a']);
   assert.equal(overlay.querySelector('.live-outro-score').textContent,round===2?'小局得分 0 : 11':'小局得分 11 : 0');
   assert.equal(overlay.parentElement.id,'live-stage','set settlement stays in the video throughout its award');
   assert.equal(overlay.classList.contains('is-set-ending'),true);
   const before=data.snapshots[round-1].ctx.series[0],after=state.ctx.series[0];
   for(const side of ['a','b']) assert.equal(d.querySelector('[data-live-series="'+side+'"]').textContent,String(before['wins_'+side]),'series wins stay unchanged until the star arrives');
   assert.ok(overlay.querySelector('.live-award-star'));
   assert.equal(overlay.style.getPropertyValue('--award-edge'),round===2?'97%':'3%');
   assert.equal(overlay.style.getPropertyValue('--award-end-y'),'96%');
   assert.match(overlay.style.getPropertyValue('--award-path'),/path\("M .* Q /,'star follows a curved path towards the bottom corner');
   if(round<3) assert.equal(d.querySelector('[data-live-score-line]').textContent,'0 : 0');
   else assert.equal(d.querySelector('[data-live-score-line]').textContent,'11 : 0');
   const arrival=[...timers.entries()].find(([,t])=>t.ms===2700),exit=[...timers.entries()].find(([,t])=>t.ms===4000);
   await ticks[0]();assert.equal(d.querySelector('.live-outro'),overlay);
   assert.equal(d.querySelector('[data-live-series="a"]').textContent,String(before.wins_a),'polling cannot bypass the delayed update');
   timers.delete(arrival[0]);arrival[1].fn();
   assert.equal(overlay.classList.contains('has-award-impact'),true);
   for(const side of ['a','b']) assert.equal(d.querySelector('[data-live-series="'+side+'"]').textContent,String(after['wins_'+side]));
   const winner=d.querySelector('[data-live-series="'+(round===2?'b':'a')+'"]');
   assert.equal(winner.classList.contains('is-awarded'),true,'winning series score shakes at impact');
   winner.dispatchEvent(new w.Event('animationend'));
   await ticks[0]();assert.equal(winner.classList.contains('is-awarded'),false,'later polls do not replay the shake');
   if(round===3) {
    const hold=[...timers.entries()].find(([,t])=>t.ms===1000);assert.ok(hold,'the final award is followed by exactly one second of hold');
    assert.equal(d.querySelector('.is-match-ending'),null);
    await ticks[0]();assert.equal(d.querySelector('.live-outro'),overlay);
    assert.equal(timers.has(hold[0]),true,'polling preserves the hold timer');
    timers.delete(hold[0]);hold[1].fn();
    const final=d.querySelector('.is-match-ending');assert.ok(final);
    assert.equal(final.parentElement.id,'live-panel','full victory is created over video and scoreboard from its first frame');
    assert.equal(d.querySelector('.is-set-ending'),null,'the small settlement is removed before the large victory');
    assert.equal(final.querySelector('.live-award-star'),null,'full-match victory has no second star');
    assert.match(final.textContent,/BO3 · 对局结束/);assert.match(final.textContent,/总比分 2 : 1/);
    assert.equal(d.querySelectorAll('.live-outro').length,1);
    exit[1].fn();assert.equal(d.querySelector('.is-match-ending'),final,'a canceled set exit cannot remove the full victory');
    const finalExit=[...timers.entries()].find(([,t])=>t.ms===4000);
    await ticks[0]();assert.equal(d.querySelector('.is-match-ending'),final);
    timers.delete(finalExit[0]);finalExit[1].fn();await ticks[0]();assert.equal(d.querySelector('.live-outro'),null);
    continue;
   }
   timers.delete(exit[0]);exit[1].fn();await ticks[0]();assert.equal(d.querySelector('.live-outro'),null,'completed set result never replays');
  }
  if (!legacy) {
   const reset=structuredClone(data.snapshots[0]);
   reset.ctx.matchup.project_id='cancel-project';reset.ctx.series[0].project_id='cancel-project';
   state=reset;w.dispatchEvent(new w.Event('focus'));await flush();
   const ending=structuredClone(data.snapshots[1]);
   ending.ctx.matchup.project_id='cancel-project';ending.ctx.series[0].project_id='cancel-project';
   state=ending;await ticks[0]();
   const stale=[...timers.values()].find(t=>t.ms===2700);assert.ok(stale);
   const switched=structuredClone(reset);switched.ctx.selected.id='another-feed';
   state=switched;await ticks[0]();
   assert.equal(d.querySelector('.live-award-star'),null,'leaving the scene cancels its award');
   stale.fn();
   assert.equal(d.querySelector('[data-live-series="a"]').textContent,'0','a canceled arrival cannot update another scene');
   assert.equal(d.querySelector('.is-awarded'),null);
  }
  dom.window.close();
 }
 // 正式整场结果晚于小局结果到达时，也必须等待已有飞星，而不是重播或打断。
 for (const mode of ['before-arrival','after-arrival','after-set-exit','cancel-hold','next-game']) {
  let state=structuredClone(data.snapshots[2]);
  const dom=new JSDOM(state.html,{url:'https://test.local'+data.url+'?court=1',runScripts:'outside-only',pretendToBeVisual:true});
  const w=dom.window,d=w.document,timers=new Map(),ticks=[];let id=0;
  w.setInterval=fn=>{ticks.push(fn);return 1;};w.setTimeout=(fn,ms)=>{timers.set(++id,{fn,ms});return id;};w.clearTimeout=n=>timers.delete(n);
  w.fetch=async()=>({ok:true,json:async()=>structuredClone(state.ctx)});
  const fire=ms=>{const timer=[...timers.entries()].find(([,t])=>t.ms===ms);assert.ok(timer,'expected timer '+ms);timers.delete(timer[0]);timer[1].fn();return timer[1];};
  w.eval(script);await flush();
  state=structuredClone(data.snapshots[3]);state.ctx.results=[];
  await ticks[0]();await flush();const set=d.querySelector('.is-set-ending');assert.ok(set);
  assert.equal(d.querySelector('[data-live-series="a"]').textContent,'1');
  if(mode!=='before-arrival')fire(2700);
  if(mode==='after-set-exit')fire(4000);
  state=data.snapshots[3];await ticks[0]();await flush();
  if(mode!=='after-set-exit')assert.equal(d.querySelector('.is-set-ending'),set,'confirmation keeps the existing small animation');
  assert.equal(d.querySelector('.is-match-ending'),null);
  if(mode==='before-arrival') {
   assert.equal(d.querySelector('[data-live-series="a"]').textContent,'1','late full result still cannot commit the award early');
   assert.equal([...timers.values()].some(t=>t.ms===1000),false);
   fire(2700);
  }
  assert.equal(d.querySelector('[data-live-series="a"]').textContent,'2');
  const hold=[...timers.values()].find(t=>t.ms===1000);assert.ok(hold);
  if(mode==='cancel-hold') {
   state=structuredClone(data.snapshots[0]);state.ctx.selected.id='different-court';
   await ticks[0]();await flush();hold.fn();
   assert.equal(d.querySelector('.live-outro'),null,'leaving during the hold cancels the queued final');
   assert.equal(d.querySelector('[data-live-series="a"]').textContent,'0');
  } else {
   if(mode==='next-game') {
    state=structuredClone(data.snapshots[0]);state.ctx.matchup.project_id='next-match';state.ctx.series[0].project_id='next-match';
    await ticks[0]();await flush();
    assert.equal(d.querySelector('[data-live-series="a"]').textContent,'2','a new game cannot replace the final score during the hold');
    assert.equal(d.querySelector('[data-live-score-line]').textContent,'11 : 0');
   }
   fire(1000);const final=d.querySelector('.is-match-ending');assert.ok(final);
   assert.equal(final.querySelector('.live-award-star'),null);
   await ticks[0]();await flush();assert.equal(d.querySelector('.is-match-ending'),final);
   if(mode==='next-game')assert.equal(d.querySelector('[data-live-series="a"]').textContent,'2','full victory also keeps its original scoreboard');
   fire(4000);await ticks[0]();await flush();
   assert.equal(d.querySelector('.live-outro'),null,'the queued ending plays exactly once');
   if(mode==='next-game')assert.equal(d.querySelector('[data-live-series="a"]').textContent,'0','new game appears after the full victory');
  }
  dom.window.close();
 }
 console.log('BO3: ordered final-set star, delayed wins, one-second hold, full-card victory, late results, cancellation, next-game isolation and no replay passed.');
})().catch(error=>{console.error(error);process.exit(1);});
