const assert=require('node:assert/strict'), fs=require('node:fs'), vm=require('node:vm');
(async()=>{
  const events={}, intervals=[],requests=[];
  const runtime={dataset:{revision:'1',revisionUrl:'/revision'}};
  const root={dataset:{csrf:'token',saveUrl:'/save',cancelUrl:'/cancel',syncUrl:'/snapshot'}};
  const notice={textContent:''};
  const control=(pick,cancel=false)=>({dataset:{pick},disabled:false,hidden:true,attributes:{},
    setAttribute(name,value){this.attributes[name]=value;},hasAttribute(){return cancel;},closest(){return card;}});
  const a=control('A'),b=control('B'),cancelA=control('A',true),cancelB=control('B',true);
  const card={dataset:{kind:'set',projectId:'project',number:'2',locked:'false'},
    querySelector(){return notice;},querySelectorAll(selector){return selector==='[data-guess-choice]'?[a,b]:selector==='[data-guess-cancel]'?[cancelA,cancelB]:[a,b,cancelA,cancelB];}};
  let result={ok:true,pick:'A'},delay=null;
  const context={document:{hidden:false,querySelector(selector){return selector==='[data-guess-page]'?root:selector==='#event-runtime'?runtime:null;},addEventListener(type,handler){events[type]=handler;}},
    crypto:{randomUUID(){return 'request';}},setInterval(fn){intervals.push(fn);},
    fetch:async(url,options)=>{
      if(url==='/snapshot')return {ok:false};
      if(url==='/revision')return {ok:true,json:async()=>({revision:2})};
      requests.push({url,body:JSON.parse(options.body)});
      if(delay)await delay;
      return {ok:result.ok,json:async()=>result};
    }};
  vm.runInNewContext(fs.readFileSync('frontend/static/events/guess.js','utf8'),context);
  const click=button=>events.click({target:{closest(){return button;}}});
  await click(a);
  assert.equal(a.attributes['aria-pressed'],'true'); assert.equal(cancelA.hidden,false); assert.equal(cancelB.hidden,true);
  assert.equal(requests[0].body.payload.number,2); assert.equal(requests[0].body.payload.project_id,'project');
  result={ok:true,pick:null}; await click(cancelA);
  assert.equal(requests[1].url,'/cancel'); assert.equal('pick' in requests[1].body.payload,false);
  assert.equal(a.attributes['aria-pressed'],'false'); assert.equal(cancelA.hidden,true);
  result={ok:false,error:'本局已锁定'}; await click(b);
  assert.equal(b.attributes['aria-pressed'],'false'); assert.equal(notice.textContent,'本局已锁定');
  let release; delay=new Promise(resolve=>release=resolve); result={ok:true,pick:'B'};
  const pending=click(b),count=requests.length; await click(a); assert.equal(requests.length,count);
  release(); await pending; delay=null; assert.equal(b.attributes['aria-pressed'],'true'); assert.equal(b.disabled,false);
  card.dataset.locked='true'; const before=requests.length; await click(cancelB); assert.equal(requests.length,before);
  card.dataset.locked='false';card.dataset.kind='project';result={ok:true,pick:'A'};
  await click(a);assert.equal(requests.at(-1).body.payload.kind,'project');assert.equal(requests.at(-1).body.payload.project_id,'project');
  assert.equal('number' in requests.at(-1).body.payload,false,'overall winner selection never submits a set number');
  result={ok:true,pick:null};await click(cancelA);
  assert.equal(requests.at(-1).url,'/cancel');assert.equal(requests.at(-1).body.payload.kind,'project');
  assert.equal('number' in requests.at(-1).body.payload,false);assert.equal(a.attributes['aria-pressed'],'false');
  console.log('Guess interactions: confirmed selection, cancellation, errors, per-card serialization and locked choices passed');
})().catch(error=>{console.error(error);process.exit(1);});
