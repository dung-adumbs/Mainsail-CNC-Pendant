// Resume dialog override block: tool-change choice, confirmation above 100%, 150% cap.
const fs=require('fs'),vm=require('vm'),assert=require('assert');
const src=fs.readFileSync(__dirname+'/../src/cnc-pendant-preflight.js','utf8');
const start=src.indexOf(' async function overrideBlock('),end=src.indexOf(' async function resume(){');
assert(start>0&&end>start);const fnText=src.slice(start,end);
class Node{constructor(tag,text,cls){this.tag=tag;this.textContent=text||'';this.className=cls||'';this.children=[];this.listeners={};this.value='';this.checked=false;this.disabled=false;this.hidden=false;this.attrs={};}
 append(...n){for(const x of n)if(typeof x==='object')this.children.push(x);}
 addEventListener(t,f){(this.listeners[t]=this.listeners[t]||[]).push(f);} fire(t){for(const f of this.listeners[t]||[])f();}
 setAttribute(k,v){this.attrs[k]=v;} all(){return [this,...this.children.flatMap(c=>c.all?c.all():[])];}}
const docStub={createTextNode:t=>({text:t})};
async function make(status,toolChange){
 const posts=[];const ctx={document:docStub,el:(tag,text,cls)=>new Node(tag,text,cls),
  ui:()=>({api:async(path,method,body)=>{if(method==='POST'){posts.push(body);return {};}if(status instanceof Error)throw status;return status;}}),Math,Number,String,Error};
 vm.createContext(ctx);vm.runInContext(fnText+';this.overrideBlock=overrideBlock;',ctx);
 const inserted=[];const m={insert:n=>inserted.push(n)};const block=await ctx.overrideBlock(m,toolChange);
 const nodes=inserted.flatMap(n=>n.all()),inputs=nodes.filter(n=>n.tag==='input');
 return {block,posts,nodes,radios:inputs.filter(i=>i.type==='radio'),numbers:inputs.filter(i=>i.type==='number'),check:inputs.find(i=>i.type==='checkbox')};
}
const base={maximum_chip_load_override_percent:150,previous_chip_load_override_percent:100,continue_overrides:{source:'next_start',spindle_percent:100,chip_percent:100}};
(async()=>{
 // Tool change, previous tool above 100%: Resume blocked until a choice is made.
 let t=await make({...base,previous_chip_load_override_percent:130},true);
 assert.equal(t.radios.length,2);assert.equal(t.block.ready(),false,'must choose');
 assert.equal(t.numbers[1].value,'130','change pre-fills the previous value');assert(t.numbers[1].disabled);
 t.radios[0].checked=true;t.radios[0].fire('change');assert.equal(t.block.ready(),true,'reset to 100% unlocks');
 await t.block.apply();assert.deepEqual(t.posts,[],'100% is already the next-tool default: nothing to send');
 t=await make({...base,previous_chip_load_override_percent:130},true);
 t.radios[1].fire('change');t.numbers[1].value='140';t.numbers[1].fire('input');assert.equal(t.block.ready(),false,'above 100% needs confirm');assert.equal(t.check.hidden,false);
 t.check.checked=true;t.check.fire('change');assert.equal(t.block.ready(),true);await t.block.apply();
 assert.deepEqual(t.posts[0],{spindle_percent:100,chip_percent:140,apply:'continue',confirm:'HIGHER_CHIP_LOAD'});
 t.numbers[1].value='151';t.numbers[1].fire('input');assert.equal(t.block.ready(),false,'150% is the limit');
 // Tool change at or below 100%: no forced choice, fields editable.
 t=await make(base,true);assert.equal(t.radios.length,0);assert.equal(t.block.ready(),true);
 t.numbers[1].value='120';t.numbers[1].fire('input');assert.equal(t.block.ready(),false);t.check.checked=true;t.check.fire('change');assert(t.block.ready());
 // Ordinary pause: pre-filled with the saved values; unchanged values send nothing.
 t=await make({...base,continue_overrides:{source:'restore',spindle_percent:105,chip_percent:110}},false);
 assert.equal(t.numbers[0].value,'105');assert.equal(t.numbers[1].value,'110');assert.equal(t.block.ready(),false,'saved >100% values still need the confirmation');
 t.check.checked=true;t.check.fire('change');await t.block.apply();assert.deepEqual(t.posts,[]);
 // Controller unavailable: never blocks Resume.
 t=await make(new Error('offline'),true);assert.equal(t.block.ready(),true);
 console.log('PASS: resume overrides: tool-change choice, >100% confirmation, 150% cap, ordinary-pause edits.');
})().catch(e=>{console.error(e);process.exit(1);});
