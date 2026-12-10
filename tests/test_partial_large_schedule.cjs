/* Regression: a completed 48-match group phase plus a 16-match knockout draw.
   Serializing child signatures as JSON strings used to expand this to gigabytes. */
const assert=require('node:assert/strict'),fs=require('node:fs');
let JSDOM;try{({JSDOM}=require('jsdom'));}catch(_){({JSDOM}=require('../.local/partial-ui-tests/node_modules/jsdom'));}
function score(value){
 const row=side=>`<tr><th>${side}</th>${Array.from({length:11},(_,i)=>`<td class="has-point">${i+1}</td>`).join('')}</tr>`;
 return `<div class="score-card-body"><div class="score-card-center"><strong>${value} : 4</strong></div></div>
 <div class="score-records"><div class="score-record"><div class="rally-scroll"><table class="rally-table"><tbody>${row('甲')}${row('乙')}</tbody></table></div></div></div>`;
}
function page(revision,value){
 const cards=Array.from({length:64},(_,i)=>`<section class="panel match-panel" id="schedule-match-${i}" data-schedule-match>
 <div class="panel-head"><h3>选手${i} VS 对手${i}</h3></div><div id="match-body-${i}" data-match-body><div class="schedule-game-grid">
 <article id="schedule-project-${i}"><div class="panel-head">无限制单打</div>${i<48?score(11):'<p>等待前序结果</p>'}</article>
 </div></div></section>`).join('');
 return `<div id="event-runtime" data-revision="${revision}"><section id="live-zone"><article id="live-project">${score(value)}</article></section>
 <div class="filter-panel"><input id="filter-q" value=""><button id="filter-toggle" aria-expanded="true"></button><div id="filter-extra"></div></div>
 <div id="schedule-list"><section data-schedule-stage><header>阶段1</header><div data-stage-body><section class="schedule-group"><div data-group-body>
 <div class="group-match-list">${cards}</div></div></section></div></section></div></div>`;
}
const dom=new JSDOM(page(100,7),{url:'https://test.local/schedule',runScripts:'outside-only',pretendToBeVisual:true});
const w=dom.window,d=w.document;w.scrollTo=()=>{};
w.eval(fs.readFileSync('frontend/static/events/partial.js','utf8'));
const root=d.getElementById('event-runtime'),live=d.getElementById('live-project'),unchanged=d.getElementById('schedule-match-47');
const record=unchanged.querySelector('.rally-table');
const search=d.getElementById('filter-q');search.value='选手';search.focus();
d.getElementById('filter-extra').hidden=true;
const snapshot=value=>new w.DOMParser().parseFromString(page(101,value),'text/html');
assert.equal(w.EventPartial.apply(snapshot(8)),101);
assert.equal(d.getElementById('event-runtime'),root);assert.equal(d.getElementById('live-project'),live);
assert.equal(d.getElementById('schedule-match-47'),unchanged);assert.equal(unchanged.querySelector('.rally-table'),record);
assert.equal(d.querySelector('#live-project strong').textContent,'8 : 4');
assert.equal(d.querySelectorAll('[data-schedule-match]').length,64);
assert.equal(d.activeElement,search);assert.equal(search.value,'选手');assert.equal(d.getElementById('filter-extra').hidden,true);
assert.equal(w.EventPartial.apply(snapshot(9)),101);
assert.equal(d.querySelector('#live-project strong').textContent,'9 : 4');
dom.window.close();console.log('Large schedule partial sync: 64 matches with 48 rally histories update without oversized signatures or replacing unchanged cards');
