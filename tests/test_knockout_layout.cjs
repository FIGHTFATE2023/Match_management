const assert=require('node:assert/strict'),fs=require('node:fs'),vm=require('node:vm');
const frames=[], events={}, observed=[];
let observer,offset=0;
const svg={attributes:{},paths:[],setAttribute(k,v){this.attributes[k]=v;},replaceChildren(){this.paths=[];},append(path){this.paths.push(path);}};
const source={dataset:{bracketNode:'semi'},getBoundingClientRect(){return {right:310,top:100,height:100};}};
const destination=outcome=>({dataset:{bracketSource:'semi',bracketOutcome:outcome},getBoundingClientRect(){return {left:400+offset,top:outcome==='loser'?260:220,height:40};}});
const outside={dataset:{bracketSource:'other-lane'},getBoundingClientRect(){throw new Error('Cross-lane source must use its link');}};
const board={scrollWidth:600,scrollHeight:400,getBoundingClientRect(){return {left:100,top:50,width:600,height:400};},
  querySelector(){return svg;},querySelectorAll(selector){return selector==='[data-bracket-node]'?[source]:[destination('winner'),destination('loser'),outside];}};
vm.runInNewContext(fs.readFileSync('frontend/static/events/knockout.js','utf8'),{
  document:{querySelectorAll(){return [board];},addEventListener(t,fn){events[t]=fn;},createElementNS(ns,tag){assert.equal(tag,'path');return {attributes:{},setAttribute(k,v){this.attributes[k]=v;}};}},
  window:{addEventListener(t,fn){events[t]=fn;}},requestAnimationFrame(fn){frames.push(fn);},
  ResizeObserver:class{constructor(fn){observer=fn;}observe(b){observed.push(b);}}
});
assert.equal(observed[0],board);frames.shift()();
assert.equal(svg.paths.length,2);
assert.equal(svg.paths[0].attributes.d,'M 210 100 H 255 V 190 H 300');
assert.equal(svg.paths[1].attributes.class,'is-loser-path');
assert.equal(svg.attributes.width,'600');
// 大屏连线层的旧宽度不能反过来撑大缩小后的签表滚动区域。
board.scrollWidth=1000;board.scrollHeight=700;
offset=40;observer();events.resize();assert.equal(frames.length,1);frames.shift()();
assert.equal(svg.paths.length,2);assert.equal(svg.paths[0].attributes.d,'M 210 100 H 275 V 190 H 340');
assert.equal(svg.attributes.width,'600');assert.equal(svg.attributes.height,'400');
console.log('Knockout layout: measured dependency paths, loser paths, cross-lane links and resize redraw passed');
