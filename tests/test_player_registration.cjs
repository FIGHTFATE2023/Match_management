const assert = require('node:assert/strict');
const fs = require('node:fs');
const {spawnSync} = require('node:child_process');
let JSDOM;
try { ({JSDOM} = require('jsdom')); }
catch (_) { ({JSDOM} = require('../.local/partial-ui-tests/node_modules/jsdom')); }
const python = fs.existsSync('.venv/Scripts/python.exe') ? '.venv/Scripts/python.exe' : '.venv/bin/python';
const fixture = spawnSync(python, ['-c', `import sys,json
sys.path.insert(0,'tests')
from test_player_registration import PlayerRegistrationTests
t=PlayerRegistrationTests(); t.setUp()
try:
 team=t.eid
 stage=t.create(); solo=t.eid
 page=t.client.get('/admin/accounts/new?event_id='+solo).get_data(as_text=True)
 t.create(knockout=True); knockout=t.eid
 blocked=t.client.get('/admin/accounts/new?event_id='+knockout).get_data(as_text=True)
 print(json.dumps(dict(page=page,blocked=blocked,team=team,solo=solo,knockout=knockout),ensure_ascii=False))
finally: t.doCleanups()`], {encoding:'utf8', env:{...process.env,PYTHONIOENCODING:'utf-8'}, maxBuffer:8*1024*1024});
assert.equal(fixture.status, 0, fixture.stderr);
const data = JSON.parse(fixture.stdout);
function setup(html) {
  const dom = new JSDOM(html, {url:'https://events.test/admin/accounts/new',runScripts:'outside-only'});
  for (const script of dom.window.document.querySelectorAll('script:not([src])')) dom.window.eval(script.textContent);
  return dom;
}
const dom = setup(data.page), w = dom.window, d = w.document;
const event = d.querySelector('[data-account-event]'), entry = d.querySelector('[data-account-entry]');
const group = d.querySelector('[data-account-group]'), groupField = d.querySelector('[data-account-group-field]');
const player = d.querySelector('input[name=roles][value=player]'), spectator = d.querySelector('input[name=roles][value=spectator]');
const submit = d.querySelector('[data-account-form] button[type=submit]');
assert.equal(event.value,data.solo);
assert.equal(entry.disabled,true);
assert.equal(groupField.hidden,false);
assert.equal(group.required,true);
assert.equal(group.options.length,3);
assert.match(group.options[1].textContent,/补充2场/);
assert.match(submit.textContent,/生成对局/);
player.checked=false; spectator.checked=true; spectator.dispatchEvent(new w.Event('change'));
assert.equal(groupField.hidden,true); assert.equal(group.disabled,true); assert.equal(submit.disabled,false);
player.checked=true; spectator.checked=false;
event.value=data.team; event.dispatchEvent(new w.Event('change'));
assert.equal(entry.disabled,false); assert.equal(entry.options.length,3); assert.equal(group.disabled,true);
assert.equal(d.querySelector('input[name=roles][value=captain]').disabled,false);
event.value=data.solo; event.dispatchEvent(new w.Event('change'));
assert.equal(group.options.length,3); assert.equal(entry.disabled,true);
dom.window.close();
const closed = setup(data.blocked), cd = closed.window.document;
assert.equal(cd.querySelector('[data-account-form] button[type=submit]').disabled,true);
assert.match(cd.querySelector('[data-account-registration-note]').textContent,/淘汰赛/);
cd.querySelector('input[name=roles][value=player]').checked=false;
const ref=cd.querySelector('input[name=roles][value=referee]'); ref.checked=true; ref.dispatchEvent(new closed.window.Event('change'));
assert.equal(cd.querySelector('[data-account-form] button[type=submit]').disabled,false);
closed.window.close();
console.log('Registration form: solo group choices, fixture preview, team switch, role switch and blocked knockout registration passed.');
