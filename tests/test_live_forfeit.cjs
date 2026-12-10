const assert=require('node:assert/strict'),fs=require('node:fs'),{spawnSync}=require('node:child_process');
const {JSDOM}=require('../.local/partial-ui-tests/node_modules/jsdom');
const fixture=spawnSync('.venv/Scripts/python.exe',['-c',`import sys,json,re
sys.path.insert(0,'tests')
from unittest.mock import patch
import test_live
from test_event_runtime import configuration,stage_options
cases=[]
for bo in [1,3]:
 t=test_live.LiveCourtBindingTests()
 with patch('test_live.configuration',side_effect=lambda **kw:stage_options(configuration(**kw),best_of_sets='三局两胜 BO3') if bo==3 else configuration(**kw)):t.setUp()
 try:
  t.person_session();t.add_feed();sid=t.start_on('1');url='/events/'+t.event+'/live'
  if bo==3:
   for side in ['a','b']:
    for _ in range(11):t.service.command(t.event,'add_point',{'set_id':sid,'side':side},person_id=t.ref)
    sid=t.service.command(t.event,'finish_set',{'set_id':sid},person_id=t.ref)['set_id']
  for side,count in [('a',2),('b',8)]:
   for _ in range(count):t.service.command(t.event,'add_point',{'set_id':sid,'side':side},person_id=t.ref)
  def snapshot():return dict(ctx=t.client.get(url+'/info?court=1').get_json(),html=t.client.get(url+'?court=1').get_data(as_text=True))
  before=snapshot()
  t.service.command(t.event,'walkover',{'match_id':t.match['id'],'winner':t.match['entry_a'],'court':'1','reason':'乙方伤退'},person_id=t.ref)
  after=snapshot();result=after['ctx']['results'][0]
  assert after['ctx']['matchup'] is None
  assert result['adjudicated'] and result['winner']=='a'
  assert result['winner_name']==before['ctx']['matchup']['label_a']
  assert test_live.live.results_for(t.view(),'9')==[]
  embedded=json.loads(re.search(r'id="live-completed-results">(.*?)</script>',after['html'],re.S).group(1))
  assert result in embedded
  cases.append(dict(bo=bo,url=url,before=before,after=after))
 finally:t.doCleanups()
print(json.dumps(cases,ensure_ascii=False))`],{encoding:'utf8',env:{...process.env,PYTHONIOENCODING:'utf-8'},maxBuffer:8*1024*1024});
assert.equal(fixture.status,0,fixture.stderr);
const cases=JSON.parse(fixture.stdout),script=fs.readFileSync('frontend/static/events/live.js','utf8');
const flush=async()=>{for(let i=0;i<6;i++)await new Promise(r=>setImmediate(r));};
(async()=>{
 for(const test of cases)for(const mode of ['current','old-missing','old-array']) {
  let state=test.before;const dom=new JSDOM(state.html,{url:'https://test.local'+test.url+'?court=1',runScripts:'outside-only',pretendToBeVisual:true});
  const w=dom.window,d=w.document,timers=new Map(),ticks=[];let id=0;
  w.setInterval=fn=>{ticks.push(fn);return 1;};w.setTimeout=(fn,ms)=>{assert.equal(ms,4000,'adjudication must not schedule a star');timers.set(++id,fn);return id;};w.clearTimeout=n=>timers.delete(n);
  w.fetch=async url=>{
   if(String(url).includes('/info')) {const ctx=structuredClone(state.ctx);if(mode!=='current'){delete ctx.series;delete ctx.result_schema;if(mode==='old-missing')delete ctx.results;else ctx.results=[];}return {ok:true,json:async()=>ctx};}
   return {ok:true,text:async()=>state.html};
  };
  w.eval(script);await flush();assert.equal(d.getElementById('live-scoreboard').hidden,false);
  state=test.after;await ticks[0]();await flush();
  const overlay=d.querySelector('.live-outro');assert.ok(overlay,'forfeit must show match-ending judgment');
  assert.match(overlay.textContent,/弃权判定/);
  assert.equal(overlay.querySelector('.live-outro-name').textContent,test.before.ctx.matchup.label_a,'official ruling wins despite trailing in points');
  assert.equal(d.getElementById('live-scoreboard').hidden,true,'unfinished scores and earlier set wins disappear immediately');
  assert.equal(d.querySelector('.live-award-star'),null);
  assert.equal(overlay.querySelector('.live-outro-score'),null,'unfinished points must not be presented as a set result');
  await ticks[0]();assert.equal(d.querySelector('.live-outro'),overlay);
  [...timers.values()][0]();await ticks[0]();assert.equal(d.querySelector('.live-outro'),null);
  assert.equal(d.getElementById('live-scoreboard').hidden,true,'later polling cannot restore stale scores');
  dom.window.close();
 }
 console.log('Forfeits: real BO1/BO3 rulings override unfinished points, show one ending without stars, hide scores immediately, and work with older services.');
})().catch(e=>{console.error(e);process.exit(1);});
