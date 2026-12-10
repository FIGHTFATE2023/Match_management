/* npm install --prefix .local/partial-ui-tests --no-audit --no-fund jsdom@26 */
const assert=require('node:assert/strict'),fs=require('node:fs'),path=require('node:path'),{spawnSync}=require('node:child_process');
let JSDOM;try{({JSDOM}=require('jsdom'));}catch(_){({JSDOM}=require('../.local/partial-ui-tests/node_modules/jsdom'));}
const script=fs.readFileSync('frontend/static/events/partial.js','utf8');
const flush=async()=>{for(let i=0;i<5;i++)await new Promise(resolve=>setImmediate(resolve));};
function page(revision=1,value='A',score=0){return `<!doctype html><div id="event-runtime" data-revision="${revision}">
<section class="stage" id="stage-one"><form id="plan" method="post" action="/admin/competitions/event/commands/prepare_stage" data-partial-card>
<input name="csrf" type="hidden" value="csrf"><input name="request_id" type="hidden" value="request-${revision}"><input name="expected_revision" type="hidden" value="${revision}">
<input name="choice" id="choice" value="${value}"><button type="submit" id="save">保存调整后的编排</button></form></section>
<details id="other-card" open><summary>其他卡片</summary><button id="toggle" aria-expanded="true">收起</button><div id="body">内容</div></details>
<section id="score-card"><strong id="score">${score}</strong></section></div>`;}
function setup(html,url='https://test.local/admin/competitions/event'){
  const dom=new JSDOM(html,{url,runScripts:'outside-only',pretendToBeVisual:true});
  const w=dom.window,intervals=[],scrolls=[];
  Object.defineProperty(w,'scrollY',{value:275,configurable:true});
  Object.defineProperty(w,'scrollX',{value:3,configurable:true});
  w.scrollTo=value=>scrolls.push(value);
  w.setInterval=fn=>{intervals.push(fn);return intervals.length;};
  w.eval(script);
  return {dom,w,d:w.document,intervals,scrolls,apply(html,options={}){return w.EventPartial.apply(new w.DOMParser().parseFromString(html,'text/html'),options);}};
}
(async()=>{
  {
    const s=setup(page()),form=s.d.getElementById('plan'),other=s.d.getElementById('other-card'),score=s.d.getElementById('score');
    const input=s.d.getElementById('choice');input.value='未提交';input.focus();input.dispatchEvent(new s.w.Event('input',{bubbles:true}));
    other.open=false;s.d.getElementById('toggle').setAttribute('aria-expanded','false');s.d.getElementById('body').hidden=true;
    s.apply(page(2));
    assert.equal(s.d.getElementById('plan'),form);assert.equal(input.value,'未提交');assert.equal(s.d.activeElement,input);
    assert.equal(form.querySelector('[name=expected_revision]').value,'2');
    s.apply(page(3,'A',1));
    assert.equal(s.d.getElementById('other-card'),other);assert.equal(other.open,false);
    assert.equal(s.d.getElementById('toggle').getAttribute('aria-expanded'),'false');assert.equal(s.d.getElementById('body').hidden,true);
    assert.equal(s.d.getElementById('score'),score);assert.equal(score.textContent,'1');
    assert.equal(s.scrolls.at(-1).top,275);assert.equal(s.scrolls.at(-1).left,3);
    // 另一人的新数据不能覆盖正在编辑的表单；随后保存时仍可同步同一版本。
    s.apply(page(4,'C',2));assert.equal(s.w.EventPartial.pending,true);assert.equal(input.value,'未提交');
    s.apply(page(4,'C',2),{savedForm:form});assert.equal(s.w.EventPartial.pending,false);
    assert.notEqual(s.d.getElementById('plan'),form);assert.equal(s.d.getElementById('choice').value,'C');
    assert.equal(s.d.getElementById('other-card'),other);
    const revision=s.d.getElementById('event-runtime').dataset.revision;
    s.apply(page(5,'D'),{canApply:()=>false});assert.equal(s.d.getElementById('event-runtime').dataset.revision,revision);
    s.dom.window.close();
  }
  {
    const before='<div id="event-runtime"><section id="a">甲</section><section id="b">乙</section></div>';
    const s=setup(before),a=s.d.getElementById('a'),b=s.d.getElementById('b');
    s.apply('<div id="event-runtime"><section id="b">新乙</section><section id="c">丙</section><section id="a">甲</section></div>');
    assert.equal(s.d.getElementById('a'),a);assert.equal(s.d.getElementById('b'),b);
    assert.deepEqual([...s.d.querySelector('#event-runtime').children].map(x=>x.id),['b','c','a']);
    s.apply('<div id="event-runtime"><section id="a">甲</section></div>');assert.equal(s.d.querySelectorAll('#a').length,1);assert.equal(s.d.getElementById('b'),null);
    s.dom.window.close();
  }
  {
    const s=setup(page()),form=s.d.getElementById('plan'),save=s.d.getElementById('save'),other=s.d.getElementById('other-card');
    const input=s.d.getElementById('choice');input.value='B';input.dispatchEvent(new s.w.Event('input',{bubbles:true}));
    let release;const requests=[];
    s.w.fetch=async(url,options)=>{
      requests.push({url:String(url),method:options?.method||'GET'});
      if(options?.method==='POST')return await new Promise(resolve=>release=()=>resolve({ok:true,headers:{get:()=> 'application/json'},json:async()=>({ok:true,revision:2})}));
      return {ok:true,url:s.w.location.href,text:async()=>page(2,'B')};
    };
    const submit=()=>form.dispatchEvent(new s.w.SubmitEvent('submit',{bubbles:true,cancelable:true,submitter:save}));
    submit();submit();assert.equal(requests.length,1);assert.equal(save.disabled,true);assert.equal(s.w.EventPartial.writing,true);
    release();await flush();assert.equal(requests.length,2);
    assert.equal(s.d.getElementById('choice').value,'B');assert.equal(s.d.getElementById('other-card'),other);
    assert.match(s.d.getElementById('plan').textContent,/已保存/);assert.equal(s.w.EventPartial.writing,false);
    assert.equal(s.w.location.pathname,'/admin/competitions/event');s.dom.window.close();
  }
  {
    const s=setup(page()),form=s.d.getElementById('plan'),input=s.d.getElementById('choice');input.value='保留';
    s.w.fetch=async()=>({ok:false,headers:{get:()=> 'application/json'},json:async()=>({ok:false,error:'数据已变化'})});
    form.dispatchEvent(new s.w.SubmitEvent('submit',{bubbles:true,cancelable:true,submitter:s.d.getElementById('save')}));await flush();
    assert.equal(s.d.getElementById('plan'),form);assert.equal(input.value,'保留');assert.match(form.textContent,/数据已变化/);s.dom.window.close();
  }
  {
    const s=setup(page()),form=s.d.getElementById('plan'),input=s.d.getElementById('choice');
    input.value='B';input.dispatchEvent(new s.w.Event('input',{bubbles:true}));
    let finishRead;
    s.w.fetch=async(url,options)=>options?.method==='POST'
      ? {ok:true,headers:{get:()=> 'application/json'},json:async()=>({ok:true})}
      : {ok:true,url:s.w.location.href,text:()=>new Promise(resolve=>finishRead=()=>resolve(page(2,'B')))};
    form.dispatchEvent(new s.w.SubmitEvent('submit',{bubbles:true,cancelable:true,submitter:s.d.getElementById('save')}));await flush();
    // 保存后的读取尚未返回时继续编辑，也不能被迟到的快照覆盖。
    input.value='C';input.dispatchEvent(new s.w.Event('input',{bubbles:true}));finishRead();await flush();
    assert.equal(s.d.getElementById('plan'),form);assert.equal(input.value,'C');assert.equal(s.w.EventPartial.pending,true);
    assert.match(form.textContent,/后续修改尚未保存/);s.dom.window.close();
  }
  {
    const s=setup('<main class="admin-content"><form action="/admin/accounts" method="get"><input id="q" name="q" value=""><button>搜索</button></form><table class="data-table"><tbody><tr><td>原记录</td></tr></tbody></table></main>','https://test.local/admin/accounts');
    const table=s.d.querySelector('table'),input=s.d.getElementById('q');input.value='队伍';input.focus();
    s.w.fetch=async url=>({ok:true,text:async()=>'<main class="admin-content"><form action="/admin/accounts" method="get"><input id="q" name="q" value="队伍"><button>搜索</button></form><table class="data-table"><tbody><tr><td>筛选后的记录</td></tr></tbody></table></main>'});
    input.form.dispatchEvent(new s.w.SubmitEvent('submit',{bubbles:true,cancelable:true}));await flush();
    assert.equal(s.d.querySelector('table'),table);assert.equal(s.d.activeElement,input);assert.equal(new URL(s.w.location.href).searchParams.get('q'),'队伍');assert.match(table.textContent,/筛选后的记录/);s.dom.window.close();
  }
  // 浏览器会用 name="action" 的删除按钮遮蔽 form.action；jsdom 未实现该行为，显式模拟。
  for (const deleting of [false,true]) {
    const url='https://test.local/admin/competitions/event/live-feeds';
    const row=court=>`<form id="feed-row" method="post" action="${url}"><input name="csrf" value="token" type="hidden"><input name="feed_id" value="feed-1" type="hidden"><input name="court" value="${court}" required><input name="room" value="12345" required><button class="save">保存修改</button><button name="action" value="delete" formnovalidate>删除</button></form>`;
    const snapshot=content=>`<div id="event-runtime" data-revision="2"><section class="live-admin-panel">${content}</section></div>`;
    const s=setup(snapshot(row('1'))),form=s.d.getElementById('feed-row');
    const remove=form.querySelector('[name="action"]');
    Object.defineProperty(form,'action',{value:remove,configurable:true});
    const court=form.querySelector('[name="court"]');court.value=deleting?'':'2';
    court.dispatchEvent(new s.w.Event('input',{bubbles:true}));
    const calls=[];
    s.w.fetch=async(target,options)=>{
      calls.push({url:String(target),options});
      if (options?.method==='POST') return {ok:true,headers:{get:()=> 'application/json'},json:async()=>({ok:true,message:deleting?'直播画面已删除。':'直播画面已更新。'})};
      return {ok:true,url:s.w.location.href,text:async()=>snapshot(deleting?'':row('2'))};
    };
    form.dispatchEvent(new s.w.SubmitEvent('submit',{bubbles:true,cancelable:true,submitter:deleting?remove:form.querySelector('.save')}));await flush();
    assert.equal(calls[0].url,url,'named action button must not replace the POST destination');
    assert.equal(calls[0].options.body.get('feed_id'),'feed-1');
    assert.equal(calls[0].options.body.get('action'),deleting?'delete':null);
    assert.equal(calls[0].options.body.get('court'),deleting?'':'2');
    assert.equal(calls.length,2,'successful write refreshes the current page');
    assert.equal(s.d.getElementById('feed-row')===null,deleting);
    assert.match(s.d.querySelector('[data-partial-feedback]').textContent,deleting?/已删除/:/已更新/);
    s.dom.window.close();
  }
  // 真正的 Flask 编排页面：临时赛事保存后，只替换编排卡片，并重新绑定交换和发布约束。
  const python=fs.existsSync('.venv/Scripts/python.exe')?'.venv/Scripts/python.exe':'.venv/bin/python';
  const fixture=spawnSync(python,['-c',`import sys,json,copy
sys.path.insert(0,'tests')
from test_group_planner import GroupPlannerTests
t=GroupPlannerTests();t.setUp()
try:
 stage=t.create()
 with t.client.session_transaction() as state: state['test_admin']=True
 url='/admin/competitions/'+t.eid
 before=t.client.get(url).get_data(as_text=True)
 groups=copy.deepcopy(stage['groups']);a,b=groups['A'][0],groups['B'][0]
 groups['A'][0],groups['B'][0]=b,a;t.save(groups)
 after=t.client.get(url).get_data(as_text=True)
 print(json.dumps({'before':before,'after':after,'a':a,'b':b,'stage':stage['id']},ensure_ascii=False))
finally: t.doCleanups()`],{encoding:'utf8',env:{...process.env,PYTHONIOENCODING:'utf-8'},maxBuffer:4*1024*1024});
  assert.equal(fixture.status,0,fixture.stderr);
  const data=JSON.parse(fixture.stdout),s=setup(data.before);
  s.w.eval(fs.readFileSync('frontend/static/events/stage-planning.js','utf8'));
  s.w.eval(fs.readFileSync('frontend/static/events/standings.js','utf8'));
  const stageToggle=s.d.getElementById('stage-toggle-'+data.stage),stageBody=s.d.getElementById('stage-body-'+data.stage);
  assert.equal(stageToggle.getAttribute('aria-controls'),stageBody.id);
  stageToggle.click();assert.equal(stageBody.hidden,true);assert.equal(stageToggle.getAttribute('aria-expanded'),'false');
  stageToggle.click();assert.equal(stageBody.hidden,false);
  const form=s.d.getElementById('stage-plan-'+data.stage),participants=s.d.getElementById('participants');
  const source=s.d.querySelector(`[data-group-entry="${data.a}"]`);source.click();
  const target=s.d.querySelector('[data-group-target]');target.value=data.b;target.dispatchEvent(new s.w.Event('change',{bubbles:true}));
  s.d.querySelector('[data-group-swap]').click();assert.equal(s.d.querySelector('[data-stage-publish]').disabled,true);
  let posted,finishGroupRead;
  s.w.fetch=async(url,options)=>options?.method==='POST'
    ? (posted=options.body,{ok:true,headers:{get:()=> 'application/json'},json:async()=>({ok:true})})
    : {ok:true,url:s.w.location.href,text:()=>new Promise(resolve=>finishGroupRead=()=>resolve(data.after))};
  form.dispatchEvent(new s.w.SubmitEvent('submit',{bubbles:true,cancelable:true,submitter:form.querySelector('button.primary')}));await flush();
  stageToggle.click();assert.equal(stageBody.hidden,true);finishGroupRead();await flush();
  assert.equal(s.d.getElementById(stageBody.id),stageBody);assert.equal(stageBody.hidden,true);
  assert.equal(stageToggle.getAttribute('aria-expanded'),'false');stageToggle.click();assert.equal(stageBody.hidden,false);
  const changed=s.d.getElementById('stage-plan-'+data.stage);
  assert.notEqual(changed,form);assert.equal(s.d.getElementById('participants'),participants);
  assert.equal(JSON.parse(posted.get('groups')).B[0],data.a);
  const publish=s.d.querySelector('[data-stage-publish]');assert.equal(publish.disabled,false);
  assert.equal(publish.form.id,'publish-stage-'+data.stage);assert.match(publish.form.action,/\/publish_stage$/);
  changed.querySelector(`[data-group-entry="${data.a}"]`).click();assert.equal(changed.querySelector('[data-group-target]').disabled,false);
  s.dom.window.close();
  console.log('Partial updates: unchanged node identity, drafts, deferred updates, folds, focus, scroll, keyed changes, AJAX save/errors/filters and real Flask group-planner reinitialization passed');
})().catch(error=>{console.error(error);process.exit(1);});
