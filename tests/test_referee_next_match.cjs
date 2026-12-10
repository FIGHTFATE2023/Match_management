const assert = require('node:assert/strict');
const fs = require('node:fs');
const {spawnSync} = require('node:child_process');
const {JSDOM} = require('../.local/partial-ui-tests/node_modules/jsdom');

// Use real server snapshots so the next project's existing disabled button is patched in place.
const fixture = spawnSync('.venv/Scripts/python.exe', ['-c', `import sys,json
sys.path.insert(0,'tests')
from test_referee_desk import RefereeDeskTests
t=RefereeDeskTests();t.setUp()
try:
 first,second=t.create(chase=False)
 sid=t.command('start_project',project_id=first,court='1')['set_id']
 for _ in range(11):t.command('add_point',set_id=sid,side='a')
 t.command('mark_switched',set_id=sid)
 before=t.html()
 finished=t.command('finish_set',set_id=sid);after_finish=t.html()
 started=t.command('start_project',project_id=second,court='2');after_start=t.html()
 point=t.command('add_point',set_id=started['set_id'],side='b');after_point=t.html()
 print(json.dumps(dict(before=before,url=t.base+'/referee',second=second,steps=[
  dict(action='finish_set',result=finished,html=after_finish),
  dict(action='start_project',result=started,html=after_start),
  dict(action='add_point',result=point,html=after_point)]),ensure_ascii=False))
finally:t.doCleanups()`], {encoding:'utf8',env:{...process.env,PYTHONIOENCODING:'utf-8'},maxBuffer:4*1024*1024});
assert.equal(fixture.status, 0, fixture.stderr);
const data = JSON.parse(fixture.stdout);
const flush = async () => { for (let i=0;i<8;i++) await new Promise(resolve => setImmediate(resolve)); };

(async () => {
  const dom = new JSDOM(data.before, {url:'https://test.local'+data.url,runScripts:'outside-only',pretendToBeVisual:true});
  const w=dom.window,d=w.document,posts=[];
  w.scrollTo=()=>{};w.setInterval=()=>{};
  let html=data.before;
  w.fetch=async (url,options) => {
    if (options?.method==='POST') {
      const step=data.steps[posts.length];
      posts.push({url:String(url),body:options.body});
      assert.ok(String(url).endsWith('/'+step.action));
      html=step.html;
      return {ok:true,json:async()=>({ok:true,...step.result})};
    }
    return {ok:true,text:async()=>html};
  };
  for (const file of ['partial.js','referee-break.js','referee.js']) w.eval(fs.readFileSync('frontend/static/events/'+file,'utf8'));
  const next=d.getElementById('referee-project-'+data.second).querySelector('button');
  assert.equal(next.disabled,true,'next project is unavailable while judging the current set');
  d.getElementById('referee-modal-confirm').click();await flush();
  assert.equal(posts.length,1);
  assert.equal(d.getElementById('referee-project-'+data.second).querySelector('button'),next);
  assert.equal(next.disabled,false,'finishing must release the existing next-project button');
  assert.equal(d.querySelector('[data-referee-set]'),null);
  d.getElementById('court-'+data.second).value='2';
  next.click();await flush();
  assert.equal(posts.length,2,'start next project without reloading the page');
  assert.equal(posts[1].body.get('project_id'),data.second);
  assert.ok(d.querySelector('[data-referee-set]'));
  d.querySelector('[data-referee-add][data-side="b"]').click();await flush();
  assert.equal(posts.length,3,'new scoring controls submit after switching projects');
  assert.equal(d.querySelector('[data-referee-score="b"]').textContent,'1');
  assert.equal(d.getElementById('runtime-error').hidden,true);
  dom.window.close();
  console.log('Referee next match: finish, unlock existing start button, start next project and score without reload passed');
})().catch(error=>{console.error(error);process.exit(1);});
