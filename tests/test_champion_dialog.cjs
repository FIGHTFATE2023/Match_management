const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const script=fs.readFileSync('frontend/static/events/champion.js','utf8');
const flush=()=>new Promise(resolve=>setImmediate(resolve));
function setup(initial,{storage=new Map(),viewer='viewer',event='event'}={}){
  const events={},windowEvents={},intervals=[],posts=[];
  let response=JSON.parse(JSON.stringify(initial)),opens=0;
  const node=()=>({textContent:'',hidden:false,children:[],style:{setProperty(){}},append(x){this.children.push(x);},replaceChildren(){this.children=[];}});
  const winner=node(),title=node(),rosters=node(),divider=node(),confetti=node();
  const close={addEventListener(t,fn){events.closeButton=fn;}};
  const link={addEventListener(t,fn){events.link=fn;}};
  const focus={isConnected:true,focus(){this.restored=true;}};
  const dialog={dataset:{eventId:event,viewer,csrf:'csrf',dismissUrl:'/dismiss',stateUrl:'/state'},open:false,
    querySelector(selector){return ({'[data-champion-winner]':winner,'#champion-dialog-title':title,'[data-champion-rosters]':rosters,
      '[data-champion-divider]':divider,'.champion-confetti':confetti})[selector];},
    querySelectorAll(selector){return selector==='[data-champion-close]'?[close]:[link];},
    addEventListener(t,fn){events['dialog:'+t]=fn;},showModal(){this.open=true;opens++;},close(){this.open=false;events['dialog:close']();}};
  const document={hidden:false,activeElement:focus,querySelector(selector){return selector==='#champion-dialog'?dialog:selector==='#champion-state'?{textContent:JSON.stringify(initial)}:null;},
    addEventListener(t,fn){events[t]=fn;},createElement(){return node();}};
  vm.runInNewContext(script,{document,window:{addEventListener(t,fn){windowEvents[t]=fn;}},
    localStorage:{getItem:k=>storage.get(k),setItem:(k,v)=>storage.set(k,v)},setInterval(fn){intervals.push(fn);},
    fetch:async(url,options)=>{if(url==='/dismiss'){posts.push(JSON.parse(options.body));return {ok:true};}return {ok:true,redirected:false,json:async()=>JSON.parse(JSON.stringify(response))};},
    location:{reload(){throw Error('Unexpected reload');}}});
  return {dialog,winner,title,rosters,divider,confetti,events,windowEvents,intervals,posts,storage,focus,get opens(){return opens;},set response(value){response=value;}};
}
(async()=>{
  const final={finalized:true,result:'result-1',dismissed:false,is_team:true,champions:[{name:'冠军队',members:['甲','乙']}],settlement:'3 位裁判确认完成'};
  const pending={finalized:false,result:'',dismissed:false,is_team:true,champions:[],settlement:''};
  const first=setup(pending);await flush();assert.equal(first.opens,0);
  first.response=final;await first.intervals[0]();assert.equal(first.opens,1);assert.equal(first.dialog.open,true);
  assert.equal(first.winner.textContent,'冠军队');assert.equal(first.rosters.children[0].children[0].children.length,2);
  assert.equal(first.confetti.children.length,24);
  first.events.closeButton();await flush();assert.equal(first.posts.length,1);assert.equal(first.posts[0].result,'result-1');assert.equal(first.focus.restored,true);
  await first.intervals[0]();assert.equal(first.opens,1);
  const again=setup(final,{storage:first.storage});await flush();assert.equal(again.opens,0);
  again.events.click({target:{closest(){return {};}}});await flush();assert.equal(again.opens,1);
  // 同一个结果不会抑制其他账号或其他赛事；新结果也会重新展示。
  const other=setup(final,{storage:first.storage,viewer:'other'});await flush();assert.equal(other.opens,1);
  const otherEvent=setup(final,{storage:first.storage,event:'other-event'});await flush();assert.equal(otherEvent.opens,1);
  first.response={...final,result:'result-2'};await first.intervals[0]();assert.equal(first.opens,2);
  // 冻结结果撤回时关闭庆祝，不继续展示旧冠军。
  first.response=pending;await first.intervals[0]();assert.equal(first.dialog.open,false);
  const dismissed=setup({...final,dismissed:true});await flush();assert.equal(dismissed.opens,0);
  const solo=setup({...final,is_team:false,champions:[{name:'<选手>',members:['<选手>']},{name:'另一位',members:['另一位']}]});await flush();
  assert.equal(solo.title.textContent,'本次比赛并列冠军是');assert.equal(solo.winner.textContent,'<选手>、另一位');
  assert.equal(solo.rosters.hidden,true);assert.equal(solo.divider.hidden,true);
  console.log('Champion dialog: finalized-only display, roster, dismissal, replay, account/event isolation, new results and solo champions passed');
})().catch(error=>{console.error(error);process.exit(1);});
