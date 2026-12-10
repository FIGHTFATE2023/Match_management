const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

(async () => {
  const handlers = {}, intervals = [], navigations = [];
  const globalError = {hidden:true, textContent:''};
  const notice = {hidden:true, textContent:'', scrollIntoView(){this.scrolled=true;}, focus(){this.focused=true;}};
  const update = {hidden:true};
  const selections = ['甲','甲','乙'].map((value,i) => ({value, dataset:{projectSequence:String(i+1)}, invalid:false,
    setAttribute(name,value){if(name==='aria-invalid')this.invalid=value;}, removeAttribute(){this.invalid=false;}}));
  const form = {action:'/save',dataset:{returnUrl:'/home#match-one'},matches(selector){return selector==='[data-lineup-form]';},
    closest(){return {querySelector(){return notice;}};},querySelectorAll(selector){return selector==='[aria-invalid]'?selections.filter(s=>s.invalid):selections;}};
  let reply = {ok:false,error:'甲：本场已安排2次，每人每场最多1次。',issues:[{projects:[1,2],names:['甲']}]};
  const context = {document:{hidden:false,activeElement:null,querySelector(selector){return ({'#event-runtime':{hasAttribute(){return false;},dataset:{revision:'1',revisionUrl:'/revision'}},'#runtime-error':globalError,'#runtime-update':update})[selector]||null;},addEventListener(type,handler){handlers[type]=handler;}},
    setInterval(fn){intervals.push(fn);},crypto:{randomUUID(){return 'unique';}},
    FormData:class{constructor(){this.values=selections.map(s=>s.value);}set(){}},
    fetch:async url=>({ok:url==='/revision'||reply.ok,json:async()=>url==='/revision'?{revision:2}:reply}),
    window:{EventPartial:{signature(){return JSON.stringify(selections.map(s=>s.value));},async refresh(){return 2;}}},
    location:{assign(url){navigations.push(url);},reload(){throw new Error('Unsaved selections were reloaded');}}};
  vm.runInNewContext(fs.readFileSync('frontend/static/events/runtime.js','utf8'),context);
  await handlers.submit({target:form,preventDefault(){}});
  assert.equal(notice.hidden,false);
  assert.match(notice.textContent,/甲.*安排2次/);
  assert.match(notice.textContent,/填写已保留/);
  assert.deepEqual(selections.map(s=>s.value),['甲','甲','乙']);
  assert.deepEqual(selections.map(s=>!!s.invalid),[true,true,false]);
  assert.equal(globalError.hidden,true);
  assert.equal(notice.scrolled,true);
  assert.equal(notice.focused,true);
  await intervals[0]();
  assert.equal(update.hidden,true);
  assert.equal(navigations.length,0);
  selections[1].value='丙';
  reply={ok:true,revision:2};
  await handlers.submit({target:form,preventDefault(){}});
  assert.deepEqual(selections.map(s=>s.value),['甲','丙','乙']);
  assert.deepEqual(selections.map(s=>!!s.invalid),[false,false,false]);
  assert.deepEqual(navigations,[]);
  console.log('Lineup feedback: local notice, retained choices, selective highlighting, safe polling and corrected retry passed');
})().catch(error=>{console.error(error);process.exitCode=1;});
