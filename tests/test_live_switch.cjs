const assert = require('node:assert/strict');
const fs = require('node:fs');
const {spawnSync} = require('node:child_process');
let JSDOM;
try { ({JSDOM} = require('jsdom')); }
catch (_) { ({JSDOM} = require('../.local/partial-ui-tests/node_modules/jsdom')); }
const python = fs.existsSync('.venv/Scripts/python.exe') ? '.venv/Scripts/python.exe' : '.venv/bin/python';
const fixture = spawnSync(python, ['-c', `import sys,json
sys.path.insert(0,'tests')
from test_live import LiveCourtBindingTests
t=LiveCourtBindingTests();t.setUp()
try:
 t.person_session();t.add_feed('1号场地');t.add_feed('2号场地','12345');sid=t.start_on('1')
 url='/events/'+t.event+'/live'
 html=t.client.get(url+'?court=1').get_data(as_text=True)
 contexts=[t.client.get(url+'/info',query_string={'court':court}).get_json() for court in ('1','2')]
 # 使用不同的播放器房间模拟两路视频，不访问 B 站。
 contexts[1]['selected']['room']='22222'
 for _ in range(11):t.service.command(t.event,'add_point',{'set_id':sid,'side':'b'},person_id=t.ref)
 t.service.command(t.event,'finish_set',{'set_id':sid},person_id=t.ref)
 finished=t.client.get(url+'/info',query_string={'court':'1'}).get_json()
 print(json.dumps(dict(html=html,url=url,contexts=contexts,finished=finished),ensure_ascii=False))
finally:t.doCleanups()`], {encoding:'utf8', env:{...process.env,PYTHONIOENCODING:'utf-8'},maxBuffer:4*1024*1024});
assert.equal(fixture.status, 0, fixture.stderr);
const data = JSON.parse(fixture.stdout);
const flush = async () => { for (let i=0;i<6;i++) await new Promise(resolve=>setImmediate(resolve)); };
(async () => {
  const dom = new JSDOM(data.html, {url:'https://test.local'+data.url+'?court=1',runScripts:'outside-only',pretendToBeVisual:true});
  const w=dom.window,d=w.document,requests=[],intervals=[];
  Object.defineProperty(w,'scrollY',{value:325});
  w.scrollTo=()=>assert.fail('switch must preserve scroll');
  w.setInterval=fn=>{intervals.push(fn);return intervals.length;};
  const introTimers=new Map();let timerId=0;
  w.setTimeout=(fn,ms)=>{assert.equal(ms,d.querySelector('.live-outro')?4000:2000);introTimers.set(++timerId,fn);return timerId;};
  w.clearTimeout=id=>introTimers.delete(id);
  w.fetch=(url,options)=>new Promise(resolve=>requests.push({url:new URL(url),options,resolve}));
  const respond=async(index,context,ok=true)=>{
    requests[index].resolve({ok,json:async()=>context});await flush();
  };
  const hero=d.getElementById('runtime-hero'),nav=d.querySelector('.live-feed-switch');
  const panel=d.getElementById('live-panel'),frame=d.getElementById('live-frame');
  const chips=[...nav.querySelectorAll('a')];
  const click=index=>chips[index].dispatchEvent(new w.MouseEvent('click',{bubbles:true,cancelable:true,button:0}));
  w.eval(fs.readFileSync('frontend/static/events/live.js','utf8'));
  assert.equal(introTimers.size,0,'entering an ongoing game does not replay its opening');
  assert.equal(d.querySelector('.live-intro'),null);
  assert.equal(requests.length,1);
  assert.equal(click(1),false,'ordinary click is handled without navigation');
  assert.equal(panel.getAttribute('aria-busy'),'true');
  await respond(1,data.contexts[1]);
  assert.equal(d.querySelector('.live-intro'),null,'switch to an idle court removes previous introduction');
  assert.equal(introTimers.size,0);
  assert.match(frame.src,/cid=22222/);
  assert.equal(d.getElementById('live-title').textContent,data.contexts[1].title);
  assert.equal(d.getElementById('live-scoreboard').hidden,true);
  assert.equal(chips[1].getAttribute('aria-current'),'page');
  assert.equal(new URL(w.location.href).searchParams.get('court'),'2号场地');
  await respond(0,data.contexts[0]);
  assert.match(frame.src,/cid=22222/,'late initial polling cannot undo switch');
  click(0);click(1);
  await respond(3,data.contexts[1]);await respond(2,data.contexts[0]);
  assert.match(frame.src,/cid=22222/,'late switch cannot override latest choice');
  // 模拟浏览器回到第一现场，并触发同样的 popstate 处理。
  w.history.replaceState(null,'',data.url+'?court=1');
  w.dispatchEvent(new w.PopStateEvent('popstate'));
  await respond(4,data.contexts[0]);
  assert.match(frame.src,/cid=7734200/);
  assert.equal(d.getElementById('live-scoreboard').hidden,false);
  assert.equal(d.querySelector('[data-live-score-line]').textContent,data.contexts[0].matchup.score_line);
  click(1);await respond(5,null,false);
  assert.equal(chips[0].getAttribute('aria-current'),'page');
  assert.equal(new URL(w.location.href).searchParams.get('court'),'1');
  assert.match(d.getElementById('live-status-text').textContent,/切换失败/);
  intervals[0]();
  assert.equal(requests[6].url.searchParams.get('court'),'1');
  await respond(6,data.contexts[0]);
  assert.equal(d.getElementById('live-frame'),frame);
  assert.equal(d.getElementById('live-panel'),panel);
  assert.equal(d.getElementById('runtime-hero'),hero);
  assert.equal(d.querySelector('.live-feed-switch'),nav);
  assert.equal(w.scrollY,325);
  assert.equal(panel.hasAttribute('aria-busy'),false);
  assert.equal(d.querySelector('.live-intro'),null,'returning to the same game does not replay introduction');
  const nextGame=structuredClone(data.contexts[0]);
  nextGame.matchup.project_id+='-next';
  intervals[0]();await respond(7,nextGame);
  const intro=d.querySelector('.live-intro');
  assert.ok(intro,'new project on the same court starts a fresh introduction');
  assert.equal(intro.querySelector('.is-red strong').textContent,nextGame.matchup.label_a);
  assert.equal(intro.querySelector('.is-blue strong').textContent,nextGame.matchup.label_b);
  assert.equal(intro.querySelector('.is-red .live-intro-members').textContent,nextGame.matchup.members_a.join(' / '));
  const timer=[...introTimers.entries()][0];
  nextGame.matchup.score_line='1 : 0';
  intervals[0]();await respond(8,nextGame);
  assert.equal(d.querySelector('.live-intro'),intro,'score changes do not restart animation');
  assert.equal([...introTimers.keys()][0],timer[0]);
  timer[1]();
  assert.equal(d.querySelector('.live-intro'),null,'introduction disappears at two seconds');
  intervals[0]();await respond(9,nextGame);
  assert.equal(d.querySelector('.live-intro'),null,'polling does not repeat a completed introduction');
  const solo=structuredClone(nextGame);
  solo.matchup.project_id+='-solo';solo.matchup.is_team=false;
  solo.matchup.label_a='选手甲';solo.matchup.label_b='选手乙';
  solo.matchup.members_a=[];solo.matchup.members_b=[];
  intervals[0]();await respond(10,solo);
  assert.equal(d.querySelector('.live-intro .is-red .live-intro-label').textContent,'参赛选手');
  assert.equal(d.querySelector('.live-intro .is-blue strong').textContent,'选手乙');
  const idle=structuredClone(solo);idle.matchup=null;
  intervals[0]();await respond(11,idle);
  assert.equal(d.querySelector('.live-intro'),null);
  assert.equal(introTimers.size,0);
  assert.equal(d.querySelector('.live-outro'),null,'disappearance without a confirmed result is not a victory');
  intervals[0]();await respond(12,data.contexts[0]);
  intervals[0]();await respond(13,data.finished);
  const outro=d.querySelector('.live-outro');
  assert.ok(outro,'confirmed completion of an observed game shows victory');
  assert.equal(outro.querySelector('.live-outro-label').textContent,'胜者是');
  assert.equal(outro.querySelector('.live-outro-name').textContent,data.finished.results[0].winner_name);
  assert.equal(outro.classList.contains('is-blue'),true,'B side uses blue celebration');
  const outroTimer=[...introTimers.entries()][0];
  intervals[0]();await respond(14,data.finished);
  assert.equal(d.querySelector('.live-outro'),outro,'polling preserves the current four-second victory');
  assert.equal([...introTimers.keys()][0],outroTimer[0]);
  outroTimer[1]();
  assert.equal(d.querySelector('.live-outro'),null);
  intervals[0]();await respond(15,data.finished);
  assert.equal(d.querySelector('.live-outro'),null,'completed victory does not replay');
  requests.forEach(request=>assert.match(request.url.pathname,/\/live\/info$/));
  const legacyGame=structuredClone(data.contexts[0]);legacyGame.matchup.project_id+='-legacy';
  intervals[0]();await respond(16,legacyGame);
  const legacyFinished=structuredClone(data.finished);delete legacyFinished.results;
  intervals[0]();await respond(17,legacyFinished);
  assert.equal(requests[18].url.pathname,data.url,'old service reads results without navigating the page');
  const legacyResult={...data.finished.results[0],project_id:legacyGame.matchup.project_id,winner:'a',winner_name:legacyGame.matchup.label_a};
  requests[18].resolve({ok:true,text:async()=>`<script type="application/json" id="live-completed-results">${JSON.stringify([legacyResult])}</script>`});await flush();
  assert.equal(d.querySelector('.live-outro-name').textContent,legacyResult.winner_name);
  assert.equal(d.querySelector('.live-outro').classList.contains('is-red'),true);
  const otherLive=structuredClone(data.contexts[1]);
  otherLive.matchup={...data.contexts[0].matchup,project_id:'other-court-ongoing'};
  click(1);await respond(19,otherLive);
  assert.equal(d.querySelector('.live-intro'),null,'switching to an already running game does not play opening');
  const whileAway=structuredClone(otherLive);whileAway.matchup.project_id='started-while-away';
  w.dispatchEvent(new w.Event('focus'));await respond(20,whileAway);
  assert.equal(d.querySelector('.live-intro'),null,'returning to the page does not replay a game started while away');
  intervals[0]();await respond(21,whileAway);
  assert.equal(d.querySelector('.live-intro'),null,'next poll does not replay the skipped opening');
  const newlyStarted=structuredClone(whileAway);newlyStarted.matchup.project_id='new-start-after-return';
  intervals[0]();await respond(22,newlyStarted);
  assert.ok(d.querySelector('.live-intro'),'a subsequent new game still plays opening');
  assert.equal(d.querySelector('.live-score-fire'),null,'new games do not treat inherited scores as new points');
  const aPoint=structuredClone(newlyStarted);
  aPoint.matchup.score_a=1;aPoint.matchup.score_b=0;aPoint.matchup.score_line='1 : 0';
  intervals[0]();await respond(23,aPoint);
  const aNumber=d.querySelector('[data-live-score-value="a"]'),bNumber=d.querySelector('[data-live-score-value="b"]');
  assert.ok(d.querySelector('.live-score-fire.is-a'),'A point launches red fire from the left');
  assert.equal(d.querySelector('.live-score-fire.is-a').parentElement.className,'live-score-effects','animated fire stays inside a fixed clipping viewport');
  assert.equal(aNumber.classList.contains('is-scoring'),true);
  assert.equal(bNumber.classList.contains('is-scoring'),false,'opponent score remains still');
  assert.equal(d.querySelector('[data-live-score-line]').textContent,'1 : 0');
  aNumber.dispatchEvent(new w.Event('animationend'));
  d.querySelector('.live-score-fire').dispatchEvent(new w.Event('animationend'));
  intervals[0]();await respond(24,aPoint);
  assert.equal(d.querySelector('.live-score-fire'),null,'unchanged poll does not repeat point effects');
  assert.equal(aNumber.classList.contains('is-scoring'),false);
  const bPoint=structuredClone(aPoint);
  bPoint.matchup.score_b=1;bPoint.matchup.score_line='1 : 1';
  intervals[0]();await respond(25,bPoint);
  assert.ok(d.querySelector('.live-score-fire.is-b'),'B point launches blue fire from the right');
  assert.equal(bNumber.classList.contains('is-scoring'),true);
  assert.equal(aNumber.classList.contains('is-scoring'),false);
  const corrected=structuredClone(bPoint);corrected.matchup.score_a=0;corrected.matchup.score_line='0 : 1';
  intervals[0]();await respond(26,corrected);
  assert.equal(d.querySelector('.live-score-fire'),null,'score corrections clear rather than celebrate effects');
  const awayPoints=structuredClone(corrected);awayPoints.matchup.score_a=2;awayPoints.matchup.score_b=2;awayPoints.matchup.score_line='2 : 2';
  w.dispatchEvent(new w.Event('focus'));await respond(27,awayPoints);
  assert.equal(d.querySelector('.live-score-fire'),null,'returning to the page does not replay missed scoring effects');
  const bothPoints=structuredClone(awayPoints);bothPoints.matchup.score_a=3;bothPoints.matchup.score_b=3;bothPoints.matchup.score_line='3 : 3';
  intervals[0]();await respond(28,bothPoints);
  assert.equal(d.querySelectorAll('.live-score-fire').length,2,'points for both sides between polls animate both sides');
  assert.equal(d.querySelectorAll('.live-score-effects').length,1,'both sides share one stationary clipping viewport');
  dom.window.close();
  // 刷新、退出再登录均创建全新的页面运行状态，现有比赛仍不能补播。
  for (let session=0;session<2;session++) {
    const reopened=new JSDOM(data.html,{url:'https://test.local'+data.url,runScripts:'outside-only',pretendToBeVisual:true});
    const rw=reopened.window;let openings=0;
    rw.setInterval=()=>1;rw.setTimeout=()=>{openings++;return 1;};
    rw.fetch=async()=>({ok:true,json:async()=>data.contexts[0]});
    rw.eval(fs.readFileSync('frontend/static/events/live.js','utf8'));await flush();
    assert.equal(openings,0,'a new login/page session does not replay the ongoing game');
    assert.equal(rw.document.querySelector('.live-intro'),null);
    rw.close();
  }
  console.log('Live switching, intros and victory: two-second intros, four-second victories, confirmed winners, no replay, old-service compatibility, races, history and scroll preservation passed.');
})().catch(error=>{console.error(error);process.exit(1);});
