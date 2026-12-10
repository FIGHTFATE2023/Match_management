const assert = require('node:assert/strict');
const fs = require('node:fs');
const {spawnSync} = require('node:child_process');
let JSDOM;
try { ({JSDOM} = require('jsdom')); }
catch (_) { ({JSDOM} = require('../.local/partial-ui-tests/node_modules/jsdom')); }

(async () => {
  const dom = new JSDOM(`<!doctype html><div id="event-runtime" data-revision="1">
    <section id="match-one" data-lineup-card><div data-lineup-notice class="notice error" hidden></div>
      <form id="lineup" action="/save" data-lineup-form><select name="lineup_1"><option selected>队员甲</option></select></form>
      <button id="bulk" type="submit" form="lineup" formaction="/publish-all">统一到本阶段并发布</button>
    </section></div>`, {url:'https://test.local/home', runScripts:'outside-only'});
  const w = dom.window, calls = [];
  w.setInterval = () => 1;
  w.EventPartial = {signature: () => 'submitted', refresh: async () => 2};
  w.fetch = async (url, options) => {
    calls.push({url, options});
    return {ok:true, json:async () => ({ok:true, revision:2, published_count:3, skipped_count:1})};
  };
  w.eval(fs.readFileSync('frontend/static/events/runtime.js', 'utf8'));
  const form = w.document.querySelector('form');
  form.dispatchEvent(new w.SubmitEvent('submit', {bubbles:true, cancelable:true, submitter:w.document.getElementById('bulk')}));
  for (let i=0; i<5; i++) await new Promise(resolve => setImmediate(resolve));
  assert.equal(calls.length, 1);
  assert.equal(calls[0].url, '/publish-all');
  assert.equal(calls[0].options.body.get('lineup_1'), '队员甲');
  assert.ok(calls[0].options.body.get('request_id'));
  const notice = w.document.querySelector('[data-lineup-notice]');
  assert.equal(notice.hidden, false);
  assert.match(notice.textContent, /3 场并发布.*1 场/);
  assert.equal(notice.classList.contains('error'), false);
  dom.window.close();
  // 使用真实 Flask 页面验证：阶段编辑器在局部刷新时保留选人、焦点与展开状态。
  const python = fs.existsSync('.venv/Scripts/python.exe') ? '.venv/Scripts/python.exe' : '.venv/bin/python';
  const fixture = spawnSync(python, ['-c', `import sys,json
sys.path.insert(0,'tests')
from test_bulk_lineup import BulkLineupTests
t=BulkLineupTests();t.setUp()
try:
 before=t.client.get(t.base).get_data(as_text=True)
 payload={'match_id':t.source['id'],'entry_id':t.entry['id']}
 t.service.command(t.eid,'save_lineup',{**payload,'assignments':t.assignments()},person_id=t.captain)
 t.service.command(t.eid,'publish_lineup',payload,person_id=t.captain)
 partial=t.client.get(t.base).get_data(as_text=True);partial_revision=t.view()['revision']
 result=t.service.command(t.eid,'publish_lineup_all',{'stage_id':t.stage,'entry_id':t.entry['id'],'assignments':t.assignments()},person_id=t.captain)
 after=t.client.get(t.base).get_data(as_text=True)
 print(json.dumps(dict(before=before,partial=partial,after=after,partial_revision=partial_revision,result=result,choices=t.assignments()),ensure_ascii=False))
finally:t.doCleanups()`], {encoding:'utf8', env:{...process.env,PYTHONIOENCODING:'utf-8'},maxBuffer:4*1024*1024});
  assert.equal(fixture.status, 0, fixture.stderr);
  const pages = JSON.parse(fixture.stdout);
  const actual = new JSDOM(pages.before, {url:'https://test.local/home', runScripts:'outside-only', pretendToBeVisual:true});
  const browser = actual.window, intervals = [], posted = [];
  browser.setInterval = fn => { intervals.push(fn); return intervals.length; };
  let completed = false;
  browser.fetch = async (url, options) => {
    if (options?.method === 'POST') {
      posted.push({url,body:options.body}); completed=true;
      return {ok:true,json:async()=>pages.result};
    }
    return String(url).endsWith('/revision')
      ? {ok:true,json:async()=>({revision:pages.partial_revision})}
      : {ok:true,text:async()=>completed ? pages.after : pages.partial};
  };
  browser.eval(fs.readFileSync('frontend/static/events/runtime.js','utf8'));
  let editor = browser.document.querySelector('.bulk-lineup-editor');
  editor.open = true;
  const position = {};
  let bulkForm = editor.querySelector('form');
  bulkForm.querySelectorAll('select').forEach(select => {
    assert.equal(select.value, ''); // 阶段表单独立填写，不隐式采用某场阵容。
    const sequence = select.dataset.projectSequence;
    const index = position[sequence] || 0; position[sequence]=index+1;
    select.value=pages.choices[sequence][index];
    select.dispatchEvent(new browser.Event('input',{bubbles:true}));
  });
  const values = [...bulkForm.querySelectorAll('select')].map(select=>select.value);
  bulkForm.querySelector('select').focus();
  await intervals[0]();
  editor = browser.document.querySelector('.bulk-lineup-editor');
  bulkForm = editor.querySelector('form');
  assert.equal(editor.open,true);
  assert.deepEqual([...bulkForm.querySelectorAll('select')].map(select=>select.value),values);
  assert.equal(browser.document.activeElement,bulkForm.querySelector('select'));
  assert.match(editor.textContent,/统一发布 2 场/);
  assert.equal(bulkForm.querySelector('[name=match_id]'),null);
  assert.ok(bulkForm.querySelector('[name=stage_id]'));
  bulkForm.dispatchEvent(new browser.SubmitEvent('submit',{bubbles:true,cancelable:true,submitter:bulkForm.querySelector('button')}));
  for(let i=0;i<5;i++)await new Promise(resolve=>setImmediate(resolve));
  assert.equal(posted.length,1);
  assert.match(posted[0].url,/publish_lineup_all$/);
  assert.equal(posted[0].body.get('stage_id'),bulkForm.querySelector('[name=stage_id]').value);
  assert.deepEqual(posted[0].body.getAll('lineup_1'),pages.choices['1']);
  assert.equal(browser.document.querySelector('.bulk-lineup-editor'),null);
  assert.match(browser.document.querySelector('.lineup-stage-head [data-lineup-notice]').textContent,/2 场并发布/);
  actual.window.close();
  console.log('Bulk lineup: submitter action, unsaved choices, request ID and success feedback passed');
  console.log('Stage editor: one independent form, draft/focus/open state retained during refresh, stage-only submission and result feedback passed');
})().catch(error => { console.error(error); process.exitCode=1; });
