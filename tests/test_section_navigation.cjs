const assert=require('node:assert/strict'),fs=require('node:fs'),{spawnSync}=require('node:child_process');
const {JSDOM}=require('../.local/partial-ui-tests/node_modules/jsdom');
const fixture=spawnSync('.venv/Scripts/python.exe',['-X','utf8','-c',`
import sys,json
sys.path.insert(0,'tests')
from test_runtime_interface import RuntimeInterfaceTests
from test_event_runtime import configuration,planning
t=RuntimeInterfaceTests();t.setUp()
try:
 t.login('观众甲');directory=t.client.get(t.base+'/home').get_data(as_text=True)
 with t.client.session_transaction() as s:s['test_admin']=True
 prepared=t.client.get('/admin/competitions/'+t.eid).get_data(as_text=True)
 eid=t.service.import_config(configuration(count=4,kinds=(planning.RR,planning.RR)),True)['event_id']
 command=lambda action,**payload:t.service.command(eid,action,payload,admin=True)
 stages=t.service.view(eid,admin=True)['stages'];first=stages[0]['id'];second=stages[1]['id']
 for action in ('prepare_stage','publish_stage'):command(action,stage_id=first)
 view=t.service.view(eid,admin=True);order={e['id']:i for i,e in enumerate(view['entries'])}
 for match in view['stages'][0]['matches']:
  command('walkover',match_id=match['id'],winner=min([match['entry_a'],match['entry_b']],key=order.get),reason='界面测试')
 for action in ('prepare_stage','publish_stage'):command(action,stage_id=second)
 with t.client.session_transaction() as s:s.pop('test_admin',None)
 t.base='/events/'+eid;t.login(view['entries'][0]['name'])
 standings=t.client.get(t.base+'/standings').get_data(as_text=True)
 with t.client.session_transaction() as s:s['test_admin']=True
 admin=t.client.get('/admin/competitions/'+eid).get_data(as_text=True)
 emptyid=t.service.import_config(configuration(count=2),True)['event_id']
 with t.client.session_transaction() as s:s.pop('test_admin',None)
 t.base='/events/'+emptyid;t.login('观众甲');empty=t.client.get(t.base+'/standings').get_data(as_text=True)
 print(json.dumps(dict(empty=empty,directory=directory,prepared=prepared,standings=standings,admin=admin,first=first,second=second),ensure_ascii=False))
finally:t.doCleanups()
`],{encoding:'utf8',maxBuffer:8*1024*1024});
assert.equal(fixture.status,0,fixture.stderr);const pages=JSON.parse(fixture.stdout);
function setup(html,path='/home') {
 const dom=new JSDOM(html,{url:'https://test.local'+path,runScripts:'outside-only',pretendToBeVisual:true}),w=dom.window,d=w.document,frames=[];
 w.scrollTo=()=>{};w.setInterval=()=>{};w.ResizeObserver=class{observe(){}disconnect(){}};w.requestAnimationFrame=fn=>frames.push(fn);
 w.HTMLElement.prototype.scrollIntoView=function(){this.scrolled=true;};
 const run=name=>w.eval(fs.readFileSync('frontend/static/events/'+name+'.js','utf8'));
 return {dom,w,d,run,flush:()=>frames.splice(0).forEach(fn=>fn())};
}
{
 const s=setup(pages.directory),{d,w,run}=s;run('partial');run('directory');
 const cards=[...d.querySelectorAll('[data-directory-card]')],input=d.querySelector('[data-directory-search]');
 assert.equal(cards.length,2);assert.ok(cards.every(c=>!c.querySelector('details').open));
 const first=cards[0],summary=first.querySelector('summary');summary.click();assert.equal(first.querySelector('details').open,true);
 input.value='队2乙';input.dispatchEvent(new w.Event('input'));
 assert.equal(cards.filter(c=>!c.hidden).length,1);assert.equal(cards[1].querySelector('details').open,true);
 assert.deepEqual([...cards[1].querySelectorAll('[data-directory-member]')].filter(m=>!m.hidden).map(m=>m.dataset.memberName),['队2乙']);
 cards[1].querySelector('summary').click();assert.equal(cards[1].querySelector('details').open,false);
 d.dispatchEvent(new w.Event('partial-updated'));assert.equal(cards[1].querySelector('details').open,false,'refresh keeps a manual fold during search');
 d.querySelector('[data-directory-clear]').click();assert.equal(first.querySelector('details').open,true);assert.equal(cards[1].querySelector('details').open,false);
 input.value='没有这个人';input.dispatchEvent(new w.Event('input'));assert.equal(d.querySelector('[data-directory-empty]').hidden,false);
 input.value='队2';input.dispatchEvent(new w.Event('input'));
 const snapshot=new w.DOMParser().parseFromString(pages.directory,'text/html');snapshot.querySelector('[data-directory-card] h3').textContent='队1（更新）';w.EventPartial.apply(snapshot);
 assert.equal(input.value,'队2');assert.equal(d.querySelectorAll('[data-directory-card]:not([hidden])').length,1);
 s.dom.window.close();
}
{
 const s=setup(pages.standings,'/standings'),{d,w,run}=s;run('partial');run('section-navigation');
 const stageSelect=d.querySelector('[data-stage-switch]');assert.equal(stageSelect.value,pages.second);
 stageSelect.value=pages.first;stageSelect.dispatchEvent(new w.Event('change',{bubbles:true}));
 assert.equal(d.getElementById('stage-'+pages.second).hidden,true);assert.equal(new URLSearchParams(w.location.search).get('stage'),pages.first);
 d.querySelector('a[href="#player-standings"]').click();assert.equal(d.getElementById('player-standings').hidden,false);assert.equal(d.getElementById('team-standings').hidden,true);assert.equal(stageSelect.closest('label').hidden,true);
 const snapshot=new w.DOMParser().parseFromString(pages.standings,'text/html');snapshot.querySelector('#player-standings h2').textContent='选手积分（更新）';w.EventPartial.apply(snapshot);
 assert.equal(d.getElementById('player-standings').hidden,false,'sync preserves selected section');
 d.querySelector('a[href="#team-standings"]').click();assert.equal(stageSelect.value,pages.first,'section changes preserve selected stage');
 stageSelect.value='all';stageSelect.dispatchEvent(new w.Event('change',{bubbles:true}));assert.ok([...d.querySelectorAll('[data-stage-panel]')].every(p=>!p.hidden));
 s.dom.window.close();
}
for(const hash of ['my-player-points','team-standings']) {
 const s=setup(pages.standings,'/standings?stage='+pages.first+'#'+hash),{d,run}=s;run('section-navigation');run('standings');d.dispatchEvent(new s.w.Event('DOMContentLoaded'));s.flush();
 if(hash==='my-player-points') {
  assert.equal(d.getElementById('player-standings').hidden,false);assert.equal(d.activeElement.id,'my-player-points');
 } else assert.equal(d.getElementById('team-standings').hidden,false);
 s.dom.window.close();
}
{
 const s=setup(pages.admin,'/admin/competitions/event'),{d,w,run}=s;run('section-navigation');
 assert.equal(d.querySelector('[data-stage-switch]').value,pages.second);
 const first=d.getElementById('stage-'+pages.first),form=first.querySelector('form');assert.ok(form);
 const body=first.querySelector('[id^=stage-body-]');body.hidden=true;
 const anchor=d.createElement('a');anchor.href='#stage-'+pages.first;anchor.textContent='转到历史阶段';d.getElementById('event-tasks').append(anchor);anchor.click();
 assert.equal(first.hidden,false);assert.equal(body.hidden,false,'task navigation opens a collapsed stage');assert.equal(d.querySelector('[data-stage-switch]').value,pages.first);assert.equal(first.querySelector('form'),form,'switching keeps form nodes');
 s.dom.window.close();
}
{
 const s=setup(pages.prepared,'/admin/competitions/prepared');s.run('section-navigation');
 assert.match(s.d.getElementById('event-tasks').textContent,/等待.*待队长发布阵容/s);s.dom.window.close();
}
{
 const s=setup(pages.empty,'/standings');s.run('section-navigation');
 assert.match(s.d.getElementById('team-standings').textContent,/尚无公开阶段成绩/);
 assert.equal(s.d.getElementById('team-standings').hidden,false);assert.equal(s.d.querySelector('[data-stage-switch]').value,'all');s.dom.window.close();
}
console.log('Section navigation: roster search/folds, live refresh, stage switching, deep links, drafts and pending tasks passed');
