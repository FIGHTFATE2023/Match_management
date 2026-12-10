const assert=require('node:assert/strict'),fs=require('node:fs');
let JSDOM;try{({JSDOM}=require('jsdom'));}catch(_){({JSDOM}=require('../.local/partial-ui-tests/node_modules/jsdom'));}
const dom=new JSDOM(`<section class="stage"><header class="sticky-stage"></header><section data-knockout-stage>
<div class="standings-heading"></div><section class="knockout-lane"><div class="knockout-round-header"><div class="knockout-round-labels"><h5>第1轮</h5><h5>决赛</h5></div></div>
<div class="knockout-scroll"><div data-bracket-board><svg class="knockout-connections"></svg><div class="knockout-columns" style="column-gap:24px"><section class="knockout-round"><h5 aria-hidden="true">第1轮</h5></section><section class="knockout-round"><h5 aria-hidden="true">决赛</h5></section></div></div></div>
</section></section></section>`,{runScripts:'outside-only',pretendToBeVisual:true});
const w=dom.window,d=w.document,frames=[],watched=[];let resized,stageHeight=67,frameWidth=300;
const panel=d.querySelector('[data-knockout-stage]'),stage=d.querySelector('.sticky-stage'),title=d.querySelector('.standings-heading');
const board=d.querySelector('[data-bracket-board]'),frame=d.querySelector('.knockout-scroll'),header=d.querySelector('.knockout-round-header');
w.requestAnimationFrame=fn=>frames.push(fn);
w.ResizeObserver=class{constructor(fn){resized=fn;}observe(node){watched.push(node);}};
const rect=(width,height)=>({left:0,top:0,width,height,bottom:height,right:width});
board.getBoundingClientRect=()=>rect(374,500);stage.getBoundingClientRect=()=>rect(frameWidth,stageHeight);title.getBoundingClientRect=()=>rect(frameWidth,38);
Object.defineProperty(frame,'clientWidth',{get:()=>frameWidth});
d.querySelectorAll('.knockout-round').forEach((round,i)=>{
 round.getBoundingClientRect=()=>rect(i?190:160,500);
 round.querySelector('h5').getBoundingClientRect=()=>rect(i?190:160,34);
});
w.eval(fs.readFileSync('frontend/static/events/knockout.js','utf8'));
const flush=()=>{while(frames.length)frames.shift()();};flush();
assert.equal(panel.style.getPropertyValue('--knockout-stage-height'),'67px');
assert.equal(panel.style.getPropertyValue('--knockout-title-height'),'38px');
assert.equal(header.parentElement.style.getPropertyValue('--knockout-round-height'),'34px');
assert.deepEqual([...header.querySelectorAll('h5')].map(n=>n.style.width),['160px','190px']);
assert.equal(header.querySelector('.knockout-round-labels').style.gap,'24px');
frame.scrollLeft=75;frame.dispatchEvent(new w.Event('scroll'));
assert.equal(header.firstElementChild.style.transform,'translateX(-75px)');
assert.equal(watched.includes(stage),true);assert.equal(watched.includes(title),true);
stageHeight=84;frameWidth=250;resized([{target:stage}]);flush();
assert.equal(panel.style.getPropertyValue('--knockout-stage-height'),'84px');assert.equal(header.style.width,'250px');
const labels=header.firstElementChild.cloneNode(true);header.firstElementChild.replaceWith(labels);
d.dispatchEvent(new w.CustomEvent('partial-updated',{detail:{changed:[board]}}));flush();
frame.scrollLeft=25;frame.dispatchEvent(new w.Event('scroll'));
assert.equal(labels.style.transform,'translateX(-25px)');
dom.window.close();console.log('Knockout headers: measured stack offsets, round widths, horizontal alignment, resize and partial-update retention passed');
