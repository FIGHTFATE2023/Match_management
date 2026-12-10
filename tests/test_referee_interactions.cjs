const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
(async()=>{
  const handlers={}, clicks={}, rootEvents={},requests=[];
  const control=(id='')=>({id,dataset:{},hidden:true,disabled:false,textContent:'',addEventListener(t,fn){clicks[id+':'+t]=fn;},focus(){document.activeElement=this;}});
  const modal=control('modal'),title=control(),text=control(),confirm=control('confirm'),back=control('back'),error=control(),modalError=control();
  const saveStatus=control();
  const addA=control(),addB=control(),undo=control(),finish=control(),cancel=control();
  const allButtons=[addA,addB,undo,finish,cancel];
  const scoreA=control(),scoreB=control(),versions=[{value:'0'},{value:'0'}];
  let swapped=false;
  const form=(action,fields)=>({action:'/commands/'+action,fields,matches(s){return s==='[data-referee-command]';}});
  const aForm=form('add_point',{csrf:'token',set_id:'set-a',set_version:'0',side:'a'});
  const bForm=form('add_point',{csrf:'token',set_id:'set-a',set_version:'0',side:'b'});
  const panel={dataset:{refereeSet:'set-a',version:'0',switchDue:'true',switchAt:'5',canFinish:'false',canUndo:'true'},
    querySelector(selector){return ({'[data-referee-finish]':finish,'[data-referee-undo]':undo,'[data-referee-score="a"]':scoreA,'[data-referee-score="b"]':scoreB,
      '.referee-score-buttons':{classList:{toggle(name,value){swapped=value;}}},'form[action$="/add_point"]':{action:aForm.action,querySelector(){return {value:'token'};}}})[selector];},
    querySelectorAll(selector){return selector==='[data-referee-add]'?[addA,addB]:selector==='[name=set_version]'?versions:[];}};
  const root={dataset:{revision:'1',syncUrl:'/snapshot',revisionUrl:'/revision'},addEventListener(t,fn){rootEvents[t]=fn;},setAttribute(){},
    querySelectorAll(selector){return selector.includes('button')?allButtons:[];}};
  const document={activeElement:null,hidden:false,
    querySelector(selector){return ({'[data-referee-page]':root,'#referee-modal':modal,'#referee-modal-title':title,'#referee-modal-text':text,
      '#referee-modal-confirm':confirm,'#referee-modal-back':back,'#referee-modal-error':modalError,'#runtime-error':error,'#referee-save-status':saveStatus,'[data-referee-set]':panel})[selector]||null;},
    getElementById(){return null;},addEventListener(t,fn){handlers[t]=fn;},
    createElement(tag){return tag==='form'?{fields:{},append(input){this.fields[input.name]=input.value;}}:{};}};
  let response={ok:true,score_set:{id:'set-a',version:1,score_a:5,score_b:0,start_a:0,start_b:0,switched:1,switch_due:false,can_finish:false}},delay=null,snapshotFailure=false;
  const context={document,window:{EventPartial:{signature:form=>JSON.stringify(form.fields)}},crypto:{randomUUID:()=> 'request'},setInterval(){},
    FormData:class{constructor(f){this.fields={...f.fields};}set(k,v){this.fields[k]=v;}},
    DOMParser:class{parseFromString(){return {querySelector(){return null;}};}},
    fetch:async(url,options)=>{
      if(url==='/snapshot') { if(snapshotFailure)throw new Error('读取超时');return {ok:true,text:async()=>''}; }
      requests.push({url,fields:options.body.fields}); if(delay)await delay;
      return {ok:response.ok,json:async()=>response};
    }};
  vm.runInNewContext(fs.readFileSync('frontend/static/events/referee.js','utf8'),context);
  assert.equal(modal.hidden,false); assert.equal(title.textContent,'请换边'); assert.match(text.textContent,/5 分/);
  assert.equal(addA.disabled,true);
  await clicks['confirm:click']();
  assert.equal(requests[0].url,'/commands/mark_switched'); assert.equal(requests[0].fields.set_id,'set-a');
  assert.equal(swapped,true); assert.equal(modal.hidden,true); assert.equal(addA.disabled,false);
  assert.equal(saveStatus.dataset.state,'saved');
  // 换边后仍按原 side=b 记分，而不是按左右位置改写得分方。
  response={ok:true,score_set:{...response.score_set,version:2,score_b:1}};
  bForm.fields.set_version='1'; await handlers.submit({target:bForm,preventDefault(){}});
  assert.equal(requests[1].fields.side,'b'); assert.equal(scoreB.textContent,1); assert.equal(swapped,true);
  rootEvents.click({target:{closest(selector){return selector==='[data-referee-cancel]'?cancel:null;}}});
  assert.equal(title.textContent,'取消本小局比赛？'); assert.match(text.textContent,/已完成的小局.*保留/);
  const before=requests.length; clicks['back:click'](); assert.equal(requests.length,before); assert.equal(modal.hidden,true);
  rootEvents.click({target:{closest(selector){return selector==='[data-referee-cancel]'?cancel:null;}}});
  response={ok:false,error:'比分已变化'}; await clicks['confirm:click']();
  assert.equal(requests.at(-1).url,'/commands/cancel_set'); assert.equal(requests.at(-1).fields.set_version,'2');
  assert.equal(requests.at(-1).fields.acknowledge,'yes'); assert.equal(modal.hidden,false); assert.equal(modalError.textContent,'比分已变化');
  assert.equal(saveStatus.dataset.state,'error');assert.match(saveStatus.textContent,/保存失败/);
  clicks['back:click']();
  // 正在写入时不重发双击；响应失败后也不自动重试记分。
  let release;delay=new Promise(resolve=>release=resolve); response={ok:false,error:'网络错误'};
  const pending=handlers.submit({target:aForm,preventDefault(){}}), count=requests.length;
  assert.equal(saveStatus.dataset.state,'saving');assert.equal(addA.disabled,true);
  await handlers.submit({target:bForm,preventDefault(){}}); assert.equal(requests.length,count);
  release();await pending;delay=null;assert.equal(error.textContent,'网络错误');assert.equal(addA.disabled,false);
  assert.equal(saveStatus.dataset.state,'error');
  // 写入已确认而后续读取失败时，不误报保存失败，也不重发计分。
  snapshotFailure=true;
  response={ok:true,score_set:{id:'set-a',version:3,score_a:5,score_b:2,start_a:0,start_b:0,switched:1,switch_due:false,can_finish:false}};
  const beforeSyncFailure=requests.length;
  await handlers.submit({target:bForm,preventDefault(){}});
  assert.equal(requests.length,beforeSyncFailure+1);
  assert.equal(scoreB.textContent,2);assert.equal(saveStatus.dataset.state,'syncing');
  assert.match(saveStatus.textContent,/已保存/);assert.match(error.textContent,/已保存/);
  console.log('Referee interactions: switch prompt, stable scoring side, cancel confirmation, versions, errors and write serialization passed');
})().catch(error=>{console.error(error);process.exit(1);});
