const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const original = {A:['a','b'],B:['c','d'],AA:['e','f']};
function element(tag='div') {
  return {tag,dataset:{},children:[],value:'',textContent:'',disabled:false,events:{},attributes:{},
    append(child){this.children.push(child);},
    replaceChildren(...children){this.children=children;if(this.tag==='select')this.value='';},
    setAttribute(key,value){this.attributes[key]=value;},
    addEventListener(type,fn){this.events[type]=fn;},focus(){}};
}
const input=element('input'); input.value=JSON.stringify(original);
const entries=element('script'); entries.textContent=JSON.stringify(Object.values(original).flat().map(id=>({id,name:'选手'+id})));
const target=element('select'),swap=element('button'),reset=element('button'),status=element(),selected=element(),publish=element('button');
const members=Object.keys(original).map(label=>{const node=element();node.dataset.groupLabel=label;return node;});
const form=element('form'),planner=element();
planner.closest=selector=>selector==='form'?form:{querySelector(){return publish;}};
planner.querySelector=selector=>{
  const known={'input[name="groups"]':input,'[data-group-entries]':entries,'[data-group-target]':target,
    '[data-group-swap]':swap,'[data-group-reset]':reset,'[data-group-status]':status,'[data-group-selected]':selected};
  if(known[selector])return known[selector];
  const id=selector.match(/^\[data-group-entry="(.*)"\]$/)?.[1];
  return members.flatMap(node=>node.children).find(node=>node.dataset.groupEntry===id);
};
planner.querySelectorAll=()=>members;
vm.runInNewContext(fs.readFileSync('frontend/static/events/stage-planning.js','utf8'),{
  document:{querySelectorAll:selector=>selector==='[data-group-planner]'?[planner]:[],createElement:element,addEventListener(){}}});
const select=id=>planner.events.click({target:{closest(){return {dataset:{groupEntry:id}};}}});
const choose=id=>{target.value=id;target.events.change();};
assert.equal(target.disabled,true); assert.equal(publish.disabled,false);
select('a'); choose('d'); assert.equal(swap.disabled,false); swap.events.click();
assert.deepEqual(JSON.parse(input.value),{A:['d','b'],B:['c','a'],AA:['e','f']});
assert.equal(publish.disabled,true);assert.equal(reset.disabled,false);assert.match(status.textContent,/请保存编排/);
select('d');choose('b');swap.events.click();
assert.deepEqual(JSON.parse(input.value),{A:['b','d'],B:['c','a'],AA:['e','f']});
form.events.submit();assert.equal(JSON.parse(input.value).B[1],'a');
reset.events.click();assert.deepEqual(JSON.parse(input.value),original);assert.equal(publish.disabled,false);
assert.equal(target.disabled,true);assert.equal(reset.disabled,true);
console.log('Group planner: cross-group and same-group swaps, dynamic groups, saved payload, publish guard and reset passed');
