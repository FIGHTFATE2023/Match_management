const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const element = tag => ({tag, className:'', attributes:{}, children:[],
  getAttribute(name){return this.attributes[name] || null;},
  setAttribute(name,value){this.attributes[name]=value;},
  addEventListener(name,handler){this[name]=handler;},
  append(...children){this.children.push(...children);children.forEach(child=>child.parentElement=this);},
  closest(selector){return this.className==='credential-field'?this:this.parentElement?.closest(selector)||null;}
});
const inputs = ['当前验证码','新验证码','确认新验证码'].map((label,index)=>Object.assign(element('input'), {
  type:'password', name:['current_password','new_password','confirm_password'][index],
  id:index===2?'confirmation':'', value:['1234','x','x'][index], required:true,
  labels:[{textContent:label}], selectionStart:1, selectionEnd:2,
  before(wrapper){wrapper.parentElement=this.parentElement;},
  focus(options){this.focusOptions=options;},
  setSelectionRange(start,end){this.selectionStart=start;this.selectionEnd=end;}
}));
const occupiedId=element('input');
const document={querySelectorAll(){return inputs.filter(input=>input.type==='password');},
  getElementById(id){return id==='credential-1'?occupiedId:inputs.find(input=>input.id===id);},
  createElement:element};
const source=fs.readFileSync('frontend/static/credential-visibility.js','utf8');
vm.runInNewContext(source,{document});
assert.equal(inputs[0].id,'credential-2');
assert.equal(new Set(inputs.map(input=>input.id)).size,3);
const buttons=inputs.map(input=>input.parentElement.children.find(child=>child.tag==='button'));
buttons.forEach((button,index)=>{
  assert.equal(button.type,'button');
  assert.equal(button.attributes['aria-controls'],inputs[index].id);
  assert.equal(button.attributes['aria-pressed'],'false');
});
assert.equal(inputs[0].attributes['aria-label'],'当前验证码');
const before=inputs.map(({name,value,required})=>({name,value,required}));
let prevented=false;
buttons[0].click({preventDefault(){prevented=true;}});
assert.equal(prevented,true); assert.equal(inputs[0].type,'text');
assert.equal(inputs[1].type,'password');
assert.equal(buttons[0].attributes['aria-label'],'隐藏当前验证码');
assert.equal(inputs[0].selectionStart,1); assert.equal(inputs[0].selectionEnd,2);
buttons[0].click({preventDefault(){}});
assert.equal(inputs[0].type,'password');
assert.equal(buttons[0].attributes['aria-label'],'显示当前验证码');
assert.deepEqual(inputs.map(({name,value,required})=>({name,value,required})),before);
vm.runInNewContext(source,{document});
inputs.forEach(input=>assert.equal(input.parentElement.children.length,2));
console.log('Credential visibility: independent reveal/hide, unchanged values, caret, non-submitting buttons and repeat initialization passed');
