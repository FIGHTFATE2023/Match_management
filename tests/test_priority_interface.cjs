const assert=require('node:assert/strict'),fs=require('node:fs'),{spawnSync}=require('node:child_process');
const {JSDOM}=require('../.local/partial-ui-tests/node_modules/jsdom');
const fixture=spawnSync('.venv/Scripts/python.exe',['-X','utf8','-c',`
import sys,json
sys.path.insert(0,'tests')
from test_runtime_interface import RuntimeInterfaceTests
from test_event_runtime import configuration,planning
t=RuntimeInterfaceTests();t.setUp()
try:
 eid=t.service.import_config(configuration(count=4,kinds=(planning.RR,)),True)['event_id']
 t.base='/events/'+eid
 stage=t.service.view(eid,admin=True)['stages'][0]
 for action in ('prepare_stage','publish_stage'):t.service.command(eid,action,{'stage_id':stage['id']},admin=True)
 view=t.service.view(eid,admin=True)
 entry=next(e for e in view['entries'] if e['name']=='选手1')['id']
 match=next(m for m in view['stages'][0]['matches'] if entry in [m['entry_a'],m['entry_b']])
 ref=t.service.login(eid,'裁判甲','1234')
 sid=t.service.command(eid,'start_project',{'project_id':match['projects'][0]['id'],'court':'1号场'},person_id=ref)['set_id']
 t.login('选手1')
 home=t.client.get(t.base+'/home').get_data(as_text=True)
 schedule=t.client.get(t.base+'/schedule').get_data(as_text=True)
 guess=t.client.get(t.base+'/guess').get_data(as_text=True)
 for _ in range(11):t.service.command(eid,'add_point',{'set_id':sid,'side':'a'},person_id=ref)
 t.service.command(eid,'finish_set',{'set_id':sid},person_id=ref)
 finished=t.client.get(t.base+'/schedule').get_data(as_text=True)
 after_home=t.client.get(t.base+'/home').get_data(as_text=True)
 standings=t.client.get(t.base+'/standings').get_data(as_text=True)
 with t.client.session_transaction() as s:s['test_admin']=True
 admin=t.client.get('/admin/competitions/'+eid).get_data(as_text=True)
 solo_base=t.base
 teamid=t.service.import_config(configuration(count=2,team=True,kinds=(planning.RR,)),True)['event_id']
 teamstage=t.service.view(teamid,admin=True)['stages'][0]
 for action in ('prepare_stage','publish_stage'):t.service.command(teamid,action,{'stage_id':teamstage['id']},admin=True)
 tv=t.service.view(teamid,admin=True);tm=tv['stages'][0]['matches'][0]
 for team_entry in tv['entries']:
  t.service.command(teamid,'save_lineup',{'match_id':tm['id'],'entry_id':team_entry['id'],'assignments':{'1':[team_entry['members'][1]['name']]}},admin=True)
  t.service.command(teamid,'publish_lineup',{'match_id':tm['id'],'entry_id':team_entry['id']},admin=True)
 tref=t.service.login(teamid,'裁判甲','1234')
 ts=t.service.command(teamid,'start_project',{'project_id':tm['projects'][0]['id'],'court':'测试'},person_id=tref)['set_id']
 for _ in range(11):t.service.command(teamid,'add_point',{'set_id':ts,'side':'a'},person_id=tref)
 t.service.command(teamid,'finish_set',{'set_id':ts},person_id=tref)
 with t.client.session_transaction() as state:state.pop('test_admin',None)
 t.base='/events/'+teamid;t.login('队1乙')
 team_home=t.client.get(t.base+'/home').get_data(as_text=True)
 team_standings=t.client.get(t.base+'/standings').get_data(as_text=True)
 t.login('队1丙');missing_standings=t.client.get(t.base+'/standings').get_data(as_text=True)
 t.login('队1甲');captain_home=t.client.get(t.base+'/home').get_data(as_text=True)
 print(json.dumps(dict(teamHome=team_home,teamStandings=team_standings,missingStandings=missing_standings,captainHome=captain_home,home=home,schedule=schedule,finished=finished,afterHome=after_home,admin=admin,guess=guess,standings=standings,entry=entry,base=solo_base),ensure_ascii=False))
finally:t.doCleanups()
`],{encoding:'utf8',maxBuffer:8*1024*1024});
assert.equal(fixture.status,0,fixture.stderr);const pages=JSON.parse(fixture.stdout);
function setup(html,url){
 const dom=new JSDOM(html,{url:'https://test.local'+url,runScripts:'outside-only',pretendToBeVisual:true}),w=dom.window;
 w.scrollTo=()=>{};w.setInterval=()=>{};w.ResizeObserver=class{observe(){}disconnect(){}};
 return {dom,w,d:w.document};
}
{
 const s=setup(pages.home,pages.base+'/home'),d=s.d;
 assert.ok(d.getElementById('home-focus').compareDocumentPosition(d.getElementById('event-guide')) & 4);
 assert.match(d.getElementById('home-focus-title').textContent,/正在比赛/);
 assert.ok(d.querySelector('a[href$="#my-player-points"]'),'view points links directly to the personal points section');
 assert.equal(d.getElementById('event-guide-body').hidden,true);
 const after=setup(pages.afterHome,pages.base+'/home');
 assert.match(after.d.getElementById('home-focus-title').textContent,/我的待进行对阵/);
 assert.ok(!after.d.getElementById('home-focus').textContent.includes('暂无待进行'));
 s.dom.window.close();after.dom.window.close();
}
{
 const s=setup(pages.schedule,pages.base+'/schedule'),{w,d}=s;
 assert.ok(d.querySelector('.filter-panel').compareDocumentPosition(d.getElementById('live-zone')) & 4);
 assert.equal(d.getElementById('filter-extra').hidden,true);
 w.eval(fs.readFileSync('frontend/static/events/schedule.js','utf8'));
 d.getElementById('filter-q').value='不存在的选手';
 d.getElementById('filter-q').dispatchEvent(new w.Event('input',{bubbles:true}));
 assert.equal(d.getElementById('filter-empty').hidden,false);
 assert.ok(d.getElementById('filter-chips').textContent.includes('不存在的选手'));
 d.getElementById('filter-mine').click();
 assert.equal(d.getElementById('filter-q').value,'');
 assert.equal(d.getElementById('filter-empty').hidden,true);
 assert.ok([...d.querySelectorAll('[data-filter="group"] input,[data-filter="event"] input')].every(box=>!box.checked));
 assert.equal(new URLSearchParams(w.location.search).get('teams'),pages.entry);
 assert.equal(d.getElementById('filter-mine').getAttribute('aria-pressed'),'true');
 for(const match of d.querySelectorAll('[data-schedule-match]'))if(!match.hidden)assert.ok(match.dataset.teams.split(' ').includes(pages.entry));
 const reload=setup(pages.schedule,w.location.pathname+w.location.search);
 reload.w.eval(fs.readFileSync('frontend/static/events/schedule.js','utf8'));
 assert.equal(reload.d.getElementById('filter-mine').getAttribute('aria-pressed'),'true');
 d.getElementById('filter-toggle').click();assert.equal(d.getElementById('filter-extra').hidden,false);
 d.getElementById('filter-clear').click();assert.equal(w.location.search,'');
 assert.equal(d.getElementById('filter-mine').getAttribute('aria-pressed'),'false');
 s.dom.window.close();reload.dom.window.close();
}
{
 const s=setup(pages.finished,pages.base+'/schedule'),{w,d}=s;
 w.eval(fs.readFileSync('frontend/static/events/partial.js','utf8'));
 const details=d.querySelector('.score-record-details');assert.ok(details);assert.equal(details.open,false);
 assert.ok(details.querySelector('.rally-table'));assert.ok(details.closest('.game-card').querySelector('[data-score-center]'));
 details.open=true;
 const snapshot=new w.DOMParser().parseFromString(pages.finished,'text/html');
 snapshot.querySelector('[data-score-center] strong').textContent='11 : 1';
 w.EventPartial.apply(snapshot);
 assert.equal(d.getElementById(details.id).open,true,'refresh keeps the expanded point history');
 s.dom.window.close();
}
{
 const s=setup(pages.admin,'/admin/competitions/event'),{w,d}=s;
 assert.ok(d.getElementById('event-stages').compareDocumentPosition(d.getElementById('event-live-settings')) & 4);
 assert.equal(d.getElementById('event-live-settings').open,false);
 w.eval(fs.readFileSync('frontend/static/events/runtime.js','utf8'));
 d.querySelector('a[href="#event-live-settings"]').click();
 assert.equal(d.getElementById('event-live-settings').open,true,'section navigation opens the requested settings');
 s.dom.window.close();
}
{
 const s=setup(pages.guess,pages.base+'/guess'),d=s.d;
 assert.equal(d.querySelector('#champion-guess').dataset.locked,'true');
 assert.ok(d.querySelector('.champion-summary'));
 assert.equal(d.querySelector('#champion-candidates').open,false);
 assert.equal(d.querySelectorAll('#champion-guess button:disabled').length,0);
 assert.ok(!d.querySelector('#champion-guess').textContent.includes('点击下方选项直接选择'));
 s.dom.window.close();
}
{
 const s=setup(pages.standings,pages.base+'/standings'),{d,w}=s;
 w.eval(fs.readFileSync('frontend/static/events/partial.js','utf8'));
 w.eval(fs.readFileSync('frontend/static/events/standings.js','utf8'));
 const toggle=d.querySelector('[data-table-details]'),table=d.getElementById(toggle.dataset.tableDetails);
 toggle.click();assert.equal(table.classList.contains('show-details'),true);
 const snapshot=new w.DOMParser().parseFromString(pages.standings,'text/html');
 snapshot.querySelector('.compact-standings td').textContent='2';
 w.EventPartial.apply(snapshot);
 assert.equal(d.getElementById(table.id).classList.contains('show-details'),true);
 assert.equal(toggle.getAttribute('aria-expanded'),'true');
 toggle.click();assert.equal(table.classList.contains('show-details'),false);
 s.dom.window.close();
}
{
 const s=setup(pages.standings,pages.base+'/standings#player-standings'),{d,w}=s;
 const scrolls=[],frames=[],timers=[];
 w.requestAnimationFrame=fn=>{frames.push(fn);return frames.length;};
 w.setTimeout=(fn,ms)=>{timers.push({fn,ms});return timers.length;};w.clearTimeout=()=>{};
 w.HTMLElement.prototype.scrollIntoView=function(options){scrolls.push({target:this,options});};
 const section=d.getElementById('player-standings'),row=section.querySelector('[data-current-player]');
 assert.ok(row);assert.equal(row.id,'my-player-points');
 d.getElementById('players-body').hidden=true;
 d.getElementById('players-toggle').setAttribute('aria-expanded','false');
 w.eval(fs.readFileSync('frontend/static/events/standings.js','utf8'));
 d.dispatchEvent(new w.Event('DOMContentLoaded'));
 frames.splice(0).forEach(fn=>fn());
 assert.equal(d.getElementById('players-body').hidden,false);
 assert.equal(d.getElementById('players-toggle').getAttribute('aria-expanded'),'true');
 assert.equal(d.activeElement,row);assert.equal(scrolls[0].target,row);
 assert.equal(row.classList.contains('standings-located-row'),true);
 assert.equal(section.classList.contains('standings-located'),false,'the large panel must not flash');
 d.dispatchEvent(new w.Event('partial-updated'));frames.splice(0).forEach(fn=>fn());
 assert.equal(scrolls.length,1,'polling must not scroll or replay the highlight');
 timers.find(timer=>timer.ms===1100).fn();assert.equal(section.classList.contains('standings-located'),false);
 s.dom.window.close();
}
{
 const s=setup(pages.standings,pages.base+'/standings#player-standings'),{d,w}=s;
 d.querySelector('[data-current-player]').remove();
 let target;
 w.requestAnimationFrame=fn=>{fn();return 1;};w.setTimeout=()=>1;
 w.HTMLElement.prototype.scrollIntoView=function(){target=this;};
 w.eval(fs.readFileSync('frontend/static/events/standings.js','utf8'));
 d.dispatchEvent(new w.Event('DOMContentLoaded'));
 assert.equal(target,d.getElementById('player-standings'),'no player row falls back to the section and its empty state');
 s.dom.window.close();
}
for(const html of [pages.teamHome,pages.captainHome]) {
 const s=setup(html,'/home');
 assert.ok(s.d.querySelector('a[href$="#team-standings"]'));
 assert.ok(s.d.querySelector('a[href$="#my-player-points"]'));
 assert.match(s.d.getElementById('home-focus').textContent,/查看队伍积分/);
 assert.match(s.d.getElementById('home-focus').textContent,/查看个人积分/);
 s.dom.window.close();
}
for (const [html,hash,selector] of [
 [pages.teamStandings,'team-standings','[data-current-team]'],
 [pages.teamStandings,'my-player-points','[data-current-player]'],
 [pages.missingStandings,'my-player-points','[data-points-empty]']
]) {
 const s=setup(html,'/standings#'+hash),{d,w}=s;const frames=[],timers=[];let scrolled;
 w.requestAnimationFrame=fn=>frames.push(fn);w.setTimeout=fn=>{timers.push(fn);return timers.length;};w.clearTimeout=()=>{};
 w.HTMLElement.prototype.scrollIntoView=function(){scrolled=this;};
 const target=d.querySelector(selector);assert.ok(target);
 if(selector==='[data-current-player]')assert.match(target.textContent,/队1乙/);
 if(selector==='[data-current-team]')assert.match(target.textContent,/队1/);
 for(const button of d.querySelectorAll('[data-standings-toggle]'))d.getElementById(button.getAttribute('aria-controls')).hidden=true;
 w.eval(fs.readFileSync('frontend/static/events/standings.js','utf8'));d.dispatchEvent(new w.Event('DOMContentLoaded'));frames.splice(0).forEach(fn=>fn());
 assert.equal(scrolled,target);assert.equal(d.activeElement,target);
 for(let node=target;node;node=node.parentElement)assert.equal(node.hidden,false,'target ancestors must open');
 assert.ok(target.classList.contains(target.tagName==='TR'?'standings-located-row':'standings-located'));
 assert.ok(!target.closest('.panel').classList.contains('standings-located'),'only the row or empty notice flashes');
 d.dispatchEvent(new w.Event('partial-updated'));frames.splice(0).forEach(fn=>fn());
 assert.equal(timers.length,1,'polls must not replay the pulse');
 timers[0]();assert.ok(!target.classList.contains('standings-located-row'));
 s.dom.window.close();
}
{
 const s=setup(pages.schedule,pages.base+'/schedule'),{d,w}=s;
 w.eval(fs.readFileSync('frontend/static/events/schedule.js','utf8'));
 const cards=[...d.querySelectorAll('[data-schedule-match] [data-schedule-game]')];
 for(const state of ['running','pending','finished']) {
  d.querySelector('[data-schedule-status="'+state+'"]').click();
  const visible=cards.filter(card=>!card.hidden);
  assert.ok(visible.every(card=>state==='pending'?!['running','finished','void','not_required'].includes(card.dataset.state):card.dataset.state===state));
  assert.equal(new URLSearchParams(w.location.search).get('status'),state);
  d.dispatchEvent(new w.Event('schedule-updated'));
  assert.equal(d.querySelector('[data-schedule-status="'+state+'"]').getAttribute('aria-pressed'),'true');
 }
 d.querySelector('[data-schedule-status="running"]').click();
 d.getElementById('filter-q').value='不存在';d.getElementById('filter-q').dispatchEvent(new w.Event('input'));
 assert.equal(d.getElementById('filter-empty').hidden,false);
 d.getElementById('filter-clear').click();assert.equal(w.location.search,'');
 assert.ok(cards.every(card=>!card.hidden));s.dom.window.close();
}
{
 const s=setup(pages.finished,pages.base+'/schedule?status=finished'),{d,w}=s;
 w.eval(fs.readFileSync('frontend/static/events/schedule.js','utf8'));
 const match=d.querySelector('[data-schedule-match][data-state="finished"]');
 assert.ok(match);const body=match.querySelector('[data-match-body]'),summary=match.querySelector('[data-match-summary]');
 assert.equal(body.hidden,true);assert.equal(summary.hidden,false);assert.match(summary.textContent,/11 : 0/);
 match.querySelector('[data-match-toggle]').click();assert.equal(body.hidden,false);assert.equal(summary.hidden,true);
 d.dispatchEvent(new w.Event('schedule-updated'));assert.equal(body.hidden,false,'sync preserves explicit expansion of completed matches');
 assert.ok([...d.querySelectorAll('[data-schedule-match]')].filter(m=>!m.hidden).every(m=>m.dataset.state==='finished'));
 s.dom.window.close();
}
{
 const s=setup('<div class="flash flash-ok">成功</div><div class="flash flash-error">错误需要修正</div>','/admin/accounts'),{d,w}=s;
 const timers=[];w.setTimeout=fn=>timers.push(fn);
 w.eval(fs.readFileSync('frontend/static/admin.js','utf8'));
 while(timers.length)timers.shift()();
 assert.equal(d.querySelector('.flash-ok'),null);assert.ok(d.querySelector('.flash-error'),'errors persist after success timeout');
 assert.equal(d.querySelector('.flash-error').getAttribute('role'),'alert');
 d.querySelector('.flash-close').click();assert.equal(d.querySelector('.flash-error'),null);s.dom.window.close();
}
console.log('Priority UI: personal next match, compact filters, my-match URL restore, point-history expansion and admin section navigation passed');
